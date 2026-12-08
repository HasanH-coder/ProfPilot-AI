"""Analyses the professor's previous exams once, and keeps the result.

The style profile describes how the professor writes exams (question types,
wording, structure, difficulty, marks). It is kept per assessment with a hash
of the exact files analysed, so it is only recomputed (and paid for) when the
set of previous exams changes. A new assessment reading files another of the
professor's assessments already analysed (a course's rated exams) reuses that
analysis.
"""

import hashlib

from app.ai.openai_service import OpenAIService, Usage
from app.ai.prompts import DataFramer, style_instructions
from app.core.config import settings
from app.db.supabase import Database
from app.schemas.ai import StyleProfile
from app.services.assessment_context import AssessmentContextService, DocumentRecord

# Characters of previous-exam text sent for analysis, shared between the exams.
_STYLE_BUDGET = 60_000
# Part of the cache key: a profile analysed by an older version of this analysis (before each previous
# question was listed, for counting the mix of tasks and the lengths) is analysed again, once.
_ANALYSIS_VERSION = "questions-v1"


def previous_exams(documents: list[DocumentRecord]) -> list[DocumentRecord]:
    """The previous exams there are to analyse (read and ready)."""
    return [doc for doc in documents if doc.category == "previous_exam" and doc.processing_status == "ready"]


class StyleAnalysisService:
    def __init__(self, db: Database, ai: OpenAIService, usage: Usage | None = None) -> None:
        self.db = db
        self.ai = ai
        self.usage = usage or Usage()

    async def ensure_profile(self, assessment_id: str, documents: list[DocumentRecord]) -> StyleProfile | None:
        exams = previous_exams(documents)
        context = AssessmentContextService(self.db)
        existing = await context.get_style_profile(assessment_id)

        if not exams:
            if existing:
                await self.db.delete(
                    "assessment_style_profiles",
                    filters=[("exam_project_id", "eq", assessment_id), ("professor_id", "eq", self.db.professor_id)],
                )
            return None

        files = "|".join(sorted(f"{doc.id}:{doc.content_sha256}" for doc in exams))
        source_hash = hashlib.sha256(f"{_ANALYSIS_VERSION}|{files}".encode()).hexdigest()
        if existing and existing[1].get("source_hash") == source_hash:
            return existing[0]

        # Another of the professor's assessments analysed these very files (a course's rated exams are shared
        # by every assessment written from them): the analysis would be the same, so it is reused, not paid again.
        reused = await self._analysed_elsewhere(source_hash)
        profile, model = reused if reused is not None else await self._analyse(exams)
        values = {
            "source_hash": source_hash,
            "source_document_ids": [doc.id for doc in exams],
            "profile": profile.model_dump(),
            "model": model,
        }
        if existing:
            await self.db.update(
                "assessment_style_profiles",
                values,
                filters=[("exam_project_id", "eq", assessment_id), ("professor_id", "eq", self.db.professor_id)],
                columns="id",
            )
        else:
            await self.db.insert("assessment_style_profiles", {"exam_project_id": assessment_id, **values}, columns="id")
        return profile

    async def _analysed_elsewhere(self, source_hash: str) -> tuple[StyleProfile, str] | None:
        """The profile another of the professor's assessments has for exactly these files, if any."""
        rows = await self.db.select(
            "assessment_style_profiles",
            columns="profile, model",
            filters=[("professor_id", "eq", self.db.professor_id), ("source_hash", "eq", source_hash)],
            limit=1,
        )
        if not rows:
            return None
        try:
            return StyleProfile.model_validate(rows[0]["profile"]), rows[0].get("model") or settings.light_model
        except ValueError:
            return None

    async def _analyse(self, exams: list[DocumentRecord]) -> tuple[StyleProfile, str]:
        """Reads the previous exams and describes how the professor writes them (one model call)."""
        framer = DataFramer()
        per_exam = _STYLE_BUDGET // len(exams)
        blocks: list[str] = []
        for doc in exams:
            rows = await self.db.select(
                "document_chunks",
                columns="content, location_label",
                filters=[("document_id", "eq", doc.id), ("professor_id", "eq", self.db.professor_id)],
                order=[("chunk_index", "asc")],
            )
            text = "\n\n".join(row["content"] for row in rows)
            if len(text) > per_exam:
                text = text[:per_exam] + "\n[…the rest of this exam was omitted for length…]"
            blocks.append(framer.block("previous_exam", f'"{doc.original_name}"', text))

        # Routine reading: the light model. The profile records the model that made it.
        model = settings.light_model
        profile = await self.ai.parse(
            purpose="analyze_previous_exams",
            instructions=style_instructions(framer),
            input=(f"Analyse these {len(exams)} previous exam(s) by the same professor.\n\n" + "\n\n".join(blocks)),
            schema=StyleProfile,
            effort="medium",
            verbosity="low",
            max_output_tokens=20_000,
            usage=self.usage,
            model=model,
        )
        profile.exams_analyzed = len(exams)
        return profile, model
