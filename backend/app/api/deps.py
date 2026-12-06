"""Dependencies shared by the API routes."""

from fastapi import Depends, Request

from app.ai.openai_service import OpenAIService, get_openai_service
from app.core.limits import admit_ai_request
from app.core.security import CurrentProfessor, get_current_professor
from app.db.supabase import Database, SupabaseDatabase


def get_db(professor: CurrentProfessor = Depends(get_current_professor)) -> Database:
    """The database, as the signed-in professor (Row Level Security applies)."""
    return SupabaseDatabase(professor)


def get_ai(request: Request, db: Database = Depends(get_db)) -> OpenAIService:
    """The AI service. A request other than a read counts against the professor's AI request limit
    (see app/core/limits.py): reading a status or a page never does."""
    if request.method not in ("GET", "HEAD"):
        admit_ai_request(db.professor_id)
    return get_openai_service()
