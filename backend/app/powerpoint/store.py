"""Persistence through the existing professor-scoped Supabase data client."""

from uuid import UUID, uuid4

from app.core.errors import ConflictError, InvalidInputError, NotFoundError
from app.db.supabase import Database
from app.powerpoint.schema import DeckSpec, Preferences, Spec

PRESENTATIONS = "presentations"
JOBS = "presentation_jobs"
ASSETS = "presentation_assets"
PROPOSALS = "presentation_proposals"


def dump(model: Spec) -> dict:
    return model.model_dump(mode="json")


def owned(db: Database, item: UUID | str, *, key: str = "id") -> list:
    return [(key, "eq", str(item)), ("professor_id", "eq", db.professor_id)]


async def get_row(db: Database, table: str, item: UUID | str) -> dict:
    row = await db.select_one(table, filters=owned(db, item))
    if not row:
        raise NotFoundError()
    return row


async def get_deck(db: Database, item: UUID) -> DeckSpec:
    return DeckSpec.model_validate((await get_row(db, PRESENTATIONS, item))["deck"])


async def check_course(db: Database, course_id: UUID | None) -> None:
    if course_id and not await db.select_one("courses", columns="id", filters=owned(db, course_id)):
        raise NotFoundError("This course couldn't be found.")


async def check_references(db: Database, deck: DeckSpec) -> None:
    ids = deck.images()
    if ids:
        found = await db.select(
            ASSETS,
            columns="id",
            filters=[("professor_id", "eq", db.professor_id), ("kind", "eq", "image"), ("id", "in", sorted(map(str, ids)))],
        )
        if {row["id"] for row in found} != set(map(str, ids)):
            raise InvalidInputError("The presentation refers to an image you cannot access.")


async def create_deck(db: Database, deck: DeckSpec, *, kind: str = "manual") -> DeckSpec:
    await check_course(db, deck.course_id)
    await check_references(db, deck)
    await db.insert(
        PRESENTATIONS,
        {
            "id": str(deck.id),
            "professor_id": db.professor_id,
            "deck": dump(deck),
            "change_kind": kind,
        },
    )
    return deck


async def save_deck(db: Database, deck: DeckSpec, *, kind: str = "manual", lease: tuple[str, str] | None = None) -> DeckSpec:
    await check_course(db, deck.course_id)
    await check_references(db, deck)
    previous = deck.revision
    saved = deck.model_copy(update={"revision": previous + 1})
    if lease:
        job_id, lease_id = lease
        # Commit the finished deck and job state in one transaction so cancellation/retries cannot publish twice.
        result = await db.rpc(
            "finish_presentation_job",
            {
                "job_id": job_id,
                "worker_lease": lease_id,
                "finished_deck": dump(saved),
            },
        )
    else:
        result = await db.update(
            PRESENTATIONS,
            {"deck": dump(saved), "change_kind": kind},
            filters=[*owned(db, deck.id), ("revision", "eq", previous)],
            columns="id",
        )
    if not result:
        await get_row(db, PRESENTATIONS, deck.id)
        raise ConflictError("A newer revision exists or the generation was cancelled. Reload to see the saved version.")
    return saved


def duplicate_deck(deck: DeckSpec, title: str | None = None) -> DeckSpec:
    slides = [
        slide.model_copy(
            update={
                "id": uuid4(),
                "elements": [element.model_copy(update={"id": uuid4()}) for element in slide.elements],
            }
        )
        for slide in deck.slides
    ]
    return deck.model_copy(
        update={
            "id": uuid4(),
            "revision": 0,
            "title": title or (deck.title[:193] + " (copy)"),
            "slides": slides,
        }
    )


async def get_preferences(db: Database) -> Preferences:
    row = await db.select_one("presentation_profiles", filters=[("id", "eq", db.professor_id)])
    return Preferences.model_validate(row["preferences"]) if row else Preferences()


async def put_preferences(db: Database, preferences: Preferences) -> Preferences:
    return Preferences.model_validate(await db.rpc("save_presentation_profile", {"profile": dump(preferences)}))
