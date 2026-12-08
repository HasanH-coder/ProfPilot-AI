"""The Prompt Interpreter: turns everything the professor provided into an ExamSpec.

It reads the whole setup, not just the written prompt: settings, notes, course,
the uploaded material (overview plus the most relevant excerpts), the
previous-exam style profile and the professor's preferences. It returns an
enhanced prompt and a structured ExamSpec, which the professor reviews, edits
and approves before any exam is generated.

The professor's explicit settings are binding: after the model answers, they
are applied again in code, so the AI can never change them.
"""

import asyncio
import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from app.ai.openai_service import OpenAIService, Usage, gather_limited
from app.ai.prompts import DataFramer, interpreter_instructions, spec_update_instructions
from app.core.concurrency import concurrently
from app.core.config import settings
from app.core.errors import ConflictError
from app.core.timing import timed
from app.db.supabase import Database
from app.domain.calibration import render_calibration, render_level_definitions
from app.domain.distribution import bloom_conflicts
from app.schemas.ai import BloomSpec, DifficultySpec, ExamSpec, FormatSpec, InterpretationOutput
from app.schemas.common import parse_id
from app.services.assessment_context import (
    AssessmentContextService,
    AssessmentRecord,
    DocumentRecord,
    render_material_overview,
    render_preferences,
    render_professor_instructions,
    render_settings,
    render_style_profile,
)
from app.services.document_ingestion import DocumentIngestionService
from app.services.document_retrieval import DocumentRetrievalService, assign_refs, render_excerpts
from app.services.jobs import RunContext
from app.services.lecture_knowledge import mapped_ids, render_inventory
from app.services.rated_exams import RatedExamService
from app.services.slides import SlideIndex, ensure_page_words, render_all_slides
from app.services.source_preparation import settled
from app.services.style_analysis import StyleAnalysisService, previous_exams

# Where the assessment's envelope keeps the question plan the professor works on (see question_plan.py).
QUESTION_PLAN_KEY = "question_plan"
SPEC_ENVELOPE_VERSION = 1
# Set when the professor edits the brief: the structured spec was written with the previous brief and is
# brought in line with the edited one before anything uses it (see update_spec_to_brief).
BRIEF_EDITED_KEY = "brief_edited_at"
# The interpreter gets slides' words only for lectures LECTURE KNOWLEDGE doesn't map yet (see _interpret).
UNMAPPED_SLIDES_HEADING = (
    "LECTURE SLIDES (every word of every slide of the lectures that have no LECTURE KNOWLEDGE yet, taken from the "
    "files themselves; F1, F2… number only the files listed here, so in the brief and the spec name slides by file "
    "name and page, never by these ids)."
)


def documents_signature(documents: list[DocumentRecord]) -> list[dict[str, Any]]:
    """The files an interpretation is based on (what changing them would invalidate)."""
    return sorted(
        (
            {"id": doc.id, "name": doc.original_name, "category": doc.category, "sha256": doc.content_sha256}
            for doc in documents
            if doc.processing_status == "ready"
        ),
        key=lambda item: item["id"],
    )


def stale_reasons(record: AssessmentRecord, documents: list[DocumentRecord]) -> list[str]:
    """Why the saved interpretation no longer matches the setup (empty when it does)."""
    inputs = (record.exam_spec or {}).get("inputs") or {}
    reasons: list[str] = []
    if record.spec_status == "stale":
        reasons.append("The assessment setup or its files changed after this interpretation.")
    if inputs.get("fingerprint") and inputs["fingerprint"] != record.setup.fingerprint():
        reasons.append("The assessment settings, notes or instructions changed.")
    used_ready = {item["id"] for item in inputs.get("documents", [])}
    used_all = used_ready | set(inputs.get("failed_document_ids", []))
    current_all = {doc.id for doc in documents}
    current_ready = {doc.id for doc in documents if doc.processing_status == "ready"}
    if used_all != current_all:
        reasons.append("Files were added or removed.")
    elif current_ready - used_ready:
        reasons.append("A file that couldn't be read before is now available.")
    return list(dict.fromkeys(reasons))


