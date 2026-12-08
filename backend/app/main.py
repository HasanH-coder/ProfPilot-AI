"""FastAPI application entry point. Run from backend/ with: uvicorn app.main:app --reload"""

import logging
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import assessments, assistant, exams, health, preferences, rated_exams
from app.core.config import settings
from app.core.errors import install_error_handlers
from app.db.supabase import close_http_client
from app.powerpoint.api import router as powerpoint_router
from app.powerpoint.jobs import presentation_jobs
from app.services.jobs import job_runner

# Application logs carry ids, sizes and timings only: never prompts, files or keys.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx2").setLevel(logging.WARNING)
logging.getLogger("openai").setLevel(logging.WARNING)
if settings.log_file:
    log_path = Path(settings.log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_path, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger("profpilot").addHandler(handler)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    # Running jobs are recorded as interrupted (with what they left under way) while the database can still be reached.
    await job_runner.shutdown()
    await presentation_jobs.shutdown()
    await close_http_client()


app = FastAPI(title=settings.app_name, lifespan=lifespan)

# Let the Next.js frontend, which runs on a different origin, call this API from the browser.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # So the browser can read the file name of a downloaded PDF.
    expose_headers=["Content-Disposition"],
)

install_error_handlers(app)

app.include_router(health.router)
app.include_router(assessments.router)
app.include_router(exams.router)
app.include_router(assistant.router)
app.include_router(preferences.router)
app.include_router(rated_exams.router)
app.include_router(powerpoint_router)
