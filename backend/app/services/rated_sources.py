"""Which saved previous exams an assessment reads when it is written from the course's rated exams.

Kept apart from rated_exams.py so assessment_context.py can use it without importing the whole service.
"""

from app.db.supabase import Database
from app.domain.calibration import has_evidence


async def rated_document_ids(db: Database, course_id: str) -> list[str]:
    """The course's saved previous exams (files in Sources) in which the professor has rated at least one
    question: the files an assessment reads for style, with the difficulty of their questions known."""
    own = ("professor_id", "eq", db.professor_id)
    exams = await db.select(
        "rated_exams",
        columns="id, document_id",
        filters=[own, ("course_id", "eq", course_id), ("origin", "eq", "uploaded")],
        order=[("created_at", "asc")],
    )
    if not exams:
        return []
    questions = await db.select(
        "rated_questions",
        columns="rated_exam_id, difficulty, basis",
        filters=[own, ("rated_exam_id", "in", [exam["id"] for exam in exams])],
    )
    rated = {row["rated_exam_id"] for row in questions if has_evidence(row)}
    return [exam["document_id"] for exam in exams if exam["id"] in rated and exam.get("document_id")]
