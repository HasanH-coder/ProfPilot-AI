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

import logging
from typing import Any

from app.ai.openai_service import OpenAIService, Usage, gather_limited
from app.ai.prompts import DataFramer, rated_exam_instructions
from app.core.config import settings
from app.core.errors import AppError, ConflictError, InvalidInputError, NotFoundError
from app.db.supabase import Database
from app.domain.calibration import STORED_CHARACTERS, Calibration, build_calibration, clip, has_evidence, rating_values, summarize
from app.schemas.ai import ExtractedExam
from app.schemas.common import parse_id
from app.schemas.rated_exams import QuestionRatingIn
from app.services.assessment_context import AssessmentContextService, AssessmentRecord

logger = logging.getLogger("profpilot.rated_exams")

EXAM_COLUMNS = "id, course_id, origin, document_id, exam_project_id, title, created_at"
QUESTION_COLUMNS = "id, rated_exam_id, position, label, prompt, question_type, marks, topic, percent_correct, difficulty, basis"

# Characters of a previous exam sent to list its questions, and the most questions kept from one exam.
_READ_BUDGET = 60_000
_MAX_QUESTIONS = 200
# Ratings written at once.
_WRITE_AT_ONCE = 8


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


def question_text(question: dict[str, Any]) -> str:
    """A generated question as one piece of text: its prompt, its parts and its choices."""
    parts = [question.get("prompt") or ""]
    for part in question.get("subparts") or []:
        parts.append(f"({part.get('label', '')}) {part.get('prompt', '')}")
    for choice in question.get("choices") or []:
        parts.append(f"{choice.get('id', '')}) {choice.get('text', '')}")
    return clip("\n".join(parts), STORED_CHARACTERS)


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
        if len(text) > _READ_BUDGET:
            text = text[:_READ_BUDGET] + "\n[…the rest of this exam was omitted for length…]"

        framer = DataFramer()
        extracted = await self.ai.parse(
            purpose="list_previous_exam_questions",
            instructions=rated_exam_instructions(framer),
            input="List the questions of this previous exam.\n\n"
            + framer.block("previous_exam", f'"{document.original_name}"', text),
            schema=ExtractedExam,
            effort="low",
            verbosity="low",
            max_output_tokens=20_000,
            usage=self.usage,
            model=settings.light_model,
        )
        questions = [q for q in extracted.questions if (q.prompt or "").strip()][:_MAX_QUESTIONS]
        if not questions:
            raise ConflictError("ProfPilot couldn't find any questions in this file.", code="no_questions")

        title = (extracted.title or "").strip() or document.original_name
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
                    "prompt": clip(question.prompt, STORED_CHARACTERS),
                    "question_type": question.type,
                    "marks": question.marks if question.marks is not None and 0 <= question.marks < 10_000 else None,
                    "topic": (question.topic or "").strip()[:120] or None,
                }
                for index, question in enumerate(questions, start=1)
            ],
            columns="id",
        )
        return await self.get(exam["id"])

    # -- Rating ----------------------------------------------------------------------------------

    async def save_ratings(self, rated_exam_id: str, ratings: list[QuestionRatingIn]) -> dict[str, Any]:
        """Saves the professor's ratings. Each is a share of students who got the question right (the level
        follows by the shared scale) or a level; leaving both empty clears the question."""
        exam = await self._exam_row(rated_exam_id)
        questions = await self._questions([exam["id"]])
        known = {row["id"] for row in questions}
        changes: list[tuple[str, dict[str, Any]]] = []
        for rating in ratings:
            question_id = parse_id(rating.question_id, what="question")
            if question_id not in known:
                raise NotFoundError("A question you rated isn't part of this exam.")
            try:
                values = rating_values(rating.percent_correct, rating.difficulty)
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
            if any(has_evidence(row) for row in current):
                return serialize_exam(exam, current)
            await self.db.update(
                "rated_exams",
                {"title": title[:200], "course_id": record.course.id},
                filters=[*self._own(), ("id", "eq", exam["id"])],
                columns="id",
            )
            await self.db.delete("rated_questions", filters=[*self._own(), ("rated_exam_id", "eq", exam["id"])])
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
                    "difficulty": question["difficulty"] if question.get("difficulty") in ("easy", "medium", "hard") else None,
                    "basis": "predicted" if question.get("difficulty") in ("easy", "medium", "hard") else None,
                }
                for index, question in enumerate(questions, start=1)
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

    async def _rows_for_course(self, course_id: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
        exams = await self.db.select(
            "rated_exams",
            columns="id, title",
            filters=[*self._own(), ("course_id", "eq", course_id)],
            order=[("created_at", "asc")],
        )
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

    async def summary_for_course(self, course_id: str) -> dict[str, Any]:
        course_id = parse_id(course_id, what="course")
        rows, _ = await self._rows_for_course(course_id)
        counts = summarize(rows)
        evidence_exams = {row["rated_exam_id"] for row in rows if has_evidence(row)}
        return {"courseId": course_id, "exams": len(evidence_exams), **counts}
