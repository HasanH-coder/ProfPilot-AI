"""Authenticated PowerPoint routes. Assessment routes and data models are independent."""

import asyncio
import json
import logging
import re
from collections import Counter
from contextlib import suppress
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import Field, ValidationError

from app.ai.openai_service import OpenAIService
from app.api.deps import get_ai, get_db
from app.core.config import settings
from app.core.errors import AppError, ConflictError, InvalidInputError, NotFoundError
from app.db.supabase import Database
from app.powerpoint.ai import (
    EditRequest,
    ExpandedInstructions,
    InstructionBrief,
    apply_operations,
    check_outline,
    expand_instructions,
    generate_image,
    propose,
    targets,
)
from app.powerpoint.assets import BUCKET, MAX_UPLOAD, asset_path, create_asset, export_images, read_asset
from app.powerpoint.context import load_context
from app.powerpoint.imports import infer_style, reconstruct
from app.powerpoint.jobs import JOBS, JobRequest, PolishRequest, cache_key, illustration_plan, presentation_jobs, public_job
from app.powerpoint.layouts import Outline, blank_slide, default_theme
from app.powerpoint.legacy_export import render_legacy_export
from app.powerpoint.live import Progress
from app.powerpoint.online import import_online, lookup
from app.powerpoint.render import MIME, render_pdf, render_powerpoint
from app.powerpoint.schema import DeckSpec, Preferences, Short, Spec, Title
from app.powerpoint.store import (
    ASSETS,
    PRESENTATIONS,
    PROPOSALS,
    create_deck,
    dump,
    duplicate_deck,
    get_deck,
    get_preferences,
    get_row,
    owned,
    put_preferences,
    save_deck,
)
from app.powerpoint.validation import inspect_deck

router = APIRouter(prefix="/api/powerpoint", tags=["PowerPoint"])
logger = logging.getLogger(__name__)


class NewPresentation(Spec):
    title: Title
    course_id: UUID | None = None
    course: Short = ""
    mode: Literal["blank", "guided", "generate"] = "blank"
    template: Literal["academic", "seminar", "high-contrast", "profile"] = "academic"


class Rename(Spec):
    title: Title


class Restore(Spec):
    revision: int = Field(ge=0)


class ImageRequest(Spec):
    prompt: str = Field(min_length=1, max_length=3000)
    aspect: Literal["landscape", "portrait", "square"] = "landscape"


class FeedbackRequest(Spec):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=2000)


def professor_rows(db):
    return [("professor_id", "eq", db.professor_id)]


@router.get("/options")
async def options(db: Database = Depends(get_db)):
    courses = await db.select("courses", columns="id,code,name", filters=professor_rows(db), order=[("code", "asc")])
    return {
        "courses": courses,
        "max_slides": settings.ppt_max_slides,
        "image_search": settings.ppt_enable_online_image_search,
        "image_generation": settings.ppt_enable_image_generation,
        "visual_preview": bool(settings.ppt_soffice),
    }


@router.post("/instructions/expand")
async def expand_lecture_brief(
    body: InstructionBrief, db: Database = Depends(get_db), ai: OpenAIService = Depends(get_ai)
) -> ExpandedInstructions:
    return await expand_instructions(db, ai, body)


@router.get("/course-sources/{course_id}")
async def course_sources(course_id: UUID, db: Database = Depends(get_db)):
    return await db.select(
        "documents",
        columns="id,original_name",
        filters=[
            *professor_rows(db),
            ("course_id", "eq", str(course_id)),
            ("exam_project_id", "is", None),
            ("category", "eq", "course_material"),
            ("deletion_pending", "eq", False),
        ],
        order=[("original_name", "asc")],
        limit=200,
    )


@router.get("/presentations")
async def presentations(db: Database = Depends(get_db)):
    decks, jobs = await asyncio.gather(
        db.select(
            PRESENTATIONS,
            columns="id,title,course,revision,slide_count,updated_at",
            filters=professor_rows(db),
            order=[("updated_at", "desc")],
            limit=200,
        ),
        db.select(
            JOBS,
            columns="id,presentation_id,status,stage,progress,error,warnings,updated_at",
            filters=professor_rows(db),
            order=[("updated_at", "desc")],
            limit=300,
        ),
    )
    latest = {}
    for job in jobs:
        latest.setdefault(job["presentation_id"], job)
    return [{**deck, "job": latest.get(deck["id"])} for deck in decks]


