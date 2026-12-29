"""Finds the parts of the uploaded material that matter for a request.

Instead of sending every page to the model, requests describe what they need
(the professor's prompt, a planned question's topic) and get back the most
relevant chunks, within a size budget. The search runs in Postgres
(match_document_chunks) as the professor, so it only ever sees their files.
"""

import asyncio
import logging
import re
from dataclasses import dataclass

from app.ai.openai_service import QUICK_PAUSES, OpenAIService, Usage
from app.ai.prompts import DataFramer
from app.core.errors import AIServiceError, AppError
from app.db.supabase import Database
from app.services.document_ingestion import vector_literal

logger = logging.getLogger("profpilot.retrieval")

# Reciprocal rank fusion: a result's score is the sum of 1 / (K + its rank) in each list it's in.
_FUSION_K = 60
# Words too common to search a lecture by.
_STOP = {
    "this", "that", "with", "from", "what", "which", "when", "where", "about", "into", "their", "there", "these",
    "those", "than", "then", "them", "they", "will", "would", "should", "could", "have", "each", "every",
    "apply", "explain", "describe", "question", "lecture", "topic", "concept", "student", "students", "using",
    # Short ones: every other three-letter word is searched for, as it may be an acronym typed in lower case ("svm").
    "the", "and", "for", "are", "but", "not", "you", "all", "any", "can", "had", "has", "was", "his", "her", "him",
    "she", "its", "our", "out", "off", "own", "too", "who", "how", "why", "now", "nor", "few", "yet", "did", "does",
    "don", "one", "two", "use", "may", "let", "new", "via", "per", "get", "got", "say", "see", "way",
}  # fmt: skip
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*")


@dataclass
class Excerpt:
    chunk_id: str
    document_id: str
    document_name: str
    location: str | None
    content: str
    similarity: float
    # A short id the model can cite, e.g. "S3". Assigned per request.
    ref: str = ""
    # The pages it spans (first, last), when known.
    pages: tuple[int | None, int | None] = (None, None)

    @property
    def label(self) -> str:
        return f"{self.document_name}, {self.location}" if self.location else self.document_name

    def covers(self, document_id: str, page: int) -> bool:
        first, last = self.pages
        return self.document_id == document_id and first is not None and first <= page <= (last or first)


def _clean(queries: list[str]) -> list[str]:
    return [query.strip()[:4000] for query in queries if query and query.strip()]


def _search_words(query: str) -> list[str]:
    """The words to look for in the slides. Two-letter words count only when written as a term ("AI", "F1"), since
    in lower case they are nearly always "is", "of", "to"..."""
    words = [word for word in _WORD.findall(query) if len(word) > 2 or (len(word) == 2 and word.upper() == word)]
    # "or" joins the words in the search itself, so it can't be one of them.
    return [word for word in dict.fromkeys(word.lower() for word in words) if word not in _STOP and word != "or"]


