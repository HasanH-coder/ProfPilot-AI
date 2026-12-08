"""Long AI jobs that run after the request returns, with progress in ai_runs.

The browser starts a job, gets its id back immediately, and polls its status.
Each job records its current stage ("planning", "generating questions", …;
never a made-up percentage) and a heartbeat. A job whose heartbeat stops (the
server restarted, the session expired) is reported as interrupted, never left
"running" forever. A partial unique index allows only one running job of each
kind per assessment.

Jobs live in this process. What a lost job leaves behind is repaired, not just
shown differently: its run is saved as failed, and an exam it left "generating"
(or a quality check it left "running") is saved as stopped, so it can be
resumed (see settle_exam). When the server stops normally, its jobs are recorded
this way at once (JobRunner.shutdown); after a crash, once their heartbeat is
stale.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.ai.openai_service import Usage
from app.core.config import settings
from app.core.errors import AppError, AuthenticationError, ConflictError, RateLimitedError
from app.db.supabase import Database

logger = logging.getLogger("profpilot.jobs")

HEARTBEAT_SECONDS = 30
# No heartbeat for this long means the job was interrupted.
STALE_AFTER = timedelta(minutes=3)
RUN_COLUMNS = (
    "id, exam_project_id, exam_id, kind, status, stage, error_message, "
    "input_tokens, output_tokens, started_at, heartbeat_at, finished_at"
)

INTERRUPTED_MESSAGE = "This was interrupted before it finished. Please try again."
STOPPED_MESSAGE = "This was stopped because something newer replaced it."
EXAM_INTERRUPTED_MESSAGE = (
    "Generation was interrupted before it finished. The questions already written were kept: continue to write the rest."
)
# An exam changed this recently may still be getting its job (one is created just before its job starts).
SETTLE_GRACE = timedelta(minutes=1)

# What a running job has written so far, for a job that shows its answer while writing it (the improved
# prompt): kept by this process, like the job itself, and dropped once the job ends.
_drafts: dict[str, str] = {}


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _when(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def is_stale(run: dict[str, Any]) -> bool:
    if run.get("status") != "running":
        return False
    when = _when(run.get("heartbeat_at") or run.get("started_at"))
    return when is None or datetime.now(UTC) - when > STALE_AFTER


async def expire_run(db: Database, run: dict[str, Any]) -> bool:
    """Saves a stale run as interrupted. False if it isn't stale, or reported or finished meanwhile."""
    if not is_stale(run):
        return False
    heartbeat = run.get("heartbeat_at")
    rows = await db.update(
        "ai_runs",
        {"status": "failed", "stage": "failed", "error_message": INTERRUPTED_MESSAGE, "finished_at": now_iso()},
        filters=[
            ("id", "eq", run["id"]),
            ("status", "eq", "running"),
            # A heartbeat saved since it was read means the job is alive after all.
            ("heartbeat_at", "eq", heartbeat) if heartbeat else ("heartbeat_at", "is", None),
        ],
        columns="id",
    )
    return bool(rows)


async def interrupt_exam(db: Database, exam_id: str, *, generation: bool, review: bool) -> bool:
    """Saves an exam whose job is gone as stopped: generation as failed (so it can be resumed, keeping
    what was written) and a quality check as failed (so it can be run again). Each only if still under way."""
    owned = [("id", "eq", exam_id), ("professor_id", "eq", db.professor_id)]
    changed = False
    if generation:
        changed |= bool(
            await db.update(
                "exams",
                {"status": "failed", "error_message": EXAM_INTERRUPTED_MESSAGE},
                filters=[*owned, ("status", "eq", "generating")],
                columns="id",
            )
        )
    if review:
        changed |= bool(
            await db.update(
                "exams", {"review_status": "failed"}, filters=[*owned, ("review_status", "eq", "running")], columns="id"
            )
        )
    return changed


async def settle_exam(db: Database, exam: dict[str, Any]) -> bool:
    """Repairs an exam left "generating", or with its quality check left "running", by a job that no longer
    runs (the server restarted, the session expired): it would otherwise wait, locked, forever. Returns
    whether the exam was changed (read it again)."""
    generating = exam.get("status") == "generating"
    checking = exam.get("review_status") == "running"
    if not (generating or checking):
        return False
    updated = _when(exam.get("updated_at"))
    if updated is not None and datetime.now(UTC) - updated < SETTLE_GRACE:
        return False
    running = await db.select(
        "ai_runs",
        columns=RUN_COLUMNS,
        filters=[("exam_id", "eq", exam["id"]), ("status", "eq", "running"), ("professor_id", "eq", db.professor_id)],
    )
    live = set()
    for run in running:
        if is_stale(run):
            await expire_run(db, run)
        else:
            live.add(run["kind"])
    return await interrupt_exam(
        db,
        exam["id"],
        generation=generating and "generation" not in live,
        review=checking and not live & {"review", "versioning"},
    )