@router.post("/presentations", status_code=201)
async def new_presentation(body: NewPresentation, db: Database = Depends(get_db)):
    profile = await get_preferences(db) if body.template == "profile" else None
    theme = profile.theme if profile and profile.enabled else default_theme(body.template)
    deck = DeckSpec(title=body.title, course=body.course, course_id=body.course_id, theme=theme)
    if body.mode != "generate":
        deck.slides.append(blank_slide(deck, deck.title))
    return await create_deck(db, deck)


@router.get("/presentations/{presentation_id}")
async def presentation(presentation_id: UUID, db: Database = Depends(get_db)):
    return await get_deck(db, presentation_id)


@router.get("/presentations/{presentation_id}/thumbnail")
async def thumbnail(presentation_id: UUID, db: Database = Depends(get_db)):
    deck = await get_deck(db, presentation_id)
    return deck.model_copy(update={"slides": deck.slides[:1]})


@router.put("/presentations/{presentation_id}")
async def edit_presentation(presentation_id: UUID, request: Request, db: Database = Depends(get_db)):
    content = await read_body(request, limit=8_000_000)
    try:
        body = DeckSpec.model_validate_json(content)
    except ValidationError as error:
        location = ".".join(map(str, error.errors()[0]["loc"]))
        raise InvalidInputError(f"The presentation contains invalid data{f' ({location})' if location else ''}.") from error
    if body.id != presentation_id:
        raise InvalidInputError("The presentation identifier cannot change.")
    existing = await get_deck(db, presentation_id)
    if len(body.slides) > max(settings.ppt_max_slides, len(existing.slides)):
        raise InvalidInputError("This presentation exceeds the configured slide limit.")
    saved = await save_deck(db, body)
    changes = manual_style_changes(existing, saved)
    if changes:
        await feedback(db, presentation_id, "manual", {"style_choices": changes})
    return saved


@router.patch("/presentations/{presentation_id}")
async def rename_presentation(presentation_id: UUID, body: Rename, db: Database = Depends(get_db)):
    deck = await get_deck(db, presentation_id)
    deck.title = body.title
    return await save_deck(db, deck)


@router.post("/presentations/{presentation_id}/duplicate", status_code=201)
async def duplicate(presentation_id: UUID, db: Database = Depends(get_db)):
    return await create_deck(db, duplicate_deck(await get_deck(db, presentation_id)))


@router.delete("/presentations/{presentation_id}", status_code=204)
async def delete(presentation_id: UUID, db: Database = Depends(get_db)):
    if not await db.delete(PRESENTATIONS, filters=owned(db, presentation_id)):
        raise NotFoundError()
    return Response(status_code=204)


@router.get("/presentations/{presentation_id}/revisions")
async def list_revisions(presentation_id: UUID, db: Database = Depends(get_db)):
    await get_row(db, PRESENTATIONS, presentation_id)
    return await db.select(
        "presentation_revisions",
        columns="revision,change_kind,created_at",
        filters=owned(db, presentation_id, key="presentation_id"),
        order=[("revision", "desc")],
        limit=75,
    )


@router.post("/presentations/{presentation_id}/revisions/{revision}/restore")
async def restore(presentation_id: UUID, revision: int, body: Restore, db: Database = Depends(get_db)):
    row = await db.select_one(
        "presentation_revisions",
        filters=[*owned(db, presentation_id, key="presentation_id"), ("revision", "eq", revision)],
    )
    if row is None:
        raise NotFoundError("That revision is no longer available.")
    deck = DeckSpec.model_validate(row["deck"])
    deck.revision = body.revision
    return await save_deck(db, deck, kind="restore")


@router.get("/presentations/{presentation_id}/validate")
async def validate(presentation_id: UUID, db: Database = Depends(get_db)):
    deck = await get_deck(db, presentation_id)
    await export_images(db, deck.images())
    return {"warnings": inspect_deck(deck)}


async def export_bytes(db, presentation_id):
    row = await get_row(db, PRESENTATIONS, presentation_id)
    deck = DeckSpec.model_validate(row["deck"])
    if row["change_kind"] == "generation":
        if content := await legacy_export_bytes(db, deck):
            return deck, content
        with suppress(NotFoundError):
            return deck, await db.download(BUCKET, asset_path(db, cache_key(deck.id, deck.revision)))
    return deck, await render_powerpoint(deck, await export_images(db, deck.images()))


