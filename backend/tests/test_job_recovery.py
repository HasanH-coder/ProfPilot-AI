"""Jobs run in the API's process (F08). When one is lost (the server restarted or crashed, the session expired), what
it left under way is repaired, not only shown differently: its run is saved as interrupted, an exam it left
"generating" is saved as stopped (so it can be resumed, keeping what was written), and a quality check it left
"running" can be run again. A normal shutdown records this at once."""

import asyncio
from datetime import UTC, datetime, timedelta

from app.core.errors import AuthenticationError, DatabaseError
from app.services import jobs
from app.services.jobs import EXAM_INTERRUPTED_MESSAGE, INTERRUPTED_MESSAGE, RunContext, job_runner
from tests.helpers import auth
from tests.test_revisions import ready_exam
from tests.test_workflow import generate

LONG_AGO = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()


def _row(supabase, table: str, row_id: str) -> dict:
    return next(row for row in supabase.tables[table] if row["id"] == row_id)


def _left_by_a_crash(supabase, db_a, exam: dict, *, kind: str = "generation", **exam_values) -> dict:
    """The exam as a job lost mid-way leaves it: under way, unchanged for a while, its run no longer reporting."""
    row = _row(supabase, "exams", exam["id"])
    row.update({"status": "generating", **exam_values, "updated_at": LONG_AGO})
    [lost] = asyncio.run(
        db_a.insert(
            "ai_runs",
            {
                "exam_project_id": row["exam_project_id"],
                "exam_id": exam["id"],
                "kind": kind,
                "started_at": LONG_AGO,
                "heartbeat_at": LONG_AGO,
            },
        )
    )
    return lost


def test_an_exam_left_generating_by_a_lost_job_is_stopped_and_can_be_resumed(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a, keys=False)
    lost = _left_by_a_crash(supabase, db_a, exam)
    assessment_id = exam["assessmentId"]

    shown = api.get(f"/api/assessments/{assessment_id}/exam", headers=auth()).json()
    assert shown["status"] == "failed" and shown["errorMessage"] == EXAM_INTERRUPTED_MESSAGE
    # Saved, not only shown: the run and the exam say so in the database.
    run = _row(supabase, "ai_runs", lost["id"])
    assert run["status"] == "failed" and run["error_message"] == INTERRUPTED_MESSAGE and run["finished_at"]
    assert _row(supabase, "exams", exam["id"])["status"] == "failed"
    # Nothing written was lost, and generation continues from where it stopped.
    assert len(shown["questions"]) == len(exam["questions"])
    resumed = generate(api, assessment_id, resume=True)
    assert resumed["id"] == exam["id"] and resumed["status"] == "ready"


def test_the_status_the_page_polls_repairs_it_too(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a, keys=False)
    for earlier in supabase.tables["ai_runs"]:  # the jobs that made the exam came before the lost one
        earlier["started_at"] = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    _left_by_a_crash(supabase, db_a, exam)
    status = api.get(f"/api/assessments/{exam['assessmentId']}/ai-status", headers=auth()).json()
    assert status["exam"]["status"] == "failed"
    assert next(run for run in status["runs"] if run["kind"] == "generation")["status"] == "failed"


def test_a_quality_check_left_running_can_be_run_again(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a, keys=False)
    _left_by_a_crash(supabase, db_a, exam, kind="review", status="ready", review_status="running")
    shown = api.get(f"/api/exams/{exam['id']}", headers=auth()).json()
    assert shown["status"] == "ready" and shown["reviewStatus"] == "failed"
    assert api.post(f"/api/exams/{exam['id']}/review", headers=auth()).status_code == 202


def test_a_live_job_and_a_job_about_to_start_are_left_alone(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a, keys=False)
    lost = _left_by_a_crash(supabase, db_a, exam)
    # Still reporting: the job is alive.
    _row(supabase, "ai_runs", lost["id"])["heartbeat_at"] = datetime.now(UTC).isoformat()
    assert api.get(f"/api/exams/{exam['id']}", headers=auth()).json()["status"] == "generating"
    # No job yet, but the exam was only just set generating: its job is being started.
    _row(supabase, "ai_runs", lost["id"])["status"] = "succeeded"
    _row(supabase, "exams", exam["id"])["updated_at"] = datetime.now(UTC).isoformat()
    assert api.get(f"/api/exams/{exam['id']}", headers=auth()).json()["status"] == "generating"


def test_a_lost_job_with_no_run_left_running_still_stops_its_exam(api, supabase, db_a):
    # The session expired mid-job: nothing could be written, and a newer start already closed the run.
    exam = ready_exam(api, supabase, db_a, keys=False)
    lost = _left_by_a_crash(supabase, db_a, exam)
    _row(supabase, "ai_runs", lost["id"])["status"] = "failed"
    assert api.get(f"/api/exams/{exam['id']}", headers=auth()).json()["status"] == "failed"


def test_a_run_that_reports_again_is_not_overwritten(supabase, db_a, api):
    exam = ready_exam(api, supabase, db_a, keys=False)
    lost = _left_by_a_crash(supabase, db_a, exam)
    seen = dict(lost)
    _row(supabase, "ai_runs", lost["id"])["heartbeat_at"] = datetime.now(UTC).isoformat()  # it beat meanwhile
    assert asyncio.run(jobs.expire_run(db_a, seen)) is False
    assert _row(supabase, "ai_runs", lost["id"])["status"] == "running"


def test_shutdown_records_running_jobs_at_once(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a, keys=False)
    assessment_id = exam["assessmentId"]
    _row(supabase, "exams", exam["id"])["status"] = "generating"

    async def stopped_by_shutdown() -> dict:
        never = asyncio.Event()

        async def work(run: RunContext) -> None:
            await run.stage("generating_questions")
            await never.wait()

        started = await job_runner.start(db_a, assessment_id=assessment_id, kind="generation", work=work, exam_id=exam["id"])
        await asyncio.sleep(0)
        await job_runner.shutdown()
        return started

    started = asyncio.run(stopped_by_shutdown())
    run = _row(supabase, "ai_runs", started["id"])
    assert run["status"] == "failed" and run["error_message"] == INTERRUPTED_MESSAGE
    shown = api.get(f"/api/assessments/{assessment_id}/exam", headers=auth()).json()
    assert shown["status"] == "failed" and shown["errorMessage"] == EXAM_INTERRUPTED_MESSAGE
    assert generate(api, assessment_id, resume=True)["status"] == "ready"


def test_a_passing_database_error_does_not_stop_the_heartbeat(monkeypatch):
    monkeypatch.setattr(jobs, "HEARTBEAT_SECONDS", 0)
    beats: list[str] = []

    class Flaky:
        professor_id = "p1"

        async def update(self, table, values, *, filters, columns="*"):
            beats.append("tried")
            if len(beats) == 1:
                raise DatabaseError()
            if len(beats) == 4:
                raise AuthenticationError()  # the session expired: nothing more can be written
            return [{"id": "r1"}]

    async def beat() -> None:
        await asyncio.wait_for(job_runner._beat(RunContext(run_id="r1", db=Flaky())), timeout=2)

    asyncio.run(beat())
    assert len(beats) == 4  # kept beating after the passing error, stopped once the session expired
