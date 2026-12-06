"""Reads past PostgREST's max_rows (F07): the real adapter pages through every row, in a fixed order, and never
returns a silently shortened result. A fake PostgREST that caps each response, as Supabase does, stands in for it."""

import asyncio
from urllib.parse import parse_qsl

import httpx2
import pytest

from app.core.config import settings
from app.core.security import CurrentProfessor
from app.db.supabase import SupabaseDatabase

MAX_ROWS = 1000


def capped_postgrest(rows: list[dict], requests: list[dict]) -> httpx2.MockTransport:
    def handle(request: httpx2.Request) -> httpx2.Response:
        params = dict(parse_qsl(request.url.query.decode() if isinstance(request.url.query, bytes) else request.url.query))
        requests.append(params)
        result = rows
        for key in ("exam_id", "exam_project_id"):
            if key in params:
                result = [row for row in result if f"eq.{row[key]}" == params[key]]
        if "order" in params:
            for part in reversed(params["order"].split(",")):
                column, direction = part.split(".")
                result = sorted(result, key=lambda row: row[column], reverse=direction == "desc")
        offset = int(params.get("offset", 0))
        limit = min(int(params.get("limit", MAX_ROWS)), MAX_ROWS)  # max_rows: never more, and no warning
        return httpx2.Response(200, json=result[offset : offset + limit])

    return httpx2.MockTransport(handle)


def database(rows: list[dict], requests: list[dict]) -> SupabaseDatabase:
    settings.supabase_url = settings.supabase_url or "http://supabase.test"
    settings.supabase_publishable_key = settings.supabase_publishable_key or "publishable"
    client = httpx2.AsyncClient(transport=capped_postgrest(rows, requests))
    return SupabaseDatabase(CurrentProfessor(id="p1", email=None, access_token="token"), client=client)


def questions(count: int) -> list[dict]:
    return [{"id": f"{n:08d}", "exam_id": "e1", "position": count - n} for n in range(count)]


def test_a_large_read_returns_every_row_once():
    requests: list[dict] = []
    rows = questions(2_345)  # 20 versions of a long exam can pass the cap
    found = asyncio.run(database(rows, requests).select("exam_questions", filters=[("exam_id", "eq", "e1")]))
    assert len(found) == 2_345 and len({row["id"] for row in found}) == 2_345
    assert [request.get("offset", "0") for request in requests] == ["0", "1000", "2000"]
    # One fixed order across pages: the row key breaks every tie.
    assert all(request["order"] == "id.asc" for request in requests)


def test_a_requested_order_is_kept_and_made_total():
    requests: list[dict] = []
    found = asyncio.run(database(questions(1_500), requests).select("exam_questions", order=[("position", "asc")]))
    assert [row["position"] for row in found] == list(range(1, 1_501))
    assert requests[0]["order"] == "position.asc,id.asc"


def test_a_small_read_is_one_request_as_before():
    requests: list[dict] = []
    found = asyncio.run(database(questions(30), requests).select("exam_questions"))
    assert len(found) == 30 and len(requests) == 1


def test_an_exact_page_needs_one_more_request_to_know_it_is_the_end():
    requests: list[dict] = []
    found = asyncio.run(database(questions(1_000), requests).select("exam_questions"))
    assert len(found) == 1_000 and len(requests) == 2


def test_a_limit_above_the_cap_is_honoured_in_pages_and_a_small_limit_is_untouched():
    requests: list[dict] = []
    db = database(questions(3_000), requests)
    assert len(asyncio.run(db.select("exam_questions", limit=1_200))) == 1_200
    assert [r.get("limit") for r in requests] == ["1000", "200"]
    requests.clear()
    assert len(asyncio.run(db.select("exam_questions", limit=5))) == 5
    assert requests == [{"select": "*", "limit": "5"}]


def test_tables_without_an_id_page_by_their_own_key():
    requests: list[dict] = []
    rows = [{"exam_project_id": "a1", "document_id": f"{n:05d}"} for n in range(1_200)]
    found = asyncio.run(database(rows, requests).select("assessment_documents"))
    assert len(found) == 1_200
    assert requests[0]["order"] == "exam_project_id.asc,document_id.asc"


@pytest.fixture(autouse=True)
def _restore_settings():
    saved = (settings.supabase_url, settings.supabase_publishable_key)
    yield
    settings.supabase_url, settings.supabase_publishable_key = saved
