"""Rated exams: previous exams whose questions the professor rates, so difficulty means what their students saw.

Every route needs a signed-in professor and works through their own database connection, so Row Level
Security applies on top of the checks here.
"""

from fastapi import APIRouter, Depends, Response, status

from app.ai.openai_service import OpenAIService
from app.api.deps import get_ai, get_db
from app.db.supabase import Database
from app.schemas.ai import LevelDefinitions
from app.schemas.common import parse_id
from app.schemas.rated_exams import (
    CalibrationSummaryOut,
    CreateRatedExamIn,
    LevelDefinitionsIn,
    LevelDefinitionsOut,
    RatedExamOut,
    SaveRatingsIn,
)
from app.services.level_definitions import LevelDefinitionService
from app.services.rated_exams import RatedExamService

router = APIRouter(prefix="/api", tags=["rated-exams"])


@router.get("/courses/{course_id}/rated-exams")
async def list_rated_exams(course_id: str, db: Database = Depends(get_db)) -> list[RatedExamOut]:
    """Every exam of the course with its questions: saved previous exams and exams ProfPilot wrote."""
    return [RatedExamOut.model_validate(exam) for exam in await RatedExamService(db).list_for_course(course_id)]


@router.get("/courses/{course_id}/rated-exams/summary")
async def rated_exams_summary(course_id: str, db: Database = Depends(get_db)) -> CalibrationSummaryOut:
    """How many questions of the course carry the professor's own evidence, for the generation page."""
    return CalibrationSummaryOut.model_validate(await RatedExamService(db).summary_for_course(course_id))


@router.get("/courses/{course_id}/level-definitions")
async def get_level_definitions(course_id: str, db: Database = Depends(get_db)) -> LevelDefinitionsOut | None:
    """What easy, medium and hard mean in the course, or null when nothing is written yet."""
    row = await LevelDefinitionService(db).get(course_id)
    return LevelDefinitionsOut.model_validate(row) if row else None


@router.put("/courses/{course_id}/level-definitions")
async def save_level_definitions(course_id: str, body: LevelDefinitionsIn, db: Database = Depends(get_db)) -> LevelDefinitionsOut:
    """Saves the professor's own definitions of the levels."""
    definitions = LevelDefinitions(easy=body.easy, medium=body.medium, hard=body.hard)
    return LevelDefinitionsOut.model_validate(await LevelDefinitionService(db).save(course_id, definitions))


@router.post("/courses/{course_id}/level-definitions/draft")
async def draft_level_definitions(
    course_id: str, db: Database = Depends(get_db), ai: OpenAIService = Depends(get_ai)
) -> LevelDefinitionsOut:
    """ProfPilot writes the definitions, from the professor's ratings or else from the course material."""
    return LevelDefinitionsOut.model_validate(await LevelDefinitionService(db, ai).draft(course_id))


@router.post("/courses/{course_id}/level-definitions/rerate")
async def rerate_with_definitions(
    course_id: str, db: Database = Depends(get_db), ai: OpenAIService = Depends(get_ai)
) -> list[RatedExamOut]:
    """Suggests the levels of the course's previous exams again by the definitions; the professor's ratings stay."""
    exams = await LevelDefinitionService(db, ai).rerate(course_id)
    return [RatedExamOut.model_validate(exam) for exam in exams]


@router.post("/rated-exams", status_code=status.HTTP_201_CREATED)
async def create_rated_exam(
    body: CreateRatedExamIn, db: Database = Depends(get_db), ai: OpenAIService = Depends(get_ai)
) -> RatedExamOut:
    """Lists the questions of a previous exam saved in Sources, ready to be rated."""
    document_id = parse_id(body.document_id, what="file")
    return RatedExamOut.model_validate(await RatedExamService(db, ai).create_from_document(document_id))


@router.get("/rated-exams/{rated_exam_id}")
async def get_rated_exam(rated_exam_id: str, db: Database = Depends(get_db)) -> RatedExamOut:
    return RatedExamOut.model_validate(await RatedExamService(db).get(rated_exam_id))


@router.put("/rated-exams/{rated_exam_id}/ratings")
async def save_ratings(rated_exam_id: str, body: SaveRatingsIn, db: Database = Depends(get_db)) -> RatedExamOut:
    """Saves how hard each question was: the share of students who got it right, or a level."""
    return RatedExamOut.model_validate(await RatedExamService(db).save_ratings(rated_exam_id, body.ratings))


@router.post("/rated-exams/{rated_exam_id}/suggestions")
async def suggest_levels(rated_exam_id: str, db: Database = Depends(get_db), ai: OpenAIService = Depends(get_ai)) -> RatedExamOut:
    """Suggests a level for each question of a previous exam not rated yet, for the professor to accept or change."""
    return RatedExamOut.model_validate(await RatedExamService(db, ai).suggest_levels(rated_exam_id))


@router.delete("/rated-exams/{rated_exam_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rated_exam(rated_exam_id: str, db: Database = Depends(get_db)) -> Response:
    """Removes an exam ProfPilot wrote from the course's list."""
    await RatedExamService(db).delete(rated_exam_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
