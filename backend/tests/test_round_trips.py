"""Each database call is a network round trip (hundreds of milliseconds to a far-away region), so the
requests the professor waits on read what they need at once rather than one table after another."""

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest

from app.core.concurrency import concurrently
from tests.fakes import FakeDatabase
from tests.helpers import auth, wait_for_run
from tests.seed import seed_assessment, seed_document

CALLS = ("select", "select_one", "insert", "update", "delete", "rpc", "download")


class RoundTrips:
    """Counts the waits a request makes on the database: calls made at once count as one wait."""

    def __init__(self) -> None:
        self.count = 0
        # The waits before a job was started (its ai_runs row inserted): what "Start" makes the professor wait.
        self.before_job: int | None = None
        self._in_flight = 0

    def reset(self) -> None:
        self.count = 0
        self.before_job = None


@pytest.fixture
def round_trips(monkeypatch: pytest.MonkeyPatch) -> Iterator[RoundTrips]:
    trips = RoundTrips()

    def counted(name: str):
        original = getattr(FakeDatabase, name)

        async def call(self, *args, **kwargs):
            if trips._in_flight == 0:
                trips.count += 1
            if name == "insert" and args and args[0] == "ai_runs" and trips.before_job is None:
                trips.before_job = trips.count
            trips._in_flight += 1
            try:
                await asyncio.sleep(0)  # let the calls made at the same time start before this one ends
                return await original(self, *args, **kwargs)
            finally:
                trips._in_flight -= 1

        return call

    for name in CALLS:
        monkeypatch.setattr(FakeDatabase, name, counted(name))
    yield trips


def measure(api, trips: RoundTrips, method: str, path: str, **body: Any) -> tuple[int, dict]:
    """The waits on the database a request makes; for one that starts a job, those before the job starts
    (the job is then waited for, so the next request is measured alone)."""
    trips.reset()
    response = api.request(method, path, headers=auth(), json=body or None)
    assert response.status_code < 300, response.text
    waits = trips.before_job if trips.before_job is not None else trips.count
    result = response.json()
    if isinstance(result, dict) and isinstance(result.get("run"), dict):
        assert wait_for_run(api, result["run"]["id"])["status"] == "succeeded"
    return waits, result


def test_concurrently_raises_the_first_failure_in_argument_order() -> None:
    async def fail(message: str, delay: float) -> None:
        await asyncio.sleep(delay)
        raise ValueError(message)

    async def ok() -> int:
        return 1

    assert asyncio.run(concurrently(ok(), ok())) == [1, 1]
    with pytest.raises(ValueError, match="first"):
        asyncio.run(concurrently(fail("first", 0.02), fail("second", 0), ok()))


def test_the_requests_a_professor_waits_on_make_few_round_trips(api, supabase, db_a, round_trips) -> None:
    assessment = asyncio.run(seed_assessment(db_a, duration_minutes=90))
    asyncio.run(seed_document(supabase, db_a, assessment["id"]))
    base = f"/api/assessments/{assessment['id']}"
    waits: dict[str, int] = {}

    waits["ai-status"], _ = measure(api, round_trips, "GET", f"{base}/ai-status")
    waits["start interpretation"], _ = measure(api, round_trips, "POST", f"{base}/interpretation")
    waits["interpretation"], _ = measure(api, round_trips, "GET", f"{base}/interpretation")
    waits["approve"], approved = measure(api, round_trips, "POST", f"{base}/interpretation/approval")
    assert approved["status"] == "approved"
    waits["start plan"], _ = measure(api, round_trips, "POST", f"{base}/question-plan")
    waits["plan"], _ = measure(api, round_trips, "GET", f"{base}/question-plan")
    waits["start writing"], started = measure(api, round_trips, "POST", f"{base}/question-plan/exam", replace=False)
    waits["plan with questions"], plan = measure(api, round_trips, "GET", f"{base}/question-plan")
    assert all(question["written"] for question in plan["questions"])
    waits["exam"], exam = measure(api, round_trips, "GET", f"{base}/exam")
    waits["exam by id"], _ = measure(api, round_trips, "GET", f"/api/exams/{exam['id']}")
    waits["readiness"], _ = measure(api, round_trips, "GET", f"/api/exams/{exam['id']}/readiness")
    waits["start answer keys"], _ = measure(api, round_trips, "POST", f"/api/exams/{exam['id']}/answer-keys")
    assert started["examId"] == exam["id"]

    # Read one table after another, these were 6, 6, 3, 7, 9, 2, 20, 6, 5, 3, 3 and 7.
    budget = {
        "ai-status": 1,
        "start interpretation": 4,
        "interpretation": 1,
        "approve": 2,
        "start plan": 3,
        "plan": 1,
        "start writing": 9,
        "plan with questions": 3,
        "exam": 3,
        "exam by id": 2,
        "readiness": 2,
        "start answer keys": 4,
    }
    assert {name: count for name, count in waits.items() if count > budget[name]} == {}