class DocumentRetrievalService:
    def __init__(self, db: Database, ai: OpenAIService, usage: Usage | None = None) -> None:
        self.db = db
        self.ai = ai
        self.usage = usage or Usage()
        # Query vectors already made (prepare(), earlier searches), by query text.
        self._vectors: dict[str, list[float]] = {}
        # Set when the meaning search couldn't be done: the rest of this job searches by words only, at once.
        self._meaning_unavailable = False

    async def prepare(self, queries: list[str]) -> None:
        """Makes the vectors of every query a job will search for in one request, so its searches (several at once)
        don't each send their own. Nothing is lost when it fails: the searches then go by words only."""
        await self._query_vectors(_clean(queries))

    async def _query_vectors(self, queries: list[str]) -> list[list[float]] | None:
        """The queries' vectors, or None when they can't be made now (the AI service is busy or unavailable)."""
        missing = list(dict.fromkeys(query for query in queries if query not in self._vectors))
        if missing and not self._meaning_unavailable:
            try:
                made = await self.ai.embed(missing, usage=self.usage, pauses=QUICK_PAUSES)
            except AIServiceError as error:
                logger.warning("Searching the course material by words only: meaning search unavailable (%s)", error.code)
                self._meaning_unavailable = True
            else:
                self._vectors.update(zip(missing, made, strict=True))
        if any(query not in self._vectors for query in queries):
            return None
        return [self._vectors[query] for query in queries]

    async def search(
        self,
        assessment_id: str,
        queries: list[str],
        *,
        document_names: dict[str, str],
        categories: tuple[str, ...] = ("course_material",),
        per_query: int = 8,
        max_excerpts: int = 12,
        max_chars: int = 24_000,
        exclude: set[str] | None = None,
    ) -> list[Excerpt]:
        """The most relevant material for any of the queries, best first.

        Hybrid: the chunks closest in meaning (embeddings), and the slides that contain the queries'
        words (full-text search over every slide's words), merged by reciprocal rank.
        A page already inside a chosen chunk lifts that chunk instead of repeating it. When the AI service can't
        make the queries' vectors (busy, rate limited), the word search alone is used, rather than failing the job.
        """
        queries = _clean(queries)
        if not queries:
            return []
        self.usage.retrievals += 1
        vectors = await self._query_vectors(queries) or []
        # One similarity search and one word search per query, all at once (each a read as the professor).
        searches = [
            self.db.rpc(
                "match_document_chunks",
                {
                    "p_exam_project_id": assessment_id,
                    "p_query_embedding": vector_literal(vector),
                    "p_categories": list(categories),
                    "p_match_count": per_query,
                },
            )
            for vector in vectors
        ]
        if "course_material" in categories:
            searches += [self._page_search(assessment_id, query, per_query) for query in queries]
        results = await asyncio.gather(*searches)
        chunk_results, page_results = results[: len(vectors)], results[len(vectors) :]
        best: dict[str, Excerpt] = {}
        score: dict[str, float] = {}
        for rows in chunk_results:
            for rank, row in enumerate(rows or []):
                if exclude and row["id"] in exclude:
                    continue
                similarity = float(row.get("similarity") or 0)
                current = best.get(row["id"])
                if current is None or similarity > current.similarity:
                    best[row["id"]] = Excerpt(
                        chunk_id=row["id"],
                        document_id=row["document_id"],
                        document_name=document_names.get(row["document_id"], "Uploaded file"),
                        location=row.get("location_label"),
                        content=row["content"],
                        similarity=similarity,
                        pages=(row.get("page_start"), row.get("page_end")),
                    )
                score[row["id"]] = score.get(row["id"], 0.0) + 1 / (_FUSION_K + rank)
        for rows in page_results:
            for rank, row in enumerate(rows or []):
                key = next((e.chunk_id for e in best.values() if e.covers(row["document_id"], row["page_number"])), None)
                if key is None:
                    key = row["id"]
                    if exclude and key in exclude:
                        continue
                    best.setdefault(
                        key,
                        Excerpt(
                            chunk_id=key,
                            document_id=row["document_id"],
                            document_name=document_names.get(row["document_id"], "Uploaded file"),
                            location=f"Page {row['page_number']}",
                            content=f"[Page {row['page_number']}]\n{row['search_text']}",
                            similarity=0.0,
                            pages=(row["page_number"], row["page_number"]),
                        ),
                    )
                score[key] = score.get(key, 0.0) + 1 / (_FUSION_K + rank)
        ranked = sorted(best.values(), key=lambda excerpt: (score.get(excerpt.chunk_id, 0.0), excerpt.similarity), reverse=True)
        return _fit(ranked, max_excerpts, max_chars)

    async def _page_search(self, assessment_id: str, query: str, count: int) -> list[dict]:
        """Analysed pages containing the query's words (any of them), best first; [] if unavailable."""
        words = _search_words(query)
        if not words:
            return []
        try:
            return await self.db.rpc(
                "search_document_pages",
                {"p_exam_project_id": assessment_id, "p_query": " or ".join(words[:16]), "p_match_count": count},
            )
        except AppError as error:  # e.g. the document_pages migration isn't applied yet: meaning search alone
            logger.warning("Page word search unavailable: %s", error.code)
            return []

    async def spread(
        self,
        document_ids: list[str],
        *,
        document_names: dict[str, str],
        per_document: int = 3,
        max_chars: int = 16_000,
    ) -> list[Excerpt]:
        """Evenly spaced chunks from each file, for a broad view of the material."""

        async def chosen_ids(document_id: str) -> list[str]:
            # Only the ids first: a long file has hundreds of chunks, and only a few are used.
            rows = await self.db.select(
                "document_chunks",
                columns="id, chunk_index",
                filters=[("document_id", "eq", document_id), ("professor_id", "eq", self.db.professor_id)],
                order=[("chunk_index", "asc")],
            )
            step = max(1, len(rows) // per_document)
            return [row["id"] for row in rows[::step][:per_document]]

        picked = [chunk_id for ids in await asyncio.gather(*(chosen_ids(doc) for doc in document_ids)) for chunk_id in ids]
        if not picked:
            return []
        rows = await self.db.select(
            "document_chunks",
            columns="id, document_id, chunk_index, content, location_label",
            filters=[("id", "in", picked), ("professor_id", "eq", self.db.professor_id)],
        )
        by_id = {row["id"]: row for row in rows}
        excerpts = [
            Excerpt(
                chunk_id=row["id"],
                document_id=row["document_id"],
                document_name=document_names.get(row["document_id"], "Uploaded file"),
                location=row.get("location_label"),
                content=row["content"],
                similarity=0.0,
            )
            for row in (by_id.get(chunk_id) for chunk_id in picked)
            if row is not None
        ]
        return _fit(excerpts, len(excerpts), max_chars)


def _fit(excerpts: list[Excerpt], max_excerpts: int, max_chars: int) -> list[Excerpt]:
    chosen: list[Excerpt] = []
    used = 0
    for excerpt in excerpts:
        if len(chosen) >= max_excerpts:
            break
        if used + len(excerpt.content) > max_chars and chosen:
            continue
        chosen.append(excerpt)
        used += len(excerpt.content)
    return chosen


def assign_refs(excerpts: list[Excerpt], prefix: str = "S") -> list[Excerpt]:
    for number, excerpt in enumerate(excerpts, start=1):
        excerpt.ref = f"{prefix}{number}"
    return excerpts


def render_excerpts(excerpts: list[Excerpt], framer: DataFramer, *, title: str = "COURSE MATERIAL EXCERPTS") -> str:
    if not excerpts:
        return f"{title}: none available."
    blocks = [framer.block("excerpt", f"id {excerpt.ref} | {excerpt.label}", excerpt.content) for excerpt in excerpts]
    return f"{title} (cite them by id)\n" + "\n\n".join(blocks)
