"""Read only explicitly selected sources and preserve the locations supplied by parsers."""

import asyncio
import io
import json
import re
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from pypdf import PdfReader

from app.core.errors import InvalidInputError, NotFoundError
from app.db.supabase import Database
from app.powerpoint.assets import MAX_UPLOAD, read_asset, verify_office
from app.powerpoint.schema import Source
from app.powerpoint.store import ASSETS, get_row, owned
from app.services.document_parsers import DOCX, PDF, PPTX, TXT, DocumentParseError, location_label, parse_document

MAX_CONTEXT = 46_000


@dataclass
class Context:
    sources: list[Source] = field(default_factory=list)
    excerpts: list[dict] = field(default_factory=list)
    images: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def prompt(self, topic: str = "") -> str:
        # Select related pages across documents instead of truncating the first source.
        terms = set(re.findall(r"\w{4,}", topic.casefold()))
        ranked = sorted(
            enumerate(self.excerpts),
            key=lambda match: (-len(terms.intersection(re.findall(r"\w{4,}", match[1]["text"].casefold()))), match[0]),
        )
        chosen, remaining = [], MAX_CONTEXT
        for _, excerpt in ranked:
            cost = len(excerpt["text"]) + 140
            if cost > remaining:
                continue
            chosen.append(excerpt)
            remaining -= cost
        return json.dumps({"selected_source_excerpts": chosen, "available_images": self.images}, ensure_ascii=False)


def extract(data: bytes, mime: str) -> list[tuple[str, str]]:
    if len(data) > MAX_UPLOAD or mime not in (PPTX, DOCX, PDF, TXT):
        raise InvalidInputError("This course source is too large or uses an unsupported format.")
    if mime in (PPTX, DOCX):
        verify_office(data, mime)
    try:
        if mime == PDF:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted or len(reader.pages) > 300:
                raise InvalidInputError("Use an unencrypted PDF with at most 300 pages.")
        parsed = parse_document(data, mime)
    except InvalidInputError:
        raise
    except (DocumentParseError, ValueError, OSError, RuntimeError) as error:
        raise InvalidInputError("A selected course source could not be read.") from error
    portions: dict[str, str] = {}
    for unit in parsed.units[:300]:
        location = location_label(unit.kind, unit.page_start, unit.page_end, unit.heading) or "Document"
        location = location[:240]
        existing = portions.get(location, "")
        portions[location] = (existing + "\n" + unit.text).strip()[:6500]
    return [(location, text) for location, text in portions.items() if text]


async def load_context(
    db: Database,
    asset_ids: list[UUID],
    course_sources: list[UUID],
    course_id: UUID | None,
) -> Context:
    context = Context()

    def append(source_id, name, sections, origin: Literal["asset", "course"]):
        if not sections:
            context.warnings.append(f"No text was extracted from {name}. A scanned document may need OCR.")
            return
        context.sources.append(
            Source(
                id=source_id,
                title=name[:200],
                origin=origin,
                kind="material",
                locations=[loc for loc, _ in sections],
            )
        )
        context.excerpts.extend({"source_id": str(source_id), "location": loc, "text": text} for loc, text in sections)

    for asset_id in dict.fromkeys(asset_ids):
        asset = await get_row(db, ASSETS, asset_id)
        if asset["kind"] == "image":
            context.images.append({"id": str(asset_id), "title": asset["name"]})
        elif asset["kind"] == "material":
            _, data = await read_asset(db, asset_id, "material")
            append(asset_id, asset["name"], await asyncio.to_thread(extract, data, asset["mime"]), "asset")
    for document_id in dict.fromkeys(course_sources):
        filters = [
            *owned(db, document_id),
            ("course_id", "eq", str(course_id)),
            ("exam_project_id", "is", None),
            ("category", "eq", "course_material"),
            ("deletion_pending", "eq", False),
        ]
        document = await db.select_one("documents", filters=filters) if course_id else None
        if not document:
            raise NotFoundError("A selected course source could not be found.")
        mime = document["mime_type"]
        if (document.get("size_bytes") or 0) > MAX_UPLOAD:
            raise InvalidInputError("A selected course source exceeds the 25 MB presentation limit.")
        if mime not in (PPTX, DOCX, PDF, TXT):
            context.warnings.append(
                f"No text was extracted from {document['original_name'][:200]}. Attach an image separately for vision."
            )
            continue
        path = document["storage_path"]
        if not path.startswith(f"{db.professor_id}/"):
            raise NotFoundError()
        indexed = []
        if mime == PDF and document.get("page_count"):
            pages = await db.select(
                "document_pages",
                columns="page_number,status,text_layer",
                filters=owned(db, document_id, key="document_id"),
                order=[("page_number", "asc")],
                limit=301,
            )
            if len(pages) == document["page_count"] <= 300 and all(row["status"] in ("analysed", "blank") for row in pages):
                indexed = [(f"Page {row['page_number']}", row["text_layer"][:6500]) for row in pages if row["text_layer"]]
        if not indexed:
            data = await db.download("assessment-files", path)
            indexed = await asyncio.to_thread(extract, data, mime)
        append(document_id, document["original_name"], indexed, "course")
    return context