# The interpretation's reply begins with the improved prompt (InterpretationOutput's first field).
_PROMPT_OPENS = re.compile(r'\s*\{\s*"enhanced_prompt"\s*:\s*"')
# Characters of new reply text before a draft is read again: the page polls every 1.5 s anyway.
_DRAFT_STEP = 120


def partial_prompt(text: str) -> tuple[str, bool] | None:
    """The improved prompt in an interpretation still being written (a JSON prefix), and whether it is
    complete; None before it begins. An escape cut off at the end waits for the next text."""
    opened = _PROMPT_OPENS.match(text)
    if not opened:
        return None
    body = text[opened.end() :]
    index = safe = 0
    complete = False
    while index < len(body):
        if body[index] == '"':
            complete = True
            break
        if body[index] == "\\":
            step = 6 if body[index + 1 : index + 2] == "u" else 2
            if index + step > len(body):
                break
            index += step
        else:
            index += 1
        safe = index
    try:
        return json.loads(f'"{body[:safe]}"', strict=False), complete
    except ValueError:
        return None


class PromptDraft:
    """Shows the improved prompt with the job's progress while the interpretation is still writing it: the
    professor can read it a minute or more before the structured spec that follows it is finished."""

    def __init__(self, run: RunContext) -> None:
        self.run = run
        self.read = 0
        self.complete = False

    async def feed(self, text: str) -> None:
        if len(text) < self.read:  # the reply started over (a retry): follow the new one
            self.read, self.complete = 0, False
        if self.complete or len(text) - self.read < _DRAFT_STEP:
            return
        self.read = len(text)
        found = partial_prompt(text)
        if found is None:
            return
        prompt, self.complete = found
        if prompt.strip():
            self.run.show_draft(prompt)


