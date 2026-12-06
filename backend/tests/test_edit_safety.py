"""A slow change never overwrites a newer edit or an approval (F03), and the quality check's verdict and the
"final" mark stop vouching for an exam that changed after them (F04)."""

from tests.helpers import auth, wait_for_run
from tests.test_revisions import ready_exam, version_a


def _row(supabase, question_id: str) -> dict:
    return next(row for row in supabase.tables["exam_questions"] if row["id"] == question_id)


def _exam(api, exam_id: str) -> dict:
    return api.get(f"/api/exams/{exam_id}", headers=auth()).json()


def _meanwhile(ai, purpose: str, change) -> None:
    """While the AI is answering `purpose`, something else changes (another tab, a voice command...)."""
    original = ai.handlers[purpose]

    def handler(call):
        change()
        return original(call)

    ai.on(purpose, handler)


# -- F03: a change applies only to the question as it was read ---------------------------------------


def test_an_ai_revision_never_overwrites_an_approval_made_while_it_ran(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a)
    question = version_a(exam)[0]

    def approve():
        _row(supabase, question["id"]).update({"status": "approved", "updated_at": "2099-01-01T00:00:00+00:00"})

    _meanwhile(ai, "revise_question", approve)
    response = api.post(f"/api/questions/{question['id']}/revision", json={"preset": "clearer"}, headers=auth())
    assert response.status_code == 409 and response.json()["error"]["code"] == "question_changed"
    row = _row(supabase, question["id"])
    assert row["status"] == "approved" and row["prompt"] == question["prompt"]
    # No revision is left behind for a change that didn't happen.
    assert api.get(f"/api/questions/{question['id']}/revisions", headers=auth()).json() == []


def test_an_ai_revision_never_overwrites_an_edit_made_while_it_ran(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a)
    question = version_a(exam)[1]

    def edit():
        _row(supabase, question["id"]).update({"prompt": "The professor's wording.", "updated_at": "2099-01-01T00:00:00+00:00"})

    _meanwhile(ai, "revise_question", edit)
    response = api.post(f"/api/questions/{question['id']}/revision", json={"preset": "clearer"}, headers=auth())
    assert response.status_code == 409 and response.json()["error"]["code"] == "question_changed"
    assert _row(supabase, question["id"])["prompt"] == "The professor's wording."


def test_ordinary_changes_still_work_and_keep_their_history(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a)
    question = version_a(exam)[2]
    edited = api.patch(f"/api/questions/{question['id']}", json={"prompt": question["prompt"] + " (edited)"}, headers=auth())
    assert edited.status_code == 200, edited.text
    revisions = api.get(f"/api/questions/{question['id']}/revisions", headers=auth()).json()
    restored = api.post(f"/api/questions/{question['id']}/revisions/{revisions[0]['id']}/restore", headers=auth())
    assert restored.status_code == 200 and restored.json()["question"]["prompt"] == question["prompt"]
    assert [r["source"] for r in api.get(f"/api/questions/{question['id']}/revisions", headers=auth()).json()] == [
        "restore",
        "manual_edit",
    ]


# -- F04: the check and the "final" mark describe the exam as it was ---------------------------------------


def _review(api, exam_id: str) -> dict:
    started = api.post(f"/api/exams/{exam_id}/review", headers=auth())
    assert started.status_code == 202, started.text
    assert wait_for_run(api, started.json()["run"]["id"])["status"] == "succeeded"
    return _exam(api, exam_id)


def test_editing_a_checked_and_final_exam_marks_both_out_of_date(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a)
    checked = _review(api, exam["id"])
    assert checked["reviewStatus"] in ("passed", "needs_attention")
    assert api.post(f"/api/exams/{exam['id']}/finalization", headers=auth()).status_code == 200
    assert _exam(api, exam["id"])["finalizedAt"]

    question = version_a(checked)[0]
    api.patch(f"/api/questions/{question['id']}", json={"prompt": question["prompt"] + " (edited)"}, headers=auth())
    after = _exam(api, exam["id"])
    assert after["reviewStatus"] == "not_run" and after["finalizedAt"] is None
    # The report stays, to read; it is shown as out of date.
    assert after["review"] == checked["review"] and after["reviewedAt"] == checked["reviewedAt"]


def test_approving_or_reading_doesnt_unmark_the_exam(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a)
    _review(api, exam["id"])
    api.post(f"/api/exams/{exam['id']}/finalization", headers=auth())
    question = version_a(_exam(api, exam["id"]))[0]
    api.put(f"/api/questions/{question['id']}/approval", json={"approved": True}, headers=auth())
    after = _exam(api, exam["id"])
    assert after["reviewStatus"] != "not_run" and after["finalizedAt"]


def test_deleting_reordering_and_new_keys_unmark_the_exam(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a)
    questions = version_a(exam)

    def finalized() -> None:
        api.post(f"/api/exams/{exam['id']}/finalization", headers=auth())
        assert _exam(api, exam["id"])["finalizedAt"]

    finalized()
    order = [q["id"] for q in reversed(questions)]
    reordered = api.put(
        f"/api/exams/{exam['id']}/versions/{exam['versions'][0]['id']}/order", json={"questionIds": order}, headers=auth()
    )
    assert reordered.status_code in (200, 204), reordered.text
    assert _exam(api, exam["id"])["finalizedAt"] is None

    finalized()
    assert api.delete(f"/api/questions/{questions[0]['id']}", headers=auth()).status_code in (200, 204)
    assert _exam(api, exam["id"])["finalizedAt"] is None

    finalized()
    assert api.post(f"/api/questions/{questions[1]['id']}/solution", headers=auth()).status_code == 200
    assert _exam(api, exam["id"])["finalizedAt"] is None


def test_a_change_during_the_check_keeps_its_report_but_not_its_verdict(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a)

    def professor_edits():
        # What an edit request does to the exam while the check is running (ExamStore.mark_content_changed).
        row = next(row for row in supabase.tables["exams"] if row["id"] == exam["id"])
        row.update({"review_status": "not_run", "finalized_at": None})

    _meanwhile(ai, "review_exam", professor_edits)
    after = _review(api, exam["id"])
    assert after["reviewStatus"] == "not_run"
    assert after["review"] is not None and after["reviewedAt"]