async def legacy_export_bytes(db: Database, deck: DeckSpec) -> bytes | None:
    sources = [source.id for source in deck.sources if source.kind == "style"]
    if not sources:
        return None
    job = await db.select_one(
        JOBS,
        columns="request",
        filters=[
            *owned(db, deck.id, key="presentation_id"),
            ("base_revision", "eq", deck.revision - 1),
            ("status", "eq", "complete"),
        ],
    )
    if not job or job["request"].get("engine") != "gamma":
        return None
    cached = asset_path(db, f"exports/{deck.id}/gamma-v1-{deck.revision}.pptx")
    with suppress(NotFoundError):
        return await db.download(BUCKET, cached)
    assets = await db.select(
        ASSETS,
        columns="id,origin",
        filters=[("professor_id", "eq", db.professor_id), ("id", "in", list(map(str, sources)))],
    )
    for asset in assets:
        if (asset.get("origin") or {}).get("provider") != "gamma":
            continue
        try:
            _, original = await read_asset(db, asset["id"], "style")
        except NotFoundError:
            continue
        if revised := await render_legacy_export(deck, original, asset["id"]):
            if len(revised) <= MAX_UPLOAD:
                with suppress(AppError):
                    await db.upload(BUCKET, cached, revised, MIME)
            return revised
    return None


@router.get("/presentations/{presentation_id}/export")
async def export(presentation_id: UUID, db: Database = Depends(get_db)):
    deck, content = await export_bytes(db, presentation_id)
    filename = re.sub(r"[^\w -]", "", deck.title, flags=re.ASCII).strip()[:100] or "presentation"
    return Response(
        content,
        media_type=MIME,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}.pptx"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/presentations/{presentation_id}/preview")
async def preview(presentation_id: UUID, db: Database = Depends(get_db)):
    _, content = await export_bytes(db, presentation_id)
    return Response(await render_pdf(content), media_type="application/pdf", headers={"Cache-Control": "private, no-store"})


async def read_body(request: Request, limit: int = MAX_UPLOAD) -> bytes:
    size = request.headers.get("content-length")
    if size and (not size.isdecimal() or int(size) > limit):
        raise InvalidInputError("This upload exceeds the size limit.")
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > limit:
            raise InvalidInputError("This upload exceeds the size limit.")
        content.extend(chunk)
    return bytes(content)


@router.get("/assets")
async def assets(kind: Literal["image", "style", "material"] | None = None, db: Database = Depends(get_db)):
    filters = professor_rows(db)
    if kind:
        filters.append(("kind", "eq", kind))
    return await db.select(ASSETS, filters=filters, order=[("created_at", "desc")], limit=200)


@router.post("/assets", status_code=201)
async def upload_asset(
    request: Request,
    name: str = Query(min_length=1, max_length=255),
    kind: Literal["image", "style", "material"] = "image",
    db: Database = Depends(get_db),
):
    return await create_asset(db, name, kind, await read_body(request))


@router.get("/assets/{asset_id}/content")
async def asset_content(asset_id: UUID, db: Database = Depends(get_db)):
    asset, data = await read_asset(db, asset_id)
    return Response(
        data,
        media_type=asset["mime"],
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            **({"Content-Disposition": "attachment"} if asset["kind"] != "image" else {}),
        },
    )


@router.post("/assets/generate-image", status_code=201)
async def ai_image(body: ImageRequest, db: Database = Depends(get_db), ai: OpenAIService = Depends(get_ai)):
    return await generate_image(db, ai, body.prompt, body.aspect)


@router.get("/image-search")
async def image_search(q: str = Query(min_length=3, max_length=200), _db: Database = Depends(get_db)):
    return await lookup(text=q)


@router.post("/image-search/{page_id}", status_code=201)
async def save_online_image(page_id: int, db: Database = Depends(get_db)):
    if page_id <= 0:
        raise InvalidInputError()
    return await import_online(db, page_id)


@router.get("/assets/{asset_id}/style")
async def style(asset_id: UUID, db: Database = Depends(get_db)):
    asset, data = await read_asset(db, asset_id)
    if not asset["name"].lower().endswith(".pptx"):
        raise InvalidInputError("Style analysis requires a PowerPoint file.")
    return await asyncio.to_thread(infer_style, data)


@router.post("/assets/{asset_id}/import", status_code=201)
async def import_presentation(asset_id: UUID, db: Database = Depends(get_db)):
    asset, data = await read_asset(db, asset_id, "style")
    deck, warnings = await reconstruct(db, data, asset)
    return {"deck": await create_deck(db, deck, kind="import"), "warnings": warnings}


@router.get("/profile")
async def profile(db: Database = Depends(get_db)):
    return await get_preferences(db)


@router.put("/profile")
async def save_profile(body: Preferences, db: Database = Depends(get_db)):
    return await put_preferences(db, body)