class PromptInterpreterService:
    def __init__(self, db: Database, ai: OpenAIService, usage: Usage | None = None) -> None:
        self.db = db
        self.ai = ai
        self.usage = usage or Usage()
        self.context = AssessmentContextService(db)

    async def interpret(self, assessment_id: str, run: RunContext | None = None) -> dict[str, Any]:
        async with timed("interpretation", self.usage):
            return await self._interpret(assessment_id, run)

    async def _interpret(self, assessment_id: str, run: RunContext | None) -> dict[str, Any]:
        record = await self.context.get_assessment(assessment_id)
        fingerprint = record.setup.fingerprint()

        if run:
            await run.stage("reading_material")
        documents = await self.context.list_documents(assessment_id)
        ingestion = DocumentIngestionService(self.db, self.ai, self.usage)
        documents = await ingestion.process_pending(documents)
        # Lectures read by another job whose knowledge isn't built yet (or failed) get it now, so the plan
        # sees every lecture's map; older lectures get their slides' words.
        knowledge = await self.context.get_knowledge(documents)
        unsettled = [
            doc
            for doc in documents
            if doc.category == "course_material" and doc.processing_status == "ready" and not settled(doc, knowledge.get(doc.id))
        ]
        await gather_limited(settings.max_files_read_at_once, [ingestion.prepare(doc) for doc in unsettled])
        await ensure_page_words(self.db, documents)

        if run and previous_exams(documents):  # said only when there are some
            await run.stage("analyzing_previous_exams")
        style = await StyleAnalysisService(self.db, self.ai, self.usage).ensure_profile(assessment_id, documents)
        preferences = await self.context.get_preferences()
        rated = RatedExamService(self.db)
        calibration, definitions = await asyncio.gather(
            rated.calibration_for_assessment(record), rated.definitions_for_assessment(record)
        )

        if run:
            await run.stage("interpreting")
        framer = DataFramer(record.id)
        excerpts, knowledge = await asyncio.gather(self._excerpts(record, documents), self.context.get_knowledge(documents))
        # A lecture with LECTURE KNOWLEDGE is described by its map (every topic, its slides and the levels it
        # supports), which is all a brief needs; the planner and writers get every word of its slides. Only a
        # lecture without one is sent as its slides' words, so it's still fully covered.
        mapped = mapped_ids(documents, knowledge)
        unmapped = [doc for doc in documents if doc.id not in mapped]
        pages = await self.context.get_pages(unmapped)
        attachments = [doc for doc in documents if doc.category == "additional_attachment" and doc.processing_status == "ready"]
        # The course material first and the professor's request after it: when the professor changes the request
        # and asks again, the material (most of the input) is read from OpenAI's prompt cache.
        sections = [
            render_material_overview(documents, framer, mapped=mapped),
            render_inventory(documents, knowledge, framer),
            render_all_slides(SlideIndex.build(unmapped, pages), framer, heading=UNMAPPED_SLIDES_HEADING),
            render_style_profile(style, framer),
            render_level_definitions(definitions, framer),
            render_calibration(calibration, framer),
            render_settings(record),
            render_professor_instructions(record),
            render_preferences(preferences),
            render_excerpts(excerpts, framer),
            (
                "IMAGE ATTACHMENTS available for questions: "
                + ", ".join(f'"{doc.original_name}" (id {doc.id})' for doc in attachments)
                if attachments
                else "IMAGE ATTACHMENTS: none."
            ),
            "Now produce the enhanced prompt and the ExamSpec. Remember: the settings above are binding, "
            "and anything not provided stays unspecified unless generation genuinely needs an assumption.",
        ]
        course_docs = [doc for doc in documents if doc.category == "course_material" and doc.processing_status == "ready"]
        complex_request = len(course_docs) > 3 or len(record.setup.professor_prompt) > 800 or style is not None
        output = await self.ai.parse(
            purpose="interpret_assessment",
            instructions=interpreter_instructions(framer),
            input="\n\n".join(sections),
            schema=InterpretationOutput,
            effort="high" if complex_request else "medium",
            verbosity="medium",
            max_output_tokens=24_000,
            validate=lambda result: _interpretation_problems(result, record),
            usage=self.usage,
            cache_key=framer.cache_key("interpret"),
            on_text=PromptDraft(run).feed if run else None,
        )
        spec = apply_professor_settings(output.exam_spec, record)
        failed = [doc for doc in documents if doc.processing_status == "failed"]
        for doc in failed:
            warning = f"\"{doc.original_name}\" couldn't be read, so it wasn't used: {doc.processing_error or 'unknown problem'}"
            if warning not in spec.warnings:
                spec.warnings.append(warning)

        envelope = {
            "version": SPEC_ENVELOPE_VERSION,
            "spec": spec.model_dump(),
            "inputs": {
                "fingerprint": fingerprint,
                "settings": record.setup.to_row(),
                "course": record.course.label if record.course else None,
                "professor_prompt": record.setup.professor_prompt,
                "additional_notes": record.setup.additional_notes,
                "documents": documents_signature(documents),
                "failed_documents": [doc.original_name for doc in failed],
                "failed_document_ids": [doc.id for doc in failed],
                "style_profile_used": style is not None,
                "preferences_used": bool(
                    preferences.explicit_notes or (preferences.learning_enabled and preferences.learned.get("summary"))
                ),
                "excerpts": [{"ref": excerpt.ref, "label": excerpt.label} for excerpt in excerpts],
            },
            "model": settings.reasoning_model,
            "generated_at": datetime.now(UTC).isoformat(),
        }

        # If the professor changed the setup while this ran, the result is
        # already outdated: save it, but as stale.
        latest = await self.context.get_assessment(assessment_id)
        latest_documents = await self.context.list_documents(assessment_id)
        changed = latest.setup.fingerprint() != fingerprint or {doc.id for doc in latest_documents} != {
            doc.id for doc in documents
        }
        await self.db.update(
            "exam_projects",
            {
                "enhanced_prompt": output.enhanced_prompt.strip(),
                "exam_spec": envelope,
                "spec_status": "stale" if changed else "draft",
                "spec_generated_at": envelope["generated_at"],
                "spec_approved_at": None,
            },
            filters=[("id", "eq", assessment_id), ("professor_id", "eq", self.db.professor_id)],
            columns="id",
        )
        return envelope

    async def _excerpts(self, record: AssessmentRecord, documents: list[DocumentRecord]):
        ready = [doc for doc in documents if doc.processing_status == "ready" and doc.category == "course_material"]
        if not ready:
            return []
        names = {doc.id: doc.original_name for doc in documents}
        retrieval = DocumentRetrievalService(self.db, self.ai, self.usage)
        queries = [
            record.setup.professor_prompt,
            record.setup.additional_notes,
            " ".join(part for part in [record.course.label if record.course else "", record.title or ""] if part),
        ]
        excerpts = await retrieval.search(
            record.id, queries, document_names=names, per_query=8, max_excerpts=10, max_chars=20_000
        )
        if len(excerpts) < 8:
            # A thin or empty prompt: add a spread of the material for broad coverage.
            spread = await retrieval.spread([doc.id for doc in ready], document_names=names, per_document=2, max_chars=12_000)
            seen = {excerpt.chunk_id for excerpt in excerpts}
            excerpts.extend(excerpt for excerpt in spread if excerpt.chunk_id not in seen)
        return assign_refs(excerpts[:16])

    # -- Review actions ------------------------------------------------------------

    async def update_enhanced_prompt(self, assessment_id: str, enhanced_prompt: str) -> None:
        record = await self.context.get_assessment(assessment_id)
        if record.spec_status == "none" or not record.exam_spec:
            raise ConflictError("Improve with AI first, then edit the result.", code="spec_missing")
        await self.db.update(
            "exam_projects",
            {
                "enhanced_prompt": enhanced_prompt.strip(),
                # A question plan made from the old prompt no longer applies (see question_plan.py), and the
                # structured spec must follow the edited prompt before it is used (update_spec_to_brief).
                "exam_spec": {
                    **{key: value for key, value in record.exam_spec.items() if key != QUESTION_PLAN_KEY},
                    BRIEF_EDITED_KEY: datetime.now(UTC).isoformat(),
                },
                # An edited prompt needs approving again (a stale one stays stale).
                "spec_status": "stale" if record.spec_status == "stale" else "draft",
                "spec_approved_at": None,
            },
            filters=[("id", "eq", assessment_id), ("professor_id", "eq", self.db.professor_id)],
            columns="id",
        )

    async def update_spec_to_brief(self, record: AssessmentRecord) -> AssessmentRecord:
        """After the professor edited the brief, rewrites the structured spec to say what the edited brief says
        (the professor's settings still win), so the plan, the questions and every check follow one set of
        requirements. Nothing happens when the brief wasn't edited. The result is saved only if the brief
        wasn't edited again (or interpreted anew) meanwhile."""
        envelope = record.exam_spec or {}
        if not envelope.get(BRIEF_EDITED_KEY) or not envelope.get("spec"):
            return record
        brief = record.enhanced_prompt or ""
        current = ExamSpec.model_validate(envelope["spec"])
        framer = DataFramer(record.id)
        async with timed("update_spec_to_brief", self.usage):
            updated = await self.ai.parse(
                purpose="update_spec_to_brief",
                instructions=spec_update_instructions(framer),
                input="\n\n".join(
                    [
                        render_settings(record),
                        "THE EXAMSPEC, AS WRITTEN WITH THE PREVIOUS BRIEF (application data)\n"
                        + json.dumps(current.model_dump(), indent=1),
                        "THE EDITED BRIEF (the professor's own words; it replaces the previous brief)\n" + brief,
                        "Return the updated ExamSpec now.",
                    ]
                ),
                schema=ExamSpec,
                effort="medium",
                verbosity="low",
                max_output_tokens=16_000,
                validate=lambda spec: spec_problems(spec, record),
                usage=self.usage,
            )
        spec = apply_professor_settings(updated, record)

        latest = await self.db.select_one(
            "exam_projects",
            columns="enhanced_prompt, exam_spec, updated_at",
            filters=[("id", "eq", record.id), ("professor_id", "eq", self.db.professor_id)],
        )
        latest_envelope = (latest or {}).get("exam_spec") or {}
        if (
            latest is None
            or latest.get("enhanced_prompt") != record.enhanced_prompt
            or latest_envelope.get(BRIEF_EDITED_KEY) != envelope[BRIEF_EDITED_KEY]
        ):
            # Edited again (or interpreted anew) meanwhile: that version is brought in line when it is used.
            return await self.context.get_assessment(record.id)
        saved = {key: value for key, value in latest_envelope.items() if key != BRIEF_EDITED_KEY}
        saved["spec"] = spec.model_dump()
        saved["spec_updated_to_brief_at"] = datetime.now(UTC).isoformat()
        await self.db.update(
            "exam_projects",
            {"exam_spec": saved},
            filters=[
                ("id", "eq", record.id),
                ("updated_at", "eq", latest["updated_at"]),
                ("professor_id", "eq", self.db.professor_id),
            ],
            columns="id",
        )
        return await self.context.get_assessment(record.id)

    async def approve(self, assessment_id: str) -> tuple[AssessmentRecord, list[DocumentRecord]]:
        """Approves the interpretation. Returns the assessment as approved, and its files."""
        assessment_id = parse_id(assessment_id, what="assessment")
        record, documents = await concurrently(
            self.context.get_assessment(assessment_id), self.context.list_documents(assessment_id)
        )
        if record.spec_status == "none" or not record.exam_spec:
            raise ConflictError("There's no interpretation to approve yet.", code="spec_missing")
        reasons = stale_reasons(record, documents)
        if reasons:
            await self._mark_stale(assessment_id)
            raise ConflictError(
                "Your setup changed since this interpretation, so it can't be approved. Regenerate it first.",
                code="spec_stale",
            )
        approved_at = datetime.now(UTC).isoformat()
        await self.db.update(
            "exam_projects",
            {"spec_status": "approved", "spec_approved_at": approved_at},
            filters=[("id", "eq", assessment_id), ("professor_id", "eq", self.db.professor_id)],
            columns="id",
        )
        return replace(record, spec_status="approved", spec_approved_at=approved_at), documents

    async def require_current(self, assessment_id: str) -> AssessmentRecord:
        """The assessment, while its interpretation matches its setup, approved or not."""
        record = await self.context.get_assessment(assessment_id)
        if record.spec_status == "none" or not record.exam_spec:
            raise ConflictError("Improve with AI first.", code="spec_missing")
        await self.check_current(record, await self.context.list_documents(record.id))
        return record

    async def check_current(self, record: AssessmentRecord, documents: list[DocumentRecord]) -> None:
        """require_current, for an assessment and files that are already loaded."""
        if record.spec_status == "none" or not record.exam_spec:
            raise ConflictError("Improve with AI first.", code="spec_missing")
        if stale_reasons(record, documents):
            await self._mark_stale(record.id)
            raise ConflictError("Your setup changed since this was written. Regenerate it first.", code="spec_stale")

    async def require_approved(self, assessment_id: str) -> tuple[AssessmentRecord, ExamSpec]:
        """The approved, up-to-date spec, or a clear error. Generation always calls this."""
        record = await self.context.get_assessment(assessment_id)
        if record.spec_status != "approved" or not record.exam_spec:
            raise ConflictError("Approve the assessment plan before generating the exam.", code="spec_not_approved")
        return record, await self.approved_spec(record, await self.context.list_documents(record.id))

    async def approved_spec(self, record: AssessmentRecord, documents: list[DocumentRecord]) -> ExamSpec:
        """Like require_approved, for an assessment and files that are already loaded."""
        if record.spec_status != "approved" or not record.exam_spec:
            raise ConflictError("Approve the assessment plan before generating the exam.", code="spec_not_approved")
        if stale_reasons(record, documents):
            await self._mark_stale(record.id)
            raise ConflictError(
                "Your setup changed after the plan was approved. Review and approve the updated plan first.",
                code="spec_stale",
            )
        return ExamSpec.model_validate(record.exam_spec["spec"])

    async def _mark_stale(self, assessment_id: str) -> None:
        await self.db.update(
            "exam_projects",
            {"spec_status": "stale"},
            filters=[("id", "eq", assessment_id), ("professor_id", "eq", self.db.professor_id)],
            columns="id",
        )


