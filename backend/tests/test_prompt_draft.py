"""The improved prompt is shown while the interpretation is still writing it (before the spec that follows)."""

import asyncio

from app.services import jobs
from app.services.prompt_interpreter import partial_prompt
from tests.helpers import auth, wait_for_run
from tests.seed import seed_assessment, seed_document


def run(coroutine):
    return asyncio.run(coroutine)


def test_partial_prompt_reads_the_prompt_from_a_half_written_reply():
    opening = '{"enhanced_prompt":"'
    assert partial_prompt("") is None
    assert partial_prompt('{"enhanced_pro') is None
    assert partial_prompt(opening) == ("", False)
    assert partial_prompt(opening + "Write a 90-minute") == ("Write a 90-minute", False)
    assert partial_prompt(opening + 'Line one\\nLine \\"two\\" caf\\u00e9') == ('Line one\nLine "two" café', False)
    # An escape cut off at the end waits for the rest of it.
    assert partial_prompt(opening + "Ends here\\") == ("Ends here", False)
    assert partial_prompt(opening + "Ends here\\u00") == ("Ends here", False)
    assert partial_prompt(opening + 'Done.","exam_spec":{"assessment_title"') == ("Done.", True)
    assert partial_prompt('{ "enhanced_prompt" : "Spaced."') == ("Spaced.", True)


def test_the_prompt_is_shown_with_the_progress_while_it_is_written(api, supabase, db_a, ai):
    assessment = run(seed_assessment(db_a, professor_prompt="A midterm on optimisation."))
    run(seed_document(supabase, db_a, assessment["id"]))
    seen: list[str] = []

    async def pause(purpose: str, _text: str) -> None:
        if purpose == "interpret_assessment":
            seen.extend(jobs._drafts.values())

    ai.stream_chunk = 40
    ai.stream_pause = pause
    started = api.post(f"/api/assessments/{assessment['id']}/interpretation", headers=auth())
    run_id = started.json()["run"]["id"]
    finished = wait_for_run(api, run_id)
    assert finished["status"] == "succeeded"

    prompt = api.get(f"/api/assessments/{assessment['id']}/interpretation", headers=auth()).json()["enhancedPrompt"]
    # The prompt grew on the page as it was written, and ended as the prompt that was saved.
    assert len(seen) > 2 and all(prompt.startswith(draft) for draft in seen)
    assert seen[-1] == prompt
    # Once the job ends, the run shows no draft: the saved prompt is what the page reads.
    assert run_id not in jobs._drafts
    assert api.get(f"/api/runs/{run_id}", headers=auth()).json()["draft"] is None


def test_a_running_job_reports_its_draft():
    now = jobs.now_iso()
    row = {"id": "run-1", "exam_project_id": "a-1", "kind": "interpretation", "status": "running",
           "started_at": now, "heartbeat_at": now}  # fmt: skip
    jobs._drafts["run-1"] = "Write a midterm"
    try:
        assert jobs.public_run(row)["draft"] == "Write a midterm"
        assert jobs.public_run({**row, "status": "succeeded"})["draft"] is None
    finally:
        jobs._drafts.pop("run-1", None)