@router.delete("/profile", status_code=204)
async def reset_profile(db: Database = Depends(get_db)):
    await db.delete("presentation_profiles", filters=[("id", "eq", db.professor_id)])
    await db.delete("presentation_feedback", filters=professor_rows(db))
    return Response(status_code=204)


def manual_style_changes(prior, current) -> list:
    old = {item.id: item for slide in prior.slides for item in slide.elements}
    choices = []
    for slide in current.slides:
        for item in slide.elements:
            before = old.get(item.id)
            if before and before.type == "text" and before.style != item.style:
                if before.style.size != item.style.size:
                    choices.append(("text_size", item.style.size))
                if before.style.font != item.style.font:
                    choices.append(("font", item.style.font))
    return choices[:60]


async def feedback(db, presentation_id, event, details):
    try:
        await db.insert(
            "presentation_feedback",
            {
                "professor_id": db.professor_id,
                "presentation_id": str(presentation_id),
                "event": event,
                "details": details,
            },
            columns="id",
        )
    except AppError:
        logger.warning("Could not store PowerPoint feedback event %s", event)


@router.get("/profile/suggestions")
async def suggested_profile(db: Database = Depends(get_db)):
    rows = await db.select(
        "presentation_feedback",
        columns="presentation_id,details",
        filters=[*professor_rows(db), ("event", "eq", "manual")],
        order=[("created_at", "desc")],
        limit=200,
    )
    counts = Counter()
    observed_decks = set()
    for row in rows:
        for key, value in row.get("details", {}).get("style_choices", []):
            if key not in ("text_size", "font") or not isinstance(value, (str, int, float)):
                continue
            marker = (row["presentation_id"], key, value)
            if marker not in observed_decks:
                observed_decks.add(marker)
                counts[key, value] += 1
    return [{"field": key, "value": value, "presentations": count} for (key, value), count in counts.most_common(6) if count >= 3]


@router.post("/presentations/{presentation_id}/feedback", status_code=204)
async def rate_presentation(presentation_id: UUID, body: FeedbackRequest, db: Database = Depends(get_db)):
    await get_row(db, PRESENTATIONS, presentation_id)
    await feedback(db, presentation_id, "rating", dump(body))
    return Response(status_code=204)


@router.get("/usage")
async def usage(db: Database = Depends(get_db)):
    return await db.select("presentation_usage", filters=professor_rows(db), order=[("created_at", "desc")], limit=150)


@router.get("/presentations/{presentation_id}/illustration-plan")
async def plan_illustrations(presentation_id: UUID, db: Database = Depends(get_db)):
    return illustration_plan(await get_deck(db, presentation_id))


@router.post("/presentations/{presentation_id}/jobs", status_code=202)
async def start_job(
    presentation_id: UUID,
    body: JobRequest | PolishRequest,
    db: Database = Depends(get_db),
    ai: OpenAIService = Depends(get_ai),
):
    return public_job(await presentation_jobs.start(db, ai, presentation_id, body))


@router.get("/presentations/{presentation_id}/jobs/latest")
async def latest_job(presentation_id: UUID, db: Database = Depends(get_db), ai: OpenAIService = Depends(get_ai)):
    await get_row(db, PRESENTATIONS, presentation_id)
    rows = await db.select(
        JOBS,
        filters=owned(db, presentation_id, key="presentation_id"),
        order=[("updated_at", "desc")],
        limit=1,
    )
    if not rows:
        return None
    presentation_jobs.kick(db, ai, rows[0])
    return public_job(rows[0])


@router.get("/jobs/{job_id}")
async def job(job_id: UUID, db: Database = Depends(get_db), ai: OpenAIService = Depends(get_ai)):
    row = await get_row(db, JOBS, job_id)
    presentation_jobs.kick(db, ai, row)
    return public_job(row)


@router.post("/jobs/{job_id}/continue")
async def continue_job(
    job_id: UUID,
    body: Outline | None = None,
    db: Database = Depends(get_db),
    ai: OpenAIService = Depends(get_ai),
):
    row = await get_row(db, JOBS, job_id)
    if body:
        if row["status"] != "awaiting_outline":
            raise ConflictError("This job is not awaiting an outline.")
        request = JobRequest.from_saved(row["request"])
        # The professor's own edits are checked only for what generation needs, not for the planner's style rules:
        # a professor may well title a slide "Silhouette score".
        problems = check_outline(body, request.slide_count, paired=request.paired_visuals, strict=False)
        if problems:
            raise InvalidInputError(problems[0])
    return public_job(await presentation_jobs.continue_job(db, ai, row, body))


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: UUID, db: Database = Depends(get_db)):
    row = await get_row(db, JOBS, job_id)
    return public_job(await presentation_jobs.cancel(db, row))


