"""Checkpointed lecture pipeline. Each write is bound to the active job lease."""

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pydantic import Field

from app.core.config import settings
from app.core.errors import AppError, ConflictError, InvalidInputError, RateLimitedError
from app.db.supabase import Database
from app.powerpoint.ai import generate_image, plan_lecture, write_batch
from app.powerpoint.assets import BUCKET, asset_path, export_images, read_asset
from app.powerpoint.context import load_context
from app.powerpoint.imports import infer_style
from app.powerpoint.layouts import GenerationRequest, Outline, layout_slide
from app.powerpoint.quality import review_quality
from app.powerpoint.render import MIME
from app.powerpoint.schema import Slide, Source, Theme
from app.powerpoint.store import JOBS, dump, get_deck, get_preferences, get_row, owned, save_deck
from app.powerpoint.validation import inspect_deck

logger = logging.getLogger(__name__)
LEASE_AGE = timedelta(minutes=8)
ACTIVE = ("queued", "running", "awaiting_outline")


class JobRequest(GenerationRequest):
    asset_ids: list[UUID] = Field(default_factory=list, max_length=8)
    course_sources: list[UUID] = Field(default_factory=list, max_length=12)
    style_asset_id: UUID | None = None


def cache_key(presentation_id, revision) -> str:
    return f"exports/{presentation_id}/{revision}.pptx"


def public_job(job: dict) -> dict:
    result = {
        key: job.get(key)
        for key in (
            "id",
            "presentation_id",
            "status",
            "stage",
            "progress",
            "error",
            "warnings",
            "updated_at",
        )
    }
    if job["status"] == "awaiting_outline":
        result["outline"] = job["checkpoint"].get("outline")
    return result


