"""Spending and load controls (F12): how much AI work one professor, and the server, can ask for at once.

Requests that may start AI work are limited per professor (reads never count); background jobs running at
once are capped per professor, counted in the database, without ever refusing a step a running job needs
to finish its own work; and OpenAI requests in flight are capped for the whole server."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.api import deps
from app.api.deps import get_ai
from app.core.config import settings
from app.main import app
from tests.helpers import auth
from tests.seed import seed_assessment, seed_document
from tests.test_openai_service import Answer, FakeResponses, response
from tests.test_revisions import version_a
from tests.test_workflow import A_SETTINGS, generate, interpret_and_approve


def run(coroutine):
    return asyncio.run(coroutine)


@pytest.fixture
def limited_api(api, ai, monkeypatch):
    """The API with its real AI dependency (and so its request limit), the fake AI behind it."""
    app.dependency_overrides.pop(get_ai)
    monkeypatch.setattr(deps, "get_openai_service", lambda: ai)
    return api


def test_requests_that_may_start_ai_work_are_limited_per_professor(limited_api, db_a, db_b, monkeypatch):
    monkeypatch.setattr(settings, "ai_requests_per_window", 3)
    mine = run(seed_assessment(db_a))
    for _ in range(3):
        assert limited_api.post(f"/api/assessments/{mine['id']}/interpretation", headers=auth()).status_code != 429
    refused = limited_api.post(f"/api/assessments/{mine['id']}/interpretation", headers=auth())
    assert refused.status_code == 429 and refused.json()["error"]["code"] == "rate_limited"
    assert "wait about" in refused.json()["error"]["message"]

    # Reading never counts, and another professor isn't affected.
    assert limited_api.get(f"/api/assessments/{mine['id']}/ai-status", headers=auth()).status_code == 200
    theirs = run(seed_assessment(db_b))
    assert limited_api.post(f"/api/assessments/{theirs['id']}/interpretation", headers=auth("token-b")).status_code == 202


def _running(db, assessment_id: str, kind: str, *, minutes_ago: int = 0) -> None:
    when = (datetime.now(UTC) - timedelta(minutes=minutes_ago)).isoformat()
    run(db.insert("ai_runs", {"exam_project_id": assessment_id, "kind": kind, "started_at": when, "heartbeat_at": when}))


def test_running_jobs_are_capped_per_professor(api, db_a, db_b, monkeypatch):
    monkeypatch.setattr(settings, "max_running_jobs_per_professor", 2)
    busy = [run(seed_assessment(db_a)) for _ in range(2)]
    _running(db_a, busy[0]["id"], "interpretation")
    _running(db_a, busy[1]["id"], "document_processing")
    _running(db_a, busy[1]["id"], "generation", minutes_ago=10)  # interrupted: doesn't count

    third = run(seed_assessment(db_a))
    refused = api.post(f"/api/assessments/{third['id']}/interpretation", headers=auth())
    assert refused.status_code == 429 and refused.json()["error"]["code"] == "too_many_jobs"
    assert "already working on 2 things" in refused.json()["error"]["message"]
    # Another professor's jobs are theirs.
    theirs = run(seed_assessment(db_b))
    assert api.post(f"/api/assessments/{theirs['id']}/interpretation", headers=auth("token-b")).status_code == 202


def test_a_running_generation_still_finishes_its_own_exam_under_the_cap(api, supabase, db_a, monkeypatch):
    assessment = run(seed_assessment(db_a, **A_SETTINGS))  # two versions: generation starts their job itself
    run(seed_document(supabase, db_a, assessment["id"]))
    interpret_and_approve(api, assessment["id"])
    monkeypatch.setattr(settings, "max_running_jobs_per_professor", 1)
    exam = generate(api, assessment["id"])
    assert exam["status"] == "ready" and len(exam["versions"]) == 2 and version_a(exam)
    assert {run["kind"] for run in supabase.tables["ai_runs"] if run["status"] == "succeeded"} >= {"generation", "versioning"}


def test_openai_requests_in_flight_are_capped_for_the_server(monkeypatch):
    monkeypatch.setattr(settings, "max_concurrent_ai_requests", 2)
    in_flight, most = 0, 0

    class Slow(FakeResponses):
        async def parse(self, **kwargs):
            nonlocal in_flight, most
            in_flight += 1
            most = max(most, in_flight)
            await asyncio.sleep(0.01)
            in_flight -= 1
            return response(Answer(total=1))

    async def many() -> list[Answer]:
        from types import SimpleNamespace

        from app.ai.openai_service import OpenAIService

        ai = OpenAIService(client=SimpleNamespace(responses=Slow([])))
        return await asyncio.gather(*(ai.parse(purpose="t", instructions="i", input="x", schema=Answer) for _ in range(6)))

    assert [answer.total for answer in run(many())] == [1] * 6
    assert most == 2  # the others waited their turn; none failed
