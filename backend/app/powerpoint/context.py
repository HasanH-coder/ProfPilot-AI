"""Read only explicitly selected sources and preserve the locations supplied by parsers."""

import asyncio
import io
import json
import math
import re
from collections import Counter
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

# Words that say nothing about which page a slide needs. Rarer terms are weighed by BM25's IDF anyway; these are
# listed because a brief is full of them ("Use the slide's example from the lecture").
STOPWORDS = frozenset(
    "an as at be by do if in is it of on or so to we its how "
    "the and for are but not you all any can had has have was were been being this that these those with from into "
    "than then them they their there what when which while who whom will would should could each other only also "
    "very just over under about after before between through during does did doing make made use used using show "
    "shows slide slides lecture lectures page pages student students example examples".split()
)
TOKEN = re.compile(r"[^\W_]+")
# A brief that names its evidence ("Pages 12–14", "pp. 3-5", "Slide 4") gets those locations first.
NAMED = re.compile(r"\b(pages?|pp?\.|slides?)\s*(\d{1,3})(?:\s*(?:[-–—]|to)\s*(\d{1,3}))?", re.I)
LOCATION = re.compile(r"(Page|Slide)s? (\d+)(?:–(\d+))?")


def tokens(text: str) -> list[str]:
    """Words and numbers of two or more characters, so acronyms such as PCA and SVM count."""
    return [word for word in TOKEN.findall(text.casefold()) if len(word) > 1 and word not in STOPWORDS]


def named_locations(text: str) -> list[tuple[str, int, int]]:
    named = []
    for kind, start, end in NAMED.findall(text):
        first, last = int(start), int(end or start)
        if first <= last:
            named.append(("slide" if kind.casefold().startswith("slide") else "page", first, last))
    return named


def mentioned(location: str, named: list[tuple[str, int, int]], query: str) -> bool:
    found = LOCATION.fullmatch(location)
    if found:
        kind, first = found[1].casefold(), int(found[2])
        last = int(found[3] or first)
        return any(kind == want and first <= stop and start <= last for want, start, stop in named)
    heading = location.removeprefix("Section: ").casefold()
    return location.startswith("Section: ") and len(heading) >= 6 and heading in query


@dataclass
class Context:
    sources: list[Source] = field(default_factory=list)
    excerpts: list[dict] = field(default_factory=list)
    images: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    _index: tuple = field(default=(), init=False, repr=False, compare=False)

    def index(self):
        """Term counts per excerpt, rebuilt only when the selected excerpts change."""
        key = tuple((row["source_id"], row["location"], len(row["text"])) for row in self.excerpts)
        if not self._index or self._index[0] != key:
            documents = [Counter(tokens(row["text"])) for row in self.excerpts]
            lengths = [sum(document.values()) for document in documents]
            frequency = Counter(term for document in documents for term in document)
            self._index = (key, documents, lengths, frequency)
        return self._index[1:]

    def ranked(self, topic: str, focus: str = "") -> list[dict]:
        """Most relevant excerpts first: locations the query names, then Okapi BM25 over the query's terms.

        A slide batch asks with its own titles and briefs as `focus`, as in query-based slide generation (Sun et
        al., D2S, NAACL 2021), so it gets the pages it needs rather than those sharing the most common words. The
        lecture-wide `topic` is the same for every batch, so with a focus it only breaks near-ties.
        Ties keep the source-selection order."""
        if not self.excerpts:
            return []
        documents, lengths, frequency = self.index()
        query = f"{focus}\n{topic}".casefold()
        named = named_locations(f"{focus}\n{topic}")
        count = len(documents)
        average = sum(lengths) / count or 1
        k1, b = 1.2, 0.75
        weighted = [(set(tokens(focus)), 1.0), (set(tokens(topic)), 0.25 if focus.strip() else 1.0)]
        weights: Counter = Counter()
        for terms, share in weighted:
            for term in terms:
                weights[term] += share * math.log(1 + (count - frequency[term] + 0.5) / (frequency[term] + 0.5))

        def score(index: int) -> float:
            document, length = documents[index], lengths[index]
            norm = k1 * (1 - b + b * length / average)
            return sum(
                weight * document[term] * (k1 + 1) / (document[term] + norm) for term, weight in weights.items() if document[term]
            )

        order = sorted(
            range(count),
            key=lambda index: (not mentioned(self.excerpts[index]["location"], named, query), -score(index), index),
        )
        return [self.excerpts[index] for index in order]

    def prompt(self, topic: str = "", focus: str = "") -> str:
        # Select related pages across documents instead of truncating the first source.
        chosen, remaining = [], MAX_CONTEXT
        for excerpt in self.ranked(topic, focus):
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