@router.post("/presentations/{presentation_id}/proposals", status_code=201)
async def create_proposal(
    presentation_id: UUID,
    body: EditRequest,
    request: Request,
    db: Database = Depends(get_db),
    ai: OpenAIService = Depends(get_ai),
):
    deck = await get_deck(db, presentation_id)
    if deck.revision != body.revision:
        raise ConflictError("Save or reload the latest revision before requesting an AI edit.")
    targets(deck, body)
    if "application/x-ndjson" in request.headers.get("accept", ""):
        return StreamingResponse(
            proposal_events(db, ai, deck, body),
            status_code=201,
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )
    return await prepare_proposal(db, ai, deck, body)


async def proposal_events(db, ai, deck: DeckSpec, body: EditRequest):
    events: asyncio.Queue[dict] = asyncio.Queue(maxsize=8)

    async def work() -> None:
        try:
            await events.put({"event": "stage", "message": "Reading the slide and its sources"})
            result = await prepare_proposal(db, ai, deck, body, progress=events.put)
            await events.put({"event": "done", **result})
        except AppError as error:
            await events.put({"event": "error", "code": error.code, "message": error.message})
        except Exception as error:
            logger.error("PowerPoint proposal stream failed: %s", type(error).__name__)
            await events.put(
                {"event": "error", "code": "internal_error", "message": "The slide could not be generated. Try again."}
            )

    worker = asyncio.create_task(work())
    try:
        while True:
            try:
                event = await asyncio.wait_for(events.get(), timeout=12)
            except TimeoutError:
                event = {"event": "heartbeat"}
            yield json.dumps(event, ensure_ascii=True) + "\n"
            if event["event"] in ("done", "error"):
                break
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


async def prepare_proposal(db, ai, deck: DeckSpec, body: EditRequest, *, progress: Progress | None = None) -> dict:
    context = await load_context(db, body.asset_ids, [], deck.course_id)
    known_sources = [source for source in deck.sources if source.kind == "material"]
    for source in known_sources[:12]:
        if any(row.id == source.id for row in context.sources):
            continue
        try:
            recovered = await load_context(
                db,
                [source.id] if source.origin == "asset" else [],
                [source.id] if source.origin == "course" else [],
                deck.course_id,
            )
        except NotFoundError:
            context.warnings.append(f"A previously cited source is unavailable: {source.title}")
            continue
        context.sources.extend(recovered.sources)
        context.excerpts.extend(recovered.excerpts)
        context.warnings.extend(recovered.warnings)
    profile = await get_preferences(db)
    summary, operations = await propose(db, ai, deck, body, profile, context, progress=progress)
    return await save_proposal(db, deck, body, summary, operations, context.warnings)


async def save_proposal(db, deck, body, summary, operations, warnings):
    candidate = apply_operations(deck, operations, body)
    row = (
        await db.insert(
            PROPOSALS,
            {
                "professor_id": db.professor_id,
                "presentation_id": str(deck.id),
                "base_revision": deck.revision,
                "scope": dump(body),
                "operations": operations,
                "summary": summary,
            },
        )
    )[0]
    return {
        "id": row["id"],
        "summary": summary,
        "operations": operations,
        "candidate": dump(candidate),
        "warnings": warnings,
    }


@router.post("/proposals/{proposal_id}/{decision}")
async def resolve_proposal(
    proposal_id: UUID,
    decision: Literal["accept", "reject"],
    db: Database = Depends(get_db),
):
    proposal = await get_row(db, PROPOSALS, proposal_id)
    presentation_id = UUID(proposal["presentation_id"])
    if decision == "reject":
        if not await db.delete(PROPOSALS, filters=owned(db, proposal_id)):
            raise NotFoundError()
        await feedback(db, presentation_id, "rejected", {"scope": proposal["scope"]["scope"]})
        return {"accepted": False}
    deck = await get_deck(db, presentation_id)
    if deck.revision != proposal["base_revision"]:
        raise ConflictError("The presentation has changed since this proposal. Request a new edit.")
    result = apply_operations(
        deck,
        proposal["operations"],
        EditRequest.model_validate({key: value for key, value in proposal["scope"].items() if key != "provider"}),
    )
    saved = await save_deck(db, result, kind="ai")
    with suppress(AppError):
        await db.delete(PROPOSALS, filters=owned(db, proposal_id))
    await feedback(db, presentation_id, "accepted", {"scope": proposal["scope"]["scope"]})
    return {"accepted": True, "deck": saved}