def _interpretation_problems(output: InterpretationOutput, record: AssessmentRecord) -> list[str]:
    problems: list[str] = []
    if len(output.enhanced_prompt.strip()) < 60:
        problems.append("enhanced_prompt is too short to guide an exam author; write a complete brief.")
    return problems + spec_problems(output.exam_spec, record)


def spec_problems(spec: ExamSpec, record: AssessmentRecord) -> list[str]:
    """What makes an ExamSpec unusable, whichever step wrote it."""
    problems: list[str] = []
    if spec.question_format and spec.question_format.mcq_percent + spec.question_format.subjective_percent != 100:
        problems.append("question_format percentages must add up to 100.")
    if spec.difficulty and spec.difficulty.easy_percent + spec.difficulty.medium_percent + spec.difficulty.hard_percent != 100:
        problems.append("difficulty percentages must add up to 100.")
    if spec.bloom is None:
        problems.append("exam_spec.bloom is required: give the split of marks across the six Bloom's levels.")
    elif sum(spec.bloom.shares().values()) != 100:
        problems.append("bloom percentages must add up to 100.")
    if (
        spec.question_count_min is not None
        and spec.question_count_max is not None
        and spec.question_count_min > spec.question_count_max
    ):
        problems.append("question_count_min can't be larger than question_count_max.")
    if spec.versions != record.setup.number_of_versions:
        problems.append(f"versions must be {record.setup.number_of_versions}, as the professor set.")
    return problems


