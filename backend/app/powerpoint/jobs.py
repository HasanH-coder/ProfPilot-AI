"""Checkpointed lecture pipeline. Each write is bound to the active job lease."""

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field

from app.core.config import settings
from app.core.errors import AIServiceError, AppError, ConflictError, InvalidInputError, RateLimitedError
from app.db.supabase import Database
from app.powerpoint.ai import ask, current_job, generate_image, lecture_brief, plan_lecture, write_batch
from app.powerpoint.assets import BUCKET, asset_path, create_asset, export_images, read_asset
from app.powerpoint.context import Context, load_context
from app.powerpoint.gamma import GammaClient, gamma_enabled, gamma_prompt
from app.powerpoint.illustrated import MAX_ILLUSTRATIONS, has_image, image_prompt, paired_title, pairs, polish_slide
from app.powerpoint.imports import infer_style, reconstruct
from app.powerpoint.layouts import OPTION, GenerationRequest, Outline, layout_slide, point_lines, quiz_parts
from app.powerpoint.quality import review_quality
from app.powerpoint.render import MIME
from app.powerpoint.schema import DeckSpec, Slide, Source, Spec, Theme
from app.powerpoint.scope import restrict_pages, select_evidence, used_locations
from app.powerpoint.store import JOBS, dump, get_deck, get_preferences, get_row, owned, save_deck
from app.powerpoint.validation import inspect_deck

logger = logging.getLogger(__name__)
LEASE_AGE = timedelta(minutes=8)
BATCH_WAVE = 3  # Slide batches written at once; each still passes the shared OpenAI call limit.
ACTIVE = ("queued", "running", "awaiting_outline")


class JobRequest(GenerationRequest):
    asset_ids: list[UUID] = Field(default_factory=list, max_length=8)
    course_sources: list[UUID] = Field(default_factory=list, max_length=12)
    style_asset_id: UUID | None = None


class PolishRequest(Spec):
    kind: Literal["polish"]
    revision: int = Field(ge=0)
    image_instructions: str = Field(default="", max_length=1000)


def illustration_plan(deck: DeckSpec) -> dict:
    eligible = pairs(deck.slides)[:MAX_ILLUSTRATIONS]
    return {
        "revision": deck.revision,
        "pairs": len(eligible),
        "images": sum(not has_image(deck.slides[first]) for first, _ in eligible),
    }