class PresentationJobs:
    def __init__(self):
        self.tasks: dict[str, asyncio.Task] = {}
        self.slots = asyncio.Semaphore(settings.ppt_workers)

    async def start(self, db: Database, ai, presentation_id: UUID, request: JobRequest) -> dict:
        deck = await get_deck(db, presentation_id)
        if request.slide_count > settings.ppt_max_slides:
            raise InvalidInputError(f"This server supports up to {settings.ppt_max_slides} slides per presentation.")
        prior = await db.select(
            JOBS,
            filters=[*owned(db, presentation_id, key="presentation_id"), ("status", "in", ACTIVE)],
            limit=1,
        )
        if prior:
            self.kick(db, ai, prior[0])
            return prior[0]
        running = await db.select(
            JOBS,
            columns="id",
            filters=[("professor_id", "eq", db.professor_id), ("status", "in", ACTIVE)],
            limit=settings.max_running_jobs_per_professor,
        )
        if len(running) >= settings.max_running_jobs_per_professor:
            raise RateLimitedError("Finish or cancel one of your active presentation jobs first.")
        if len(self.tasks) >= settings.ppt_queue_size:
            raise RateLimitedError("The PowerPoint generation queue is full. Try again shortly.")
        # Resolve missing provider credentials before scheduling; validate model access on the first request.
        if not settings.is_openai_configured and getattr(ai, "_client", False) is None:
            raise AppError("PowerPoint AI needs an OpenAI API key on the server.", code="ai_not_configured")
        row = (
            await db.insert(
                JOBS,
                {
                    "professor_id": db.professor_id,
                    "presentation_id": str(deck.id),
                    "base_revision": deck.revision,
                    "status": "queued",
                    "request": dump(request),
                },
            )
        )[0]
        self.kick(db, ai, row)
        return row

    def kick(self, db, ai, row):
        if row["id"] in self.tasks or len(self.tasks) >= settings.ppt_queue_size:
            return
        if row["status"] == "running":
            updated = datetime.fromisoformat(row["updated_at"])
            if datetime.now(UTC) - updated < LEASE_AGE:
                return
        elif row["status"] != "queued":
            return
        task = asyncio.create_task(self._run(db, ai, row), name=f"presentation-{row['id']}")
        self.tasks[row["id"]] = task
        task.add_done_callback(lambda _: self.tasks.pop(row["id"], None))

    async def cancel(self, db, row):
        if row["status"] not in ACTIVE:
            return row
        changed = await db.update(
            JOBS,
            {"status": "cancelled", "stage": "Cancelled", "lease": None},
            filters=[*owned(db, row["id"]), ("status", "in", ACTIVE)],
        )
        if changed:
            task = self.tasks.get(row["id"])
            if task:
                task.cancel()
            return changed[0]
        return await get_row(db, JOBS, row["id"])

    async def continue_job(self, db, ai, row, outline: Outline | None = None):
        if row["status"] not in ("awaiting_outline", "failed"):
            raise ConflictError("This presentation job is already active or was completed.")
        checkpoint = row["checkpoint"]
        if row["status"] == "awaiting_outline":
            checkpoint["outline_approved"] = True
            if outline:
                checkpoint["outline"] = dump(outline)
        changed = await db.update(
            JOBS,
            {"status": "queued", "stage": "Queued", "lease": None, "error": None, "checkpoint": checkpoint},
            filters=[*owned(db, row["id"]), ("status", "eq", row["status"]), ("updated_at", "eq", row["updated_at"])],
        )
        if not changed:
            raise ConflictError("The presentation job changed. Refresh its status.")
        # A just-finished task can still be registered until its done callback runs.
        self.kick(db, ai, changed[0])
        return changed[0]

    async def shutdown(self):
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self, db: Database, ai, row: dict):
        row_id = row["id"]
        lease = str(uuid4())
        lease_filter = [*owned(db, row_id), ("status", "eq", "running"), ("lease", "eq", lease)]

        async def update(**values):
            changed = await db.update(JOBS, values, filters=lease_filter, columns="id")
            if not changed:
                raise asyncio.CancelledError

        async with self.slots:
            try:
                claimed = await db.update(
                    JOBS,
                    {"status": "running", "lease": lease, "stage": "Reading course materials"},
                    filters=[*owned(db, row_id), ("status", "eq", row["status"]), ("updated_at", "eq", row["updated_at"])],
                )
                if not claimed:
                    return
                deck = await get_deck(db, UUID(row["presentation_id"]))
                if deck.revision != row["base_revision"]:
                    raise ConflictError(
                        "The presentation was edited while generation was running. Start a new generation to replace it."
                    )
                request = JobRequest.model_validate(row["request"])
                checkpoint = row["checkpoint"]
                context = await load_context(db, request.asset_ids, request.course_sources, deck.course_id)
                deck.sources = context.sources
                profile = await get_preferences(db)
                if not request.personalize:
                    profile.enabled = False
                    if not request.style:
                        deck.theme = Theme()
                elif profile.enabled and not request.style:
                    deck.theme = profile.theme
                if request.style_asset_id:
                    asset, data = await read_asset(db, request.style_asset_id, "style")
                    inferred = await asyncio.to_thread(infer_style, data)
                    deck.theme = Theme.model_validate(inferred["theme"])
                    context.sources.append(Source(id=asset["id"], kind="style", title=asset["name"]))
                if not checkpoint.get("outline"):
                    await update(stage="Planning the lecture", progress=12)
                    outline = await plan_lecture(db, ai, deck, request, profile, context)
                    checkpoint["outline"] = dump(outline)
                    await update(checkpoint=checkpoint, progress=22)
                else:
                    outline = Outline.model_validate(checkpoint["outline"])
                if request.review_outline and not checkpoint.get("outline_approved"):
                    await update(status="awaiting_outline", stage="Ready for outline review", progress=22, lease=None)
                    return
                slides = [Slide.model_validate(spec) for spec in checkpoint.get("slides", [])]
                warnings = list(dict.fromkeys([*context.warnings, *checkpoint.get("warnings", [])]))
                generated_images = checkpoint.get("generated_images", 0)
                for offset in range(len(slides), len(outline.items), settings.ppt_batch_size):
                    group = outline.items[offset : offset + settings.ppt_batch_size]
                    await update(
                        stage=f"Writing slides {offset + 1}–{offset + len(group)}",
                        progress=22 + offset * 58 // len(outline.items),
                    )
                    batch = await write_batch(db, ai, deck, request, profile, context, outline, group, offset)
                    for draft in batch.slides:
                        image_id = draft.image_asset or None
                        if draft.image_prompt and not image_id and request.allow_images and generated_images < 2:
                            generated_images += 1
                            await update(stage=f"Creating an image for slide {len(slides) + 1}")
                            try:
                                image_id = (await generate_image(db, ai, draft.image_prompt))["id"]
                            except AppError as error:
                                warnings.append(f"Slide {len(slides) + 1} image: {error.message}")
                        slides.append(layout_slide(deck, draft, image_id=image_id))
                    checkpoint.update(
                        slides=[dump(slide) for slide in slides], warnings=warnings, generated_images=generated_images
                    )
                    await update(checkpoint=checkpoint, progress=22 + len(slides) * 58 // len(outline.items))
                deck.slides = slides
                deck = type(deck).model_validate(dump(deck))
                await update(stage="Rendering the PowerPoint", progress=85)
                images = await export_images(db, deck.images())
                if request.quality_check:
                    await update(stage="Checking slide quality", progress=90)
                deck, qa_warnings, actual = await review_quality(db, ai, deck, images, context, enabled=request.quality_check)
                warnings.extend(qa_warnings)
                warnings.extend(f"Slide {issue['slide']}: {issue['message']}" for issue in inspect_deck(deck))
                await update(stage="Saving the presentation", progress=98, warnings=list(dict.fromkeys(warnings))[:200])
                # A successful render is required before the deck is published. Cache the exact bytes on success.
                saved = await save_deck(db, deck, kind="generation", lease=(row_id, lease))
                if len(actual) <= 25 * 1024 * 1024:
                    with suppress(AppError):
                        await db.upload(BUCKET, asset_path(db, cache_key(saved.id, saved.revision)), actual, MIME)
            except asyncio.CancelledError:
                with suppress(AppError):
                    await db.update(
                        JOBS,
                        {"status": "queued", "stage": "Waiting to resume", "lease": None},
                        filters=lease_filter,
                        columns="id",
                    )
                raise
            except Exception as error:
                message = (
                    error.message
                    if isinstance(error, AppError)
                    else "Generation failed unexpectedly. Retry from the last saved batch."
                )
                if not isinstance(error, AppError):
                    logger.error("PowerPoint job %s failed: %s", row_id, type(error).__name__)
                with suppress(AppError, asyncio.CancelledError):
                    await update(status="failed", stage="Generation failed", error=message, lease=None)


presentation_jobs = PresentationJobs()
