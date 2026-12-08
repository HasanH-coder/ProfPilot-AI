"""What easy, medium and hard mean in each course, in words the professor can read and edit.

ProfPilot writes the first version: from the professor's ratings when the course has some, else from the
course material. The professor may rewrite it; from then on it is theirs. The definitions are shown to the AI
wherever it chooses a level: suggesting levels for a previous exam, and planning and writing new exams.
"""

import logging
from typing import Any

from app.ai.openai_service import OpenAIService, Usage, gather_limited
from app.ai.prompts import DataFramer, level_definition_instructions
from app.core.config import settings
from app.core.errors import AppError, InvalidInputError, NotFoundError
from app.db.supabase import Database
from app.domain.calibration import render_calibration
from app.domain.difficulty_scale import LEVELS, describe_scale
from app.schemas.ai import LevelDefinitions
from app.schemas.common import parse_id
from app.services.rated_exams import RatedExamService, course_definitions

logger = logging.getLogger("profpilot.level_definitions")

COLUMNS = "id, course_id, easy, medium, hard, source, written_from, updated_at"
# The most words ProfPilot may use for one level (the prompt asks for 60), and the stored limit in characters.
_MAX_WORDS = 90
_MAX_CHARACTERS = 1000
# Course files listed when the definitions are written from the material.
_MAX_FILES = 30
# Suggestions made for this many exams at once when the course is rated again.
_EXAMS_AT_ONCE = 2


def serialize(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "courseId": row["course_id"],
        "easy": row["easy"],
        "medium": row["medium"],
        "hard": row["hard"],
        "source": row["source"],
        "writtenFrom": row.get("written_from"),
        "updatedAt": row.get("updated_at"),
    }


def _problems(result: LevelDefinitions) -> list[str]:
    problems = []
    for level in LEVELS:
        text = " ".join(getattr(result, level).split())
        if not text:
            problems.append(f"Write the definition of {level}.")
        elif len(text.split()) > _MAX_WORDS or len(text) > _MAX_CHARACTERS:
            problems.append(f"The definition of {level} is too long: keep it to at most 60 words.")
    return problems


class LevelDefinitionService:
    def __init__(self, db: Database, ai: OpenAIService | None = None, usage: Usage | None = None) -> None:
        self.db = db
        self.ai = ai
        self.usage = usage or Usage()

    def _own(self) -> list[tuple[str, str, Any]]:
        return [("professor_id", "eq", self.db.professor_id)]

    async def _course(self, course_id: str) -> dict[str, Any]:
        course_id = parse_id(course_id, what="course")
        course = await self.db.select_one("courses", columns="id, code, name", filters=[*self._own(), ("id", "eq", course_id)])
        if course is None:
            raise NotFoundError("This course doesn't exist, or you don't have access to it.")
        return course

    async def _row(self, course_id: str) -> dict[str, Any] | None:
        return await self.db.select_one(
            "course_level_definitions", columns=COLUMNS, filters=[*self._own(), ("course_id", "eq", course_id)]
        )

    async def get(self, course_id: str) -> dict[str, Any] | None:
        """The course's definitions, or None when there are none yet."""
        course = await self._course(course_id)
        row = await self._row(course["id"])
        return serialize(row) if row else None

    async def for_course(self, course_id: str | None) -> LevelDefinitions | None:
        """The course's definitions for a prompt (None when there are none, or no course)."""
        return await course_definitions(self.db, course_id)

    async def _store(self, course_id: str, values: dict[str, Any]) -> dict[str, Any]:
        existing = await self._row(course_id)
        if existing:
            rows = await self.db.update(
                "course_level_definitions", values, filters=[*self._own(), ("id", "eq", existing["id"])], columns=COLUMNS
            )
        else:
            rows = await self.db.insert("course_level_definitions", {"course_id": course_id, **values}, columns=COLUMNS)
        return serialize(rows[0])

    async def save(self, course_id: str, definitions: LevelDefinitions) -> dict[str, Any]:
        """The professor's own words: from now on the definitions are theirs."""
        course = await self._course(course_id)
        values = {level: " ".join(getattr(definitions, level).split()) for level in LEVELS}
        empty = [level for level in LEVELS if not values[level]]
        if empty:
            raise InvalidInputError(f"Write what {' and '.join(empty)} mean before saving.")
        return await self._store(course["id"], {**values, "source": "professor"})

    async def draft(self, course_id: str) -> dict[str, Any]:
        """ProfPilot writes the definitions: from the professor's ratings in this course when there are some,
        else from its material. Saved at once (as ProfPilot's), for the professor to read and edit."""
        if self.ai is None:
            raise AppError("The AI service isn't available here.", code="not_configured")
        course = await self._course(course_id)
        framer = DataFramer()
        calibration = await RatedExamService(self.db).calibration_for_course(course["id"])
        title = " ".join(part for part in (course.get("code"), course.get("name")) if part) or "the course"
        if calibration is not None:
            written_from = "ratings"
            source = render_calibration(calibration, framer)
        else:
            written_from = "material"
            files = await self.db.select(
                "documents",
                columns="original_name, summary",
                filters=[
                    *self._own(),
                    ("course_id", "eq", course["id"]),
                    ("exam_project_id", "is", None),
                    ("category", "eq", "course_material"),
                    ("processing_status", "eq", "ready"),
                ],
                order=[("created_at", "asc")],
                limit=_MAX_FILES,
            )
            lines = []
            for row in files:
                summary = row.get("summary") or {}
                topics = ", ".join((summary.get("topics") or [])[:12])
                lines.append(
                    f"- {summary.get('title') or row['original_name']}: {summary.get('summary') or ''}"
                    + (f" Topics: {topics}." if topics else "")
                )
            source = "COURSE MATERIAL\n" + (
                framer.block("course_material", "the course's files", "\n".join(lines))
                if lines
                else "No course material is saved yet: write definitions that fit a university course of this name."
            )
        result = await self.ai.parse(
            purpose="define_levels",
            instructions=level_definition_instructions(framer, describe_scale()),
            input=f"Write what easy, medium and hard mean in the course {title}.\n\n{source}",
            schema=LevelDefinitions,
            effort="medium",
            verbosity="low",
            max_output_tokens=6_000,
            validate=_problems,
            usage=self.usage,
            model=settings.light_model,
        )
        values = {level: " ".join(getattr(result, level).split()) for level in LEVELS}
        return await self._store(course["id"], {**values, "source": "ai", "written_from": written_from})

    async def rerate(self, course_id: str) -> list[dict[str, Any]]:
        """Suggests levels again, by the definitions as they stand, for every previous exam of the course: only
        ProfPilot's own suggestions change (and unrated questions get one); the professor's ratings never do.
        Returns the course's exams."""
        if self.ai is None:
            raise AppError("The AI service isn't available here.", code="not_configured")
        course = await self._course(course_id)
        rated = RatedExamService(self.db, self.ai, self.usage)
        exams = await rated.list_for_course(course["id"])
        todo = [
            exam["id"]
            for exam in exams
            if exam["origin"] == "uploaded"
            and any(q["basis"] == "predicted" or q["difficulty"] is None for q in exam["questions"])
        ]
        # Each exam's new levels are saved as soon as they come: one that fails leaves the others done.
        await gather_limited(_EXAMS_AT_ONCE, [rated.suggest_levels(exam_id, redo=True) for exam_id in todo], finish_others=True)
        return await rated.list_for_course(course["id"])
