"""Rated exams: previous exams (and exams ProfPilot wrote) whose questions carry a difficulty level.

This is how "easy, medium and hard" is tied to one professor's own students:

1. The professor saves a previous exam in Sources. ProfPilot lists its questions (`create_from_document`).
2. For each question the professor enters the share of students who answered it correctly, or picks a
   level from experience (`save_ratings`). A share becomes a level by the shared scale in
   `domain/difficulty_scale.py`, in code, never by the AI.
3. When an assessment is written from the rated exams, the AI is shown real examples of what easy,
   medium and hard questions were for these students (`calibration_for_course`).
4. An exam ProfPilot writes is added too (`sync_generated`), each question with the level ProfPilot
   expected. Those stay marked "predicted" and are never shown to the AI as evidence until the professor
   enters how students actually did.

All reads and writes go through the professor's own database connection (Row Level Security).
"""

import asyncio
import logging
from typing import Any

from app.ai.openai_service import OpenAIService, Usage, gather_limited
from app.ai.prompts import DataFramer, level_suggestion_instructions, rated_exam_instructions
from app.core.config import settings
from app.core.errors import AppError, ConflictError, InvalidInputError, NotFoundError
from app.db.supabase import Database
from app.domain.calibration import (
    COMPARISON_CHARACTERS,
    Calibration,
    Example,
    build_calibration,
    has_evidence,
    rating_values,
    render_calibration,
    render_level_definitions,
    summarize,
)
from app.domain.choice_counts import clean_counts, generated_choices, listed_choices, question_choices
from app.domain.difficulty_scale import LEVELS, describe_scale
from app.schemas.ai import ExtractedExam, ExtractedQuestion, LevelDefinitions, LevelSuggestions
from app.schemas.common import parse_id
from app.schemas.rated_exams import QuestionRatingIn
from app.services.assessment_context import AssessmentContextService, AssessmentRecord

logger = logging.getLogger("profpilot.rated_exams")

EXAM_COLUMNS = "id, course_id, origin, document_id, exam_project_id, title, created_at"
QUESTION_COLUMNS = (
    "id, rated_exam_id, position, label, prompt, question_type, marks, topic, percent_correct, difficulty, basis, "
    "predicted_difficulty, choices, choice_counts"
)

# Characters of a previous exam sent in one request to list its questions. A longer exam is read in parts
# of this size, each starting a little before the last one ended, so a question cut at a part's end is
# whole in the next. The parts' lists are then joined, dropping the questions both of them listed.
_READ_BUDGET = 60_000
_PART_OVERLAP = 4_000
# The most parts read (about 450,000 characters, far beyond any exam), and how many at once.
_MAX_PARTS = 8
_PARTS_AT_ONCE = 4
_MAX_QUESTIONS = 200
# Ratings written at once.
_WRITE_AT_ONCE = 8
# How far back and ahead of a seam between two parts a repeated question is looked for.
_SEAM = 3