def cache_key(presentation_id, revision) -> str:
    return f"exports/{presentation_id}/v2-{revision}.pptx"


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
    def __init__(self, gamma_client: GammaClient | None = None):
        self.tasks: dict[str, asyncio.Task] = {}
        self.slots = asyncio.Semaphore(settings.ppt_workers)
        self.gamma_client = gamma_client

    async def start(self, db: Database, ai, presentation_id: UUID, request: JobRequest | PolishRequest) -> dict:
        deck = await get_deck(db, presentation_id)
        if isinstance(request, PolishRequest):
            if request.revision != deck.revision:
                raise ConflictError("The presentation changed. Review the illustration plan again.")
            plan = illustration_plan(deck)
            if not plan["pairs"]:
                raise InvalidInputError("This presentation has no definition and diagram slide pairs to illustrate.")
            needs_ai = needs_images = plan["images"] > 0
        else:
            if request.slide_count > settings.ppt_max_slides:
                raise InvalidInputError(f"This server supports up to {settings.ppt_max_slides} slides per presentation.")
            if request.paired_visuals and (request.slide_count % 2 or request.slide_count > MAX_ILLUSTRATIONS * 2):
                raise InvalidInputError(f"An illustrated lecture needs an even slide count from 2 to {MAX_ILLUSTRATIONS * 2}.")
            needs_ai = request.engine != "gamma"
            needs_images = request.paired_visuals
            if request.engine == "gamma":
                if not gamma_enabled():
                    raise InvalidInputError("Gamma generation is not configured on this server.")
                if request.paired_visuals or request.review_outline:
                    raise InvalidInputError(
                        "Gamma generates the whole deck at once. Turn off the illustrated lecture and outline review."
                    )
        if needs_images and not settings.ppt_enable_image_generation:
            raise InvalidInputError("AI image generation is disabled on this server.")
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
        if needs_ai and not settings.is_openai_configured and getattr(ai, "_client", False) is None:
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
        token = current_job.set(str(row["id"]))
        try:
            await self._run_job(db, ai, row)
        finally:
            current_job.reset(token)

    async def _run_job(self, db: Database, ai, row: dict):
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
                checkpoint = row["checkpoint"]
                if row["request"].get("kind") == "polish":
                    request = PolishRequest.model_validate(row["request"])
                    context = Context()
                    warnings = []
                    quality_check = False
                else:
                    request = JobRequest.model_validate(row["request"])
                    result = await self._draft(db, ai, deck, request, checkpoint, update)
                    if result is None:
                        return
                    context, warnings = result
                    # Gamma decks keep their own review: the course excerpts go only to the chosen provider.
                    quality_check = request.quality_check and request.engine != "gamma"
                if isinstance(request, PolishRequest) or request.paired_visuals:
                    warnings.extend(await self._illustrate(db, ai, deck, request.image_instructions, checkpoint, update))
                deck = DeckSpec.model_validate(dump(deck))
                await update(stage="Rendering the PowerPoint", progress=85)
                images = await export_images(db, deck.images())
                if quality_check:
                    await update(stage="Checking slide quality", progress=90)
                deck, qa_warnings, actual = await review_quality(db, ai, deck, images, context, enabled=quality_check)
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

    async def _draft(self, db, ai, deck, request, checkpoint, update):
        context = await load_context(
            db,
            request.asset_ids,
            request.course_sources,
            deck.course_id,
            figures=request.engine != "gamma" and not request.paired_visuals,
        )
        if context.warnings and not context.excerpts and not context.images:
            raise InvalidInputError(context.warnings[0])
        restrict_pages(context, lecture_brief(request))
        if context.excerpts and request.engine != "gamma":
            await update(stage="Selecting lecture sources", progress=8)
        await select_evidence(db, ai, request, context, checkpoint, ask)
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
        if request.engine == "gamma":
            return context, await self._gamma(db, deck, request, context, checkpoint, update)
        if not checkpoint.get("outline"):
            await update(stage="Planning the lecture", progress=12)
            outline = await plan_lecture(db, ai, deck, request, profile, context)
            checkpoint["outline"] = dump(outline)
            await update(checkpoint=checkpoint, progress=22, warnings=context.warnings)
        else:
            outline = Outline.model_validate(checkpoint["outline"])
        if request.review_outline and not checkpoint.get("outline_approved"):
            await update(status="awaiting_outline", stage="Ready for outline review", progress=22, lease=None)
            return
        slides = [Slide.model_validate(spec) for spec in checkpoint.get("slides", [])]
        # Planned slides written so far. A quick check adds its answer slide, so this can trail len(slides).
        written = checkpoint.get("written", len(slides))
        warnings = list(dict.fromkeys([*context.warnings, *checkpoint.get("warnings", [])]))
        generated_images = checkpoint.get("generated_images", 0)
        figures = {figure["id"]: figure for figure in context.figures}
        draft_progress = 34 if request.paired_visuals else 58
        size = settings.ppt_batch_size
        # The outline fixes every batch's assignment, so batches are written in parallel waves and saved in order.
        wave = size * BATCH_WAVE
        for start in range(written, len(outline.items), wave):
            offsets = range(start, min(start + wave, len(outline.items)), size)
            last = min(start + wave, len(outline.items))
            await update(
                stage=f"Writing slides {start + 1}–{last}",
                progress=22 + start * draft_progress // len(outline.items),
            )
            batches = await asyncio.gather(
                *(
                    write_batch(db, ai, deck, request, profile, context, outline, outline.items[offset : offset + size], offset)
                    for offset in offsets
                )
            )
            for draft in (draft for batch in batches for draft in batch.slides):
                # One unclear quick check is not worth losing the lecture: keep the slide without a reveal and say so.
                quiz = None if request.paired_visuals else quiz_parts(draft)
                lettered = sum(bool(OPTION.match(line)) for line in point_lines(draft))
                if not request.paired_visuals and not quiz and draft.layout == "exercise" and lettered >= 2:
                    warnings.append(
                        f"Slide {len(slides) + 1}: the options have no clear answer, so no answer slide follows. "
                        "Mark the right option by hand."
                    )
                if quiz and len(slides) + len(outline.items) - written >= settings.ppt_max_slides:
                    quiz = None
                    warnings.append(f"Slide {len(slides) + 1}: no answer slide, to stay within {settings.ppt_max_slides} slides.")
                image_id = draft.image_asset or None
                if image_id in figures:
                    image_id = await self._figure_asset(db, context, figures[image_id], checkpoint, warnings, len(slides) + 1)
                if draft.image_prompt and not image_id and request.allow_images and generated_images < 2:
                    generated_images += 1
                    await update(stage=f"Creating an image for slide {len(slides) + 1}")
                    try:
                        image_id = (await generate_image(db, ai, draft.image_prompt))["id"]
                    except AppError as error:
                        warnings.append(f"Slide {len(slides) + 1} image: {error.message}")
                if request.paired_visuals:
                    index = len(slides)
                    title = paired_title(outline.items[index - index % 2].title, diagram=bool(index % 2))
                    draft = draft.model_copy(update={"title": title, "layout": "content"})
                elif not outline.lecture and draft.layout == "example":
                    draft = draft.model_copy(update={"layout": "content"})  # No "WORKED EXAMPLE" label in a talk.
                slides.append(layout_slide(deck, draft, image_id=image_id, cards=not request.paired_visuals))
                if quiz and not request.paired_visuals:
                    slides.append(layout_slide(deck, draft, image_id=image_id, reveal=True))
                written += 1
            checkpoint.update(
                slides=[dump(slide) for slide in slides],
                written=written,
                warnings=warnings,
                generated_images=generated_images,
            )
            await update(checkpoint=checkpoint, progress=22 + written * draft_progress // len(outline.items))
        deck.slides = slides
        warnings.extend(used_locations(deck))
        return context, warnings

    async def _figure_asset(self, db, context, figure, checkpoint, warnings, number) -> str | None:
        """Store a lecture figure as an image the first time a slide uses it; later slides and resumes reuse it."""
        stored = checkpoint.setdefault("figure_assets", {})
        if figure["id"] in stored:
            return stored[figure["id"]]
        title = next((source.title for source in context.sources if str(source.id) == figure["source_id"]), "Lecture")
        name = f"{Path(title).stem[:120]} - {figure['location']} figure.png"
        try:
            asset = await create_asset(
                db,
                name,
                "image",
                figure["png"],
                {"extracted": True, "source_id": figure["source_id"], "location": figure["location"]},
            )
        except AppError as error:
            warnings.append(f"Slide {number}: the figure from {figure['location']} could not be added. {error.message}")
            return None
        stored[figure["id"]] = str(asset["id"])
        return stored[figure["id"]]

    async def _gamma(self, db, deck, request, context, checkpoint, update, client=None):
        """Generate with Gamma, then import its PPTX so the professor edits it in the studio like any deck."""
        client = client or self.gamma_client or GammaClient()
        generation = checkpoint.get("gamma_generation")
        if not generation:
            await update(stage="Sending the lecture brief to Gamma", progress=10)
            generation = await client.start(request, deck.title, gamma_prompt(request, deck.course, context))
            checkpoint["gamma_generation"] = generation  # A resumed job polls the same generation and spends no credits.
            await update(checkpoint=checkpoint, progress=14)

        async def progress(percent):
            await update(stage=f"Gamma is designing the slides · {percent}%", progress=14 + percent * 60 // 100)

        status = await client.wait(generation, progress)
        if not status.get("exportUrl"):
            raise AIServiceError("Gamma finished without a PowerPoint export. Open the deck in Gamma to export it.")
        await update(stage="Importing the Gamma PowerPoint", progress=76)
        data = await client.download(status["exportUrl"])
        original = await create_asset(
            db,
            (deck.title[:150] or "Gamma lecture") + " (Gamma).pptx",
            "style",
            data,
            {"generated": True, "provider": "gamma", "gamma_url": (status.get("gamma") or {}).get("gammaUrl", "")[:500]},
        )
        imported, notes = await reconstruct(db, data, original)
        deck.slides = imported.slides
        deck.theme = imported.theme
        deck.width, deck.height = imported.width, imported.height
        deck.sources = [*context.sources, *imported.sources]
        warnings = list(dict.fromkeys([*context.warnings, *notes]))
        url = (status.get("gamma") or {}).get("gammaUrl")
        if url:
            warnings.append(f"Designed with Gamma. The original is in your asset library and at {url[:300]}")
        return warnings

    async def _illustrate(self, db, ai, deck, direction, checkpoint, update):
        eligible = pairs(deck.slides)[:MAX_ILLUSTRATIONS]
        if not eligible:
            raise InvalidInputError("No complete definition and diagram pairs were available to illustrate.")

        artwork = checkpoint.setdefault("artwork", {})
        pending = [first for first, _ in eligible if not has_image(deck.slides[first]) and str(first) not in artwork]
        warnings = list(checkpoint.get("art_warnings", []))
        total = len(pending) + len(artwork)
        progress_start = 56 if checkpoint.get("outline") else 12

        async def generate(index):
            try:
                asset = await generate_image(db, ai, image_prompt(deck.slides[index], direction), "square", quality="high")
                return asset["id"], None
            except AppError as error:
                return None, f"Slide {index + 1} illustration: {error.message}"

        for offset in range(0, len(pending), 2):
            batch = pending[offset : offset + 2]
            await update(
                stage=f"Creating illustrations · {len(artwork)} of {total} finished",
                progress=progress_start + (82 - progress_start) * len(artwork) // total,
            )
            results = await asyncio.gather(*(generate(index) for index in batch))
            for index, (asset_id, warning) in zip(batch, results, strict=True):
                artwork[str(index)] = asset_id
                if warning:
                    warnings.append(warning)
            checkpoint["art_warnings"] = warnings
            await update(checkpoint=checkpoint)

        for first, second in eligible:
            asset = artwork.get(str(first))
            deck.slides[first] = polish_slide(deck, deck.slides[first], diagram=False, asset_id=UUID(asset) if asset else None)
            deck.slides[second] = polish_slide(deck, deck.slides[second], diagram=True)
        return warnings


presentation_jobs = PresentationJobs()
