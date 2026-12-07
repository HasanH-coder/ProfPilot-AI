"""One set of requirements (F06): an edited brief brings the structured spec in line before anything uses it, and
work on an existing exam follows the requirements that exam was written from."""

import asyncio

from app.services.assessment_context import AssessmentContextService
from app.services.prompt_interpreter import PromptInterpreterService
from tests.helpers import auth
from tests.test_question_plan import approved, make_plan
from tests.test_revisions import ready_exam, version_a

EDITED = (
    "Write a 90-minute midterm on gradient descent and regularization with exactly 7 questions, in plain wording, "
    "grounded in the uploaded lectures."
)


def _envelope(supabase, assessment_id: str) -> dict:
    return next(row for row in supabase.tables["exam_projects"] if row["id"] == assessment_id)["exam_spec"]


def _edit_brief(api, assessment_id: str, text: str = EDITED) -> None:
    edited = api.patch(f"/api/assessments/{assessment_id}/interpretation", json={"enhancedPrompt": text}, headers=auth())
    assert edited.status_code == 200, edited.text


def test_an_edited_brief_updates_the_spec_before_the_plan_is_made(api, supabase, db_a, ai):
    assessment_id = approved(api, supabase, db_a)
    _edit_brief(api, assessment_id)
    assert _envelope(supabase, assessment_id)["brief_edited_at"]  # the spec is flagged, not trusted yet

    make_plan(api, assessment_id)
    envelope = _envelope(supabase, assessment_id)
    assert "brief_edited_at" not in envelope and envelope["spec_updated_to_brief_at"]
    assert (envelope["spec"]["question_count_min"], envelope["spec"]["question_count_max"]) == (7, 7)
    # The planner was given the updated spec and the edited brief: one set of requirements.
    planned = ai.calls_for("plan_exam")[-1]["input"]
    assert EDITED in planned and '"question_count_max": 7' in planned
    # Done once: the next use doesn't ask again.
    make_plan(api, assessment_id)
    assert len(ai.calls_for("update_spec_to_brief")) == 1


def test_the_professors_settings_still_win_over_an_edited_brief(api, supabase, db_a):
    assessment_id = approved(api, supabase, db_a)  # duration 90 in the form
    _edit_brief(api, assessment_id, EDITED.replace("90-minute", "45-minute"))
    make_plan(api, assessment_id)
    assert _envelope(supabase, assessment_id)["spec"]["duration_minutes"] == 90


def test_an_unedited_brief_costs_nothing_extra(api, supabase, db_a, ai):
    make_plan(api, approved(api, supabase, db_a))
    assert not ai.calls_for("update_spec_to_brief")


def test_a_spec_isnt_overwritten_by_an_update_for_an_older_edit(api, supabase, db_a, ai):
    assessment_id = approved(api, supabase, db_a)
    _edit_brief(api, assessment_id)
    original = ai.handlers["update_spec_to_brief"]

    def edited_again_meanwhile(call):
        row = next(row for row in supabase.tables["exam_projects"] if row["id"] == assessment_id)
        row["exam_spec"] = {**row["exam_spec"], "brief_edited_at": "2099-01-01T00:00:00+00:00"}
        return original(call)

    ai.on("update_spec_to_brief", edited_again_meanwhile)

    async def update() -> None:
        record = await AssessmentContextService(db_a).get_assessment(assessment_id)
        await PromptInterpreterService(db_a, ai).update_spec_to_brief(record)

    asyncio.run(update())
    envelope = _envelope(supabase, assessment_id)
    assert envelope["brief_edited_at"] == "2099-01-01T00:00:00+00:00"  # still waiting for its own update
    assert envelope["spec"]["question_count_max"] != 7


def test_an_existing_exam_keeps_the_requirements_it_was_written_from(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a, keys=False)
    snapshot = next(row for row in supabase.tables["exams"] if row["id"] == exam["id"])
    written_from = snapshot["enhanced_prompt_snapshot"]
    _edit_brief(api, snapshot["exam_project_id"])

    question = version_a(exam)[0]
    revised = api.post(f"/api/questions/{question['id']}/revision", json={"preset": "clearer"}, headers=auth())
    assert revised.status_code == 200, revised.text
    keyed = api.post(f"/api/questions/{question['id']}/solution", headers=auth())
    assert keyed.status_code == 200, keyed.text

    for purpose in ("revise_question", "write_answer_keys"):
        text = ai.calls_for(purpose)[-1]["instructions"] + ai.calls_for(purpose)[-1]["input"]
        assert written_from in text and EDITED not in text, purpose
    # Nothing about the exam asked for the assessment's edited brief to be turned into a spec.
    assert not ai.calls_for("update_spec_to_brief")