def public_run(run: dict[str, Any]) -> dict[str, Any]:
    """The run as the browser sees it; an interrupted job reads as failed."""
    status = run["status"]
    error = run.get("error_message")
    if is_stale(run):
        status, error = "failed", INTERRUPTED_MESSAGE
    return {
        "id": run["id"],
        "assessmentId": run["exam_project_id"],
        "examId": run.get("exam_id"),
        "kind": run["kind"],
        "status": status,
        "stage": run.get("stage"),
        "errorMessage": error,
        "startedAt": run.get("started_at"),
        "finishedAt": run.get("finished_at"),
        "draft": _drafts.get(run["id"]) if status == "running" else None,
    }


@dataclass
class RunContext:
    """What a job uses to report progress."""

    run_id: str
    db: Database
    usage: Usage = field(default_factory=Usage)

    async def stage(self, name: str) -> None:
        await self._update({"stage": name, "heartbeat_at": now_iso()})

    def show_draft(self, text: str) -> None:
        """What the job has written so far, shown with its progress while it runs."""
        _drafts[self.run_id] = text

    async def heartbeat(self) -> None:
        await self._update(
            {
                "heartbeat_at": now_iso(),
                "input_tokens": self.usage.input_tokens,
                "output_tokens": self.usage.output_tokens,
            }
        )

    async def _update(self, values: dict[str, Any]) -> None:
        await self.db.update("ai_runs", values, filters=[("id", "eq", self.run_id)], columns="id")


Work = Callable[[RunContext], Awaitable[None]]