def apply_professor_settings(spec: ExamSpec, record: AssessmentRecord) -> ExamSpec:
    """Re-applies every explicit setting, so the AI can't override the professor."""
    setup = record.setup
    spec = spec.model_copy(deep=True)
    spec.versions = setup.number_of_versions
    if record.title:
        spec.assessment_title = record.title
    if record.course:
        spec.course = record.course.label
    if setup.duration_minutes:
        spec.duration_minutes = setup.duration_minutes
        spec.duration_source = "professor"
    elif spec.duration_minutes is None:
        spec.duration_source = None
    # Values the professor stated only in their written instructions keep the
    # model's provenance; values from the form are always the form's.
    if setup.mcq_percentage is not None and setup.subjective_percentage is not None:
        spec.question_format = FormatSpec(
            mcq_percent=setup.mcq_percentage, subjective_percent=setup.subjective_percentage, source="professor"
        )
    if setup.easy_percentage is not None and setup.medium_percentage is not None and setup.hard_percentage is not None:
        spec.difficulty = DifficultySpec(
            easy_percent=setup.easy_percentage,
            medium_percent=setup.medium_percentage,
            hard_percent=setup.hard_percentage,
            source="professor",
        )
    chosen = setup.resolved_bloom()
    if chosen is not None:
        # A preset or the professor's own split. The focus records which.
        spec.bloom = BloomSpec(
            focus=setup.learning_focus,  # type: ignore[arg-type]
            **{f"{level}_percent": share for level, share in chosen.items()},
            source="professor",
        )
    elif spec.bloom is not None:
        # Automatic: ProfPilot's recommendation, keeping the model's provenance
        # (a split the professor wrote in their instructions stays theirs).
        spec.bloom = spec.bloom.model_copy(update={"focus": "automatic"})
    for conflict in bloom_conflicts(spec):
        if conflict not in spec.warnings:
            spec.warnings.append(conflict)
    if (
        spec.question_count_min is not None
        and spec.question_count_max is not None
        and spec.question_count_min > spec.question_count_max
    ):
        spec.question_count_min, spec.question_count_max = spec.question_count_max, spec.question_count_min
    return spec