def split_exam_text(text: str) -> list[str]:
    """The exam's text in parts of at most `_READ_BUDGET` characters, each but the first starting
    `_PART_OVERLAP` characters before the previous one ended. A part ends at a line break where it can."""
    if len(text) <= _READ_BUDGET:
        return [text]
    parts: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + _READ_BUDGET, len(text))
        if end < len(text):
            cut = text.rfind("\n", start + _READ_BUDGET // 2, end)
            if cut > start:
                end = cut
        parts.append(text[start:end])
        if end >= len(text):
            break
        start = max(end - _PART_OVERLAP, start + 1)
    return parts


def _same_question(a: ExtractedQuestion, b: ExtractedQuestion) -> bool:
    """Whether two entries listed on either side of a seam are one question (one may be cut short)."""
    if a.label.strip().lower() != b.label.strip().lower():
        return False
    first, second = (" ".join(q.prompt.split()).lower() for q in (a, b))
    shorter, longer = sorted((first, second), key=len)
    return bool(shorter) and shorter[:60] in longer


def join_parts(parts: list[list[ExtractedQuestion]]) -> list[ExtractedQuestion]:
    """The questions of every part in order, each once: a question listed at the end of one part and again
    at the start of the next (the overlap) is kept once, in its longer (uncut) form."""
    joined: list[ExtractedQuestion] = []
    for questions in parts:
        seam = len(joined)
        for index, question in enumerate(questions):
            if index < _SEAM:
                match = next((i for i in range(max(0, seam - _SEAM), seam) if _same_question(joined[i], question)), None)
                if match is not None:
                    if len(question.prompt) > len(joined[match].prompt):
                        joined[match] = question
                    continue
            joined.append(question)
    return joined


def serialize_question(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "position": row["position"],
        "label": row["label"],
        "prompt": row["prompt"],
        "questionType": row.get("question_type"),
        "marks": float(row["marks"]) if row.get("marks") is not None else None,
        "topic": row.get("topic"),
        "percentCorrect": float(row["percent_correct"]) if row.get("percent_correct") is not None else None,
        "difficulty": row.get("difficulty"),
        "basis": row.get("basis"),
        "predictedDifficulty": row.get("predicted_difficulty"),
        "choices": question_choices(row),
        "choiceCounts": row.get("choice_counts"),
    }


def serialize_exam(exam: dict[str, Any], questions: list[dict[str, Any]]) -> dict[str, Any]:
    ordered = sorted(questions, key=lambda row: row["position"])
    return {
        "id": exam["id"],
        "courseId": exam["course_id"],
        "origin": exam["origin"],
        "documentId": exam.get("document_id"),
        "assessmentId": exam.get("exam_project_id"),
        "title": exam["title"],
        "questions": [serialize_question(row) for row in ordered],
        "ratedCount": sum(1 for row in ordered if has_evidence(row)),
        "predictedCount": sum(1 for row in ordered if row.get("basis") == "predicted"),
        "unratedCount": sum(1 for row in ordered if row.get("difficulty") is None),
    }


async def course_definitions(db: Database, course_id: str | None) -> LevelDefinitions | None:
    """What easy, medium and hard mean in the course, in words (see services/level_definitions.py): None when
    it has none, or there is no course."""
    if not course_id:
        return None
    row = await db.select_one(
        "course_level_definitions",
        columns="easy, medium, hard",
        filters=[("professor_id", "eq", db.professor_id), ("course_id", "eq", course_id)],
    )
    return LevelDefinitions(easy=row["easy"], medium=row["medium"], hard=row["hard"]) if row else None


def question_text(question: dict[str, Any]) -> str:
    """A generated question as one piece of text: its prompt, its parts and its choices."""
    parts = [question.get("prompt") or ""]
    for part in question.get("subparts") or []:
        parts.append(f"({part.get('label', '')}) {part.get('prompt', '')}")
    for choice in question.get("choices") or []:
        parts.append(f"{choice.get('id', '')}) {choice.get('text', '')}")
    return "\n".join(parts).strip()


class RatedExamService:
    def __init__(self, db: Database, ai: OpenAIService | None = None, usage: Usage | None = None) -> None:
        self.db = db
        self.ai = ai
        self.usage = usage or Usage()

    def _own(self) -> list[tuple[str, str, Any]]:
        return [("professor_id", "eq", self.db.professor_id)]

    # -- Reading -----------------------------------------------------------------------------

    async def _questions(self, exam_ids: list[str]) -> list[dict[str, Any]]:
        if not exam_ids:
            return []
        return await self.db.select(
            "rated_questions",
            columns=QUESTION_COLUMNS,
            filters=[*self._own(), ("rated_exam_id", "in", exam_ids)],
            order=[("position", "asc")],
        )

    async def list_for_course(self, course_id: str) -> list[dict[str, Any]]:
        course_id = parse_id(course_id, what="course")
        exams = await self.db.select(
            "rated_exams",
            columns=EXAM_COLUMNS,
            filters=[*self._own(), ("course_id", "eq", course_id)],
            order=[("created_at", "desc")],
        )
        questions = await self._questions([exam["id"] for exam in exams])
        return [serialize_exam(exam, [q for q in questions if q["rated_exam_id"] == exam["id"]]) for exam in exams]

    async def _exam_row(self, rated_exam_id: str) -> dict[str, Any]:
        rated_exam_id = parse_id(rated_exam_id, what="exam")
        row = await self.db.select_one("rated_exams", columns=EXAM_COLUMNS, filters=[*self._own(), ("id", "eq", rated_exam_id)])
        if row is None:
            raise NotFoundError("This exam doesn't exist, or you don't have access to it.")
        return row

    async def get(self, rated_exam_id: str) -> dict[str, Any]:
        exam = await self._exam_row(rated_exam_id)
        return serialize_exam(exam, await self._questions([exam["id"]]))

    # -- Uploaded previous exams -----------------------------------------------------------

    async def create_from_document(self, document_id: str) -> dict[str, Any]:
        """Lists the questions of a previous exam saved in Sources, ready to be rated. Asking again for the
        same file returns what is already there (and what the professor already rated)."""
        if self.ai is None:
            raise AppError("The AI service isn't available here.", code="not_configured")
        document = await AssessmentContextService(self.db).get_document(document_id)
        if document.category != "previous_exam" or document.exam_project_id is not None or not document.course_id:
            raise NotFoundError("This file isn't a previous exam saved in Sources.")
        existing = await self.db.select_one(
            "rated_exams", columns=EXAM_COLUMNS, filters=[*self._own(), ("document_id", "eq", document.id)]
        )
        if existing:
            return await self.get(existing["id"])
        if document.processing_status != "ready":
            raise ConflictError("ProfPilot is still reading this file. Try again in a moment.", code="document_not_ready")

        chunks = await self.db.select(
            "document_chunks",
            columns="content",
            filters=[("document_id", "eq", document.id), ("professor_id", "eq", self.db.professor_id)],
            order=[("chunk_index", "asc")],
        )
        text = "\n\n".join(chunk["content"] for chunk in chunks)
        if not text.strip():
            raise ConflictError("ProfPilot couldn't find any text in this file to list its questions from.", code="no_text")
        parts = split_exam_text(text)
        if len(parts) > _MAX_PARTS:
            logger.warning("Previous exam %s is longer than %d parts; the rest is not listed", document.id, _MAX_PARTS)
            parts = parts[:_MAX_PARTS]
            parts[-1] += "\n[…the rest of this exam was omitted for length…]"

        framer = DataFramer()
        instructions = rated_exam_instructions(framer)

        async def read(number: int, part: str) -> ExtractedExam:
            where = (
                ""
                if len(parts) == 1
                else f"This is part {number} of {len(parts)} of the exam, which was too long to send at once; the "
                "parts overlap a little. Text before the first question number in this part belongs to a question "
                "listed in the previous part: skip it. If the part ends in the middle of a question, list it as far "
                "as it goes.\n\n"
            )
            return await self.ai.parse(
                purpose="list_previous_exam_questions",
                instructions=instructions,
                input="List the questions of this previous exam.\n\n"
                + where
                + framer.block("previous_exam", f'"{document.original_name}"', part),
                schema=ExtractedExam,
                effort="low",
                verbosity="low",
                max_output_tokens=20_000,
                usage=self.usage,
                model=settings.light_model,
            )

        extracted: list[ExtractedExam] = await gather_limited(
            _PARTS_AT_ONCE, [read(number, part) for number, part in enumerate(parts, start=1)]
        )
        listed = join_parts([[q for q in exam.questions if (q.prompt or "").strip()] for exam in extracted])
        questions = listed[:_MAX_QUESTIONS]
        if not questions:
            raise ConflictError("ProfPilot couldn't find any questions in this file.", code="no_questions")

        title = next((exam.title.strip() for exam in extracted if (exam.title or "").strip()), "") or document.original_name
        try:
            created = await self.db.insert(
                "rated_exams",
                {"course_id": document.course_id, "origin": "uploaded", "document_id": document.id, "title": title[:200]},
                columns=EXAM_COLUMNS,
            )
        except AppError:
            # Two requests for the same file at once: the other one's list is the one to use.
            raced = await self.db.select_one(
                "rated_exams", columns=EXAM_COLUMNS, filters=[*self._own(), ("document_id", "eq", document.id)]
            )
            if raced:
                return await self.get(raced["id"])
            raise
        exam = created[0]
        await self.db.insert(
            "rated_questions",
            [
                {
                    "rated_exam_id": exam["id"],
                    "position": index,
                    "label": (question.label or str(index)).strip()[:20] or str(index),
                    "prompt": question.prompt.strip(),
                    "question_type": question.type,
                    "marks": question.marks if question.marks is not None and 0 <= question.marks < 10_000 else None,
                    "topic": (question.topic or "").strip()[:120] or None,
                    "choices": listed_choices(question.choices) if question.type == "mcq" else None,
                }
                for index, question in enumerate(questions, start=1)
            ],
            columns="id",
        )
        return await self.get(exam["id"])

    # -- Rating ----------------------------------------------------------------------------------

    async def save_ratings(self, rated_exam_id: str, ratings: list[QuestionRatingIn]) -> dict[str, Any]:
        """Saves the professor's ratings. Each is a share of students who got the question right (the level
        follows by the shared scale) or a level; leaving both empty clears the question. For multiple choice, a
        rating may also carry how many students picked each choice (left out, what was saved stays)."""
        exam = await self._exam_row(rated_exam_id)
        questions = {row["id"]: row for row in await self._questions([exam["id"]])}
        changes: list[tuple[str, dict[str, Any]]] = []
        for rating in ratings:
            question_id = parse_id(rating.question_id, what="question")
            if question_id not in questions:
                raise NotFoundError("A question you rated isn't part of this exam.")
            try:
                values = rating_values(rating.percent_correct, rating.difficulty)
            except ValueError as error:
                raise InvalidInputError(str(error)) from error
            if values["difficulty"] is None and (predicted := questions[question_id].get("predicted_difficulty")):
                # A cleared rating of a question ProfPilot wrote goes back to the level it expected.
                values = {**values, "difficulty": predicted, "basis": "predicted"}
            if "choice_counts" in rating.model_fields_set:
                try:
                    values = {**values, "choice_counts": clean_counts(questions[question_id], rating.choice_counts)}
                except ValueError as error:
                    raise InvalidInputError(str(error)) from error
            changes.append((question_id, values))

        async def write(question_id: str, values: dict[str, Any]) -> None:
            await self.db.update(
                "rated_questions",
                values,
                filters=[*self._own(), ("id", "eq", question_id), ("rated_exam_id", "eq", exam["id"])],
                columns="id",
            )

        await gather_limited(_WRITE_AT_ONCE, [write(question_id, values) for question_id, values in changes])
        return await self.get(exam["id"])

    async def suggest_levels(self, rated_exam_id: str, *, redo: bool = False) -> dict[str, Any]:
        """Suggests a level for every question of a previous exam the professor hasn't rated yet (with `redo`,
        ProfPilot's earlier suggestions are made again too, e.g. after the course's definitions changed). Each is
        saved as ProfPilot's suggestion (basis "predicted"): shown to the professor to accept or change, and never
        used as evidence of how students did until they do. Questions the professor rated are left exactly as
        they are."""
        if self.ai is None:
            raise AppError("The AI service isn't available here.", code="not_configured")
        exam = await self._exam_row(rated_exam_id)
        if exam["origin"] != "uploaded":
            raise ConflictError(
                "ProfPilot already gave the levels it expected for an exam it wrote. Enter how students did instead.",
                code="generated_exam",
            )
        questions = await self._questions([exam["id"]])
        todo = [row for row in questions if row.get("difficulty") is None or (redo and row.get("basis") == "predicted")]
        if not todo:
            return serialize_exam(exam, questions)

        framer = DataFramer()
        # The professor's ratings of the course's other exams show what the levels mean for their students, and
        # the course's definitions say it in words.
        (rows, titles), definitions = await asyncio.gather(
            self._rows_for_course(exam["course_id"]), course_definitions(self.db, exam["course_id"])
        )
        calibration = build_calibration([row for row in rows if row["rated_exam_id"] != exam["id"]], titles)
        listing = "\n\n".join(
            f"Q{number} [{row.get('question_type') or 'question'}"
            + (f", {float(row['marks']):g} marks" if row.get("marks") is not None else "")
            + (f", {row['topic']}" if row.get("topic") else "")
            + f"]\n{row['prompt']}"
            for number, row in enumerate(todo, start=1)
        )
        expected = set(range(1, len(todo) + 1))

        def problems(result: LevelSuggestions) -> list[str]:
            numbers = [suggestion.number for suggestion in result.suggestions]
            if sorted(numbers) != sorted(expected):
                return [f"Give exactly one suggestion for each of questions 1 to {len(todo)}, by their numbers."]
            return []

        result = await self.ai.parse(
            purpose="suggest_levels",
            instructions=level_suggestion_instructions(framer, describe_scale()),
            input="\n\n".join(
                part
                for part in [
                    render_level_definitions(definitions, framer),
                    render_calibration(calibration, framer),
                    "THE QUESTIONS TO SUGGEST A LEVEL FOR (application data)\n"
                    + framer.block("previous_exam", exam["title"], listing),
                ]
                if part
            ),
            schema=LevelSuggestions,
            effort="medium",
            verbosity="low",
            max_output_tokens=8_000,
            validate=problems,
            usage=self.usage,
            model=settings.light_model,
        )
        levels = {suggestion.number: suggestion.difficulty for suggestion in result.suggestions}

        async def write(row: dict[str, Any], level: str) -> None:
            # Only a question still as it was (unrated, or ProfPilot's suggestion): one the professor rated
            # meanwhile keeps their rating.
            still = ("difficulty", "is", None) if row.get("difficulty") is None else ("basis", "eq", "predicted")
            await self.db.update(
                "rated_questions",
                {"difficulty": level, "basis": "predicted", "predicted_difficulty": level},
                filters=[*self._own(), ("id", "eq", row["id"]), ("rated_exam_id", "eq", exam["id"]), still],
                columns="id",
            )

        await gather_limited(
            _WRITE_AT_ONCE, [write(row, levels[number]) for number, row in enumerate(todo, start=1) if number in levels]
        )
        return await self.get(exam["id"])

    async def delete(self, rated_exam_id: str) -> None:
        """Removes an exam ProfPilot wrote from the list. A previous exam leaves with its file in Sources."""
        exam = await self._exam_row(rated_exam_id)
        if exam["origin"] != "generated":
            raise ConflictError("Remove the file from Sources to remove this exam.", code="uploaded_exam")
        await self.db.delete("rated_exams", filters=[*self._own(), ("id", "eq", exam["id"])])

    # -- Exams ProfPilot wrote -------------------------------------------------------------------

    async def sync_generated(self, assessment_id: str) -> dict[str, Any] | None:
        """Records the exam written for this assessment among its course's rated exams, each question with
        the level ProfPilot expected (basis "predicted").

        Predictions are refreshed each time. But once the professor has rated any question of it, the exam is
        left exactly as they rated it (their work is never overwritten, even if the exam is generated again).
        Returns None when the assessment has no course or no exam yet."""
        from app.services.exam_store import ExamStore  # noqa: PLC0415 (exam_store is heavy and imports much of the app)

        assessment_id = parse_id(assessment_id, what="assessment")
        record = await AssessmentContextService(self.db).get_assessment(assessment_id)
        if record.course is None:
            return None
        exam_row = await self.db.select_one(
            "exams", columns="id", filters=[*self._own(), ("exam_project_id", "eq", assessment_id)]
        )
        if exam_row is None:
            return None
        full = await ExamStore(self.db).load(exam_row["id"])
        if not full.versions:
            return None
        questions = full.version_questions(full.primary_version["id"])
        if not questions:
            return None

        title = f"{record.title or 'Untitled assessment'} (written by ProfPilot)"
        existing = await self.db.select_one(
            "rated_exams", columns=EXAM_COLUMNS, filters=[*self._own(), ("exam_project_id", "eq", assessment_id)]
        )
        if existing is None:
            exam = (
                await self.db.insert(
                    "rated_exams",
                    {
                        "course_id": record.course.id,
                        "origin": "generated",
                        "exam_project_id": assessment_id,
                        "title": title[:200],
                    },
                    columns=EXAM_COLUMNS,
                )
            )[0]
        else:
            exam = existing
            current = await self._questions([exam["id"]])
            # Counts of the choices students picked are the professor's work too.
            if any(has_evidence(row) or row.get("choice_counts") for row in current):
                return serialize_exam(exam, current)
            await self.db.update(
                "rated_exams",
                {"title": title[:200], "course_id": record.course.id},
                filters=[*self._own(), ("id", "eq", exam["id"])],
                columns="id",
            )
            await self.db.delete("rated_questions", filters=[*self._own(), ("rated_exam_id", "eq", exam["id"])])
        levels = [question["difficulty"] if question.get("difficulty") in LEVELS else None for question in questions]
        await self.db.insert(
            "rated_questions",
            [
                {
                    "rated_exam_id": exam["id"],
                    "position": index,
                    "label": str(index),
                    "prompt": question_text(question),
                    "question_type": question.get("type"),
                    "marks": float(question["points"]) if question.get("points") is not None else None,
                    "topic": ((question.get("concepts") or [None])[0] or "")[:120] or None,
                    "percent_correct": None,
                    "difficulty": level,
                    "basis": "predicted" if level else None,
                    # Kept when the professor enters how students did, to compare with it.
                    "predicted_difficulty": level,
                    # Its choices with the key and the error behind each wrong one, to set against the counts.
                    "choices": generated_choices(question),
                }
                for index, (question, level) in enumerate(zip(questions, levels, strict=True), start=1)
            ],
            columns="id",
        )
        return await self.get(exam["id"])

    async def sync_generated_quietly(self, assessment_id: str) -> None:
        """`sync_generated` for a job that must not fail because of it: a problem is logged, not raised."""
        try:
            await self.sync_generated(assessment_id)
        except Exception:
            logger.warning("Could not record the exam of assessment %s among the rated exams", assessment_id, exc_info=True)

    # -- What the AI is shown ------------------------------------------------------------------

    async def _rows_for_course(
        self, course_id: str, *, excluding: str | None = None
    ) -> tuple[list[dict[str, Any]], dict[str, str]]:
        """The course's rated questions and its exams' titles, without the exam written for the assessment
        `excluding` (if any)."""
        exams = await self.db.select(
            "rated_exams",
            columns="id, title, exam_project_id",
            filters=[*self._own(), ("course_id", "eq", course_id)],
            order=[("created_at", "asc")],
        )
        exams = [exam for exam in exams if excluding is None or exam.get("exam_project_id") != excluding]
        rows = await self._questions([exam["id"] for exam in exams])
        return rows, {exam["id"]: exam["title"] for exam in exams}

    async def calibration_for_course(self, course_id: str) -> Calibration | None:
        """What the course's rated exams say about difficulty, or None when none has evidence yet."""
        rows, titles = await self._rows_for_course(parse_id(course_id, what="course"))
        return build_calibration(rows, titles)

    async def calibration_for_assessment(self, record: AssessmentRecord) -> Calibration | None:
        """The calibration an assessment is written with: none when it has no course or the professor chose
        not to use the course's rated exams for it."""
        if record.course is None or not record.use_rated_exams:
            return None
        return await self.calibration_for_course(record.course.id)

    async def definitions_for_assessment(self, record: AssessmentRecord) -> LevelDefinitions | None:
        """What the levels mean in the assessment's course, in the professor's (or ProfPilot's) words. Used even
        when the course's rated exams are not: they are what the professor said the levels mean, not evidence."""
        return await course_definitions(self.db, record.course.id if record.course else None)

    async def references_for_assessment(self, record: AssessmentRecord) -> list[Example]:
        """The rated questions an assessment's questions are compared with, a few per level, each whole as saved:
        none when it has no course or the professor chose not to use the course's rated exams for it. Its own exam
        is left out, so no question is compared with itself."""
        if record.course is None or not record.use_rated_exams:
            return []
        rows, titles = await self._rows_for_course(record.course.id, excluding=record.id)
        calibration = build_calibration(rows, titles, characters=COMPARISON_CHARACTERS)
        return [example for level in LEVELS for example in calibration.examples[level]] if calibration else []

    async def summary_for_course(self, course_id: str) -> dict[str, Any]:
        course_id = parse_id(course_id, what="course")
        rows, _ = await self._rows_for_course(course_id)
        counts = summarize(rows)
        evidence_exams = {row["rated_exam_id"] for row in rows if has_evidence(row)}
        return {"courseId": course_id, "exams": len(evidence_exams), **counts}