class JobRunner:
    def __init__(self) -> None:
        # Keeps references so running tasks aren't garbage-collected.
        self._tasks: set[asyncio.Task[None]] = set()
        self._by_run: dict[str, asyncio.Task[None]] = {}
        # What each running job reports to, so shutdown can record it.
        self._jobs: dict[str, tuple[RunContext, str | None]] = {}

    async def start(
        self,
        db: Database,
        *,
        assessment_id: str,
        kind: str,
        work: Work,
        exam_id: str | None = None,
        stage: str = "starting",
        limited: bool = True,
    ) -> dict[str, Any]:
        """Starts `work` as a background job. `limited`: it counts against the professor's running-job cap
        (False for a step another job or request needs to finish its own work, so it's never left half done)."""
        # One read of the professor's running jobs serves both checks below.
        running = await db.select(
            "ai_runs",
            columns=RUN_COLUMNS,
            filters=[("status", "eq", "running"), ("professor_id", "eq", db.professor_id)],
        )
        # A job of this kind here that no longer runs (the server restarted) is saved as interrupted: the
        # database allows one running job of a kind per assessment, and it would block this one forever.
        for other in running:
            if other["exam_project_id"] == assessment_id and other["kind"] == kind:
                await expire_run(db, other)
        if limited:
            self._admit(running)
        try:
            rows = await db.insert(
                "ai_runs",
                {"exam_project_id": assessment_id, "exam_id": exam_id, "kind": kind, "stage": stage},
                columns=RUN_COLUMNS,
            )
        except ConflictError as error:
            raise ConflictError("This is already in progress for this assessment.", code="job_running") from error
        run = rows[0]
        context = RunContext(run_id=run["id"], db=db)
        task = asyncio.create_task(self._run(context, work, kind))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        self._by_run[run["id"]] = task
        self._jobs[run["id"]] = (context, exam_id)
        task.add_done_callback(lambda _: self._by_run.pop(run["id"], None))
        task.add_done_callback(lambda _: self._jobs.pop(run["id"], None))
        return run

    async def stop(self, db: Database, *, assessment_id: str, kind: str, stages: Sequence[str]) -> None:
        """Stops this assessment's running job of `kind` at any of `stages`, so a newer one can start at once."""
        running = await db.select(
            "ai_runs",
            columns="id",
            filters=[
                ("exam_project_id", "eq", assessment_id),
                ("kind", "eq", kind),
                ("status", "eq", "running"),
                ("stage", "in", list(stages)),
            ],
        )
        for row in running:
            task = self._by_run.get(row["id"])
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await db.update(
                "ai_runs",
                {"status": "failed", "error_message": STOPPED_MESSAGE, "finished_at": now_iso()},
                filters=[("id", "eq", row["id"]), ("status", "eq", "running")],
                columns="id",
            )

    async def wait_all(self) -> None:
        """Waits for every running job (used by tests)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def shutdown(self) -> None:
        """Stops every job when the server stops. Each is recorded as interrupted at once, with an exam it
        left generating or being checked saved as stopped, instead of reading as running until its
        heartbeat is stale: the professor can resume as soon as the server is back."""
        loop = asyncio.get_running_loop()
        jobs = [
            (run_id, task, *self._jobs[run_id])
            for run_id, task in list(self._by_run.items())
            if run_id in self._jobs and not task.done() and task.get_loop() is loop
        ]
        for _, task, _, _ in jobs:
            task.cancel()
        await asyncio.gather(*(task for _, task, _, _ in jobs), return_exceptions=True)
        for run_id, _, context, exam_id in jobs:
            try:
                await context.db.update(
                    "ai_runs",
                    {
                        "status": "failed",
                        "stage": "failed",
                        "error_message": INTERRUPTED_MESSAGE,
                        "finished_at": now_iso(),
                        "input_tokens": context.usage.input_tokens,
                        "output_tokens": context.usage.output_tokens,
                    },
                    filters=[("id", "eq", run_id), ("status", "eq", "running")],
                    columns="id",
                )
                if exam_id:
                    # Every job of this server has stopped: nothing is still generating or checking it.
                    await interrupt_exam(context.db, exam_id, generation=True, review=True)
            except Exception as error:  # the next read repairs it (settle_exam)
                logger.warning("Could not record the interruption of job %s: %s", run_id, type(error).__name__)

    @staticmethod
    def _admit(running: list[dict[str, Any]]) -> None:
        """Refuses a new job while the professor already has MAX_RUNNING_JOBS_PER_PROFESSOR running (over all
        their assessments). Counted from the database (`running`: every job of theirs it says is running), so it
        holds whichever server runs the jobs."""
        live = sum(1 for run in running if not is_stale(run))
        if live >= settings.max_running_jobs_per_professor:
            raise RateLimitedError(
                f"ProfPilot is already working on {live} things for you. Wait until one of them is done, then try again.",
                code="too_many_jobs",
            )

    async def _run(self, context: RunContext, work: Work, kind: str) -> None:
        try:
            await self._execute(context, work, kind)
        finally:
            # Only once the run is recorded as finished: until then the page still shows it as running.
            _drafts.pop(context.run_id, None)

    async def _execute(self, context: RunContext, work: Work, kind: str) -> None:
        beat = asyncio.create_task(self._beat(context))
        try:
            await work(context)
        except AuthenticationError:
            # The professor's session expired mid-job; nothing can be written any
            # more. The missing heartbeat reports it as interrupted.
            logger.warning("%s job %s: session expired", kind, context.run_id)
            return
        except AppError as error:
            await self._finish(context, "failed", error.message)
            return
        except Exception as error:  # never leak internals; log the type only
            logger.error("%s job %s failed: %s", kind, context.run_id, type(error).__name__)
            await self._finish(context, "failed", "Something went wrong. Please try again.")
            return
        finally:
            beat.cancel()
        await self._finish(context, "succeeded", None)

    async def _beat(self, context: RunContext) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            try:
                await context.heartbeat()
            except AuthenticationError:
                # The session expired: nothing more can be written, and the job's next write fails too.
                return
            except Exception as error:
                # A passing database problem mustn't make a live job look interrupted: try again next beat.
                logger.warning("Heartbeat of job %s failed: %s", context.run_id, type(error).__name__)

    async def _finish(self, context: RunContext, status: str, message: str | None) -> None:
        usage = context.usage
        cost = usage.estimated_cost()
        # What the job cost, for budgets and to see the prompt cache working (sizes only, never content).
        logger.info(
            "Job %s %s: %d in (%d cached, %d cache writes) / %d out (%d reasoning) tokens, %s",
            context.run_id,
            status,
            usage.input_tokens,
            usage.cached_input_tokens,
            usage.cache_write_tokens,
            usage.output_tokens,
            usage.reasoning_tokens,
            f"~${cost:.3f}" if cost is not None else "cost unknown",
        )
        try:
            await context.db.update(
                "ai_runs",
                {
                    "status": status,
                    "stage": "done" if status == "succeeded" else "failed",
                    "error_message": message,
                    "finished_at": now_iso(),
                    "heartbeat_at": now_iso(),
                    "input_tokens": context.usage.input_tokens,
                    "output_tokens": context.usage.output_tokens,
                },
                filters=[("id", "eq", context.run_id)],
                columns="id",
            )
        except Exception as error:
            logger.warning("Could not record the end of job %s: %s", context.run_id, type(error).__name__)


job_runner = JobRunner()
