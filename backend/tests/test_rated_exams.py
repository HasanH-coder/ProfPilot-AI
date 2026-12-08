"""Rated exams: a professor's previous exams, rated by how many students got each question right."""

import asyncio

from app.schemas.ai import ExtractedExam, ExtractedQuestion
from app.services.assessment_context import AssessmentContextService
from app.services.rated_exams import RatedExamService
from tests.helpers import auth
from tests.seed import seed_assessment, seed_course


def run(coroutine):
    return asyncio.run(coroutine)


QUESTIONS = [
    ExtractedQuestion(label="1", prompt="Define overfitting.", type="short_answer", marks=5, topic="Generalisation", choices=[]),
    ExtractedQuestion(
        label="2", prompt="Derive the gradient of the squared loss.", type="problem", marks=10, topic="Regression", choices=[]
    ),
    ExtractedQuestion(
        label="3",
        prompt="Which is a regulariser? A) L2 B) ReLU",
        type="mcq",
        marks=2,
        topic="Regularisation",
        choices=["A)", "B)"],
    ),
]


def seed_previous_exam(db, course_id: str, *, name: str = "Midterm 2025.pdf", status: str = "ready") -> dict:
    document = run(
        db.insert(
            "documents",
            {
                "course_id": course_id,
                "exam_project_id": None,
                "category": "previous_exam",
                "original_name": name,
                "storage_path": f"{db.professor_id}/{course_id}/sources/{name}",
                "mime_type": "application/pdf",
                "size_bytes": 10,
                "processing_status": status,
            },
        )
    )[0]
    run(
        db.insert(
            "document_chunks",
            {"document_id": document["id"], "chunk_index": 0, "content": "1. Define overfitting.", "embedding": None},
        )
    )
    return document


def listing(ai, questions=QUESTIONS, title="Midterm, Spring 2025"):
    ai.on("list_previous_exam_questions", lambda call: ExtractedExam(title=title, questions=list(questions)))


def create(api, document_id: str, token: str = "token-a"):
    return api.post("/api/rated-exams", json={"documentId": document_id}, headers=auth(token))


def test_a_saved_previous_exam_is_listed_for_rating_once(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    listing(ai)

    first = create(api, document["id"])
    assert first.status_code == 201
    exam = first.json()
    assert exam["title"] == "Midterm, Spring 2025"
    assert [q["label"] for q in exam["questions"]] == ["1", "2", "3"]
    assert exam["unratedCount"] == 3 and exam["ratedCount"] == 0

    # Opening it again gives the same list and costs no second AI call.
    second = create(api, document["id"]).json()
    assert second["id"] == exam["id"]
    assert len(ai.calls_for("list_previous_exam_questions")) == 1


def test_a_saved_question_keeps_the_full_text_and_line_breaks_for_preview(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    prompt = "Read the scenario: " + "Consider the evidence in the table. " * 50 + "\n\nA) First\nB) Second"
    listing(ai, [QUESTIONS[2].model_copy(update={"prompt": prompt})])

    response = create(api, document["id"])

    assert response.status_code == 201
    assert response.json()["questions"][0]["prompt"] == prompt


def test_the_share_of_students_decides_the_level(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    listing(ai)
    exam = create(api, document["id"]).json()
    q1, q2, q3 = (q["id"] for q in exam["questions"])

    saved = api.put(
        f"/api/rated-exams/{exam['id']}/ratings",
        json={
            "ratings": [
                {"questionId": q1, "percentCorrect": 82},
                {"questionId": q2, "percentCorrect": 20},
                {"questionId": q3, "difficulty": "medium"},
            ]
        },
        headers=auth(),
    )
    assert saved.status_code == 200
    by_label = {q["label"]: q for q in saved.json()["questions"]}
    assert (by_label["1"]["difficulty"], by_label["1"]["basis"]) == ("easy", "measured")
    assert (by_label["2"]["difficulty"], by_label["2"]["basis"]) == ("hard", "measured")
    assert (by_label["3"]["difficulty"], by_label["3"]["basis"], by_label["3"]["percentCorrect"]) == ("medium", "rated", None)
    assert saved.json()["ratedCount"] == 3

    # Leaving both empty takes a rating back.
    cleared = api.put(f"/api/rated-exams/{exam['id']}/ratings", json={"ratings": [{"questionId": q1}]}, headers=auth())
    assert cleared.json()["ratedCount"] == 2
    summary = api.get(f"/api/courses/{course['id']}/rated-exams/summary", headers=auth()).json()
    assert summary["questions"] == 2 and summary["hard"] == 1 and summary["medium"] == 1 and summary["easy"] == 0


def test_a_share_outside_zero_to_hundred_is_refused(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    listing(ai)
    exam = create(api, document["id"]).json()
    bad = api.put(
        f"/api/rated-exams/{exam['id']}/ratings",
        json={"ratings": [{"questionId": exam["questions"][0]["id"], "percentCorrect": 140}]},
        headers=auth(),
    )
    assert bad.status_code == 422


def test_another_professor_cannot_read_or_rate_it(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    listing(ai)
    exam = create(api, document["id"]).json()
    assert api.get(f"/api/rated-exams/{exam['id']}", headers=auth("token-b")).status_code == 404
    assert api.put(f"/api/rated-exams/{exam['id']}/ratings", json={"ratings": []}, headers=auth("token-b")).status_code == 404
    assert create(api, document["id"], "token-b").status_code == 404


def test_a_file_still_being_read_waits(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"], status="processing")
    listing(ai)
    response = create(api, document["id"])
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "document_not_ready"


def test_the_ai_is_shown_only_what_students_really_did(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    listing(ai)
    exam = create(api, document["id"]).json()
    q1, q2, _ = (q["id"] for q in exam["questions"])
    api.put(
        f"/api/rated-exams/{exam['id']}/ratings",
        json={"ratings": [{"questionId": q1, "percentCorrect": 90}, {"questionId": q2, "percentCorrect": 10}]},
        headers=auth(),
    )
    calibration = run(RatedExamService(db_a).calibration_for_course(course["id"]))
    assert calibration is not None
    assert calibration.counts == {"easy": 1, "medium": 0, "hard": 1}
    assert calibration.examples["hard"][0].prompt.startswith("Derive the gradient")


def test_predicted_levels_are_never_evidence_until_the_professor_confirms_them(api, db_a):
    course = run(seed_course(db_a))
    assessment = run(seed_assessment(db_a, course_id=course["id"]))
    exam = run(
        db_a.insert(
            "rated_exams",
            {
                "course_id": course["id"],
                "origin": "generated",
                "exam_project_id": assessment["id"],
                "title": "Written by ProfPilot",
            },
        )
    )[0]
    run(
        db_a.insert(
            "rated_questions",
            [
                {
                    "rated_exam_id": exam["id"],
                    "position": 1,
                    "label": "1",
                    "prompt": "Q",
                    "difficulty": "hard",
                    "basis": "predicted",
                },
                {
                    "rated_exam_id": exam["id"],
                    "position": 2,
                    "label": "2",
                    "prompt": "Q",
                    "difficulty": "easy",
                    "basis": "predicted",
                },
            ],
        )
    )
    service = RatedExamService(db_a)
    assert run(service.calibration_for_course(course["id"])) is None
    summary = run(service.summary_for_course(course["id"]))
    assert summary["questions"] == 0 and summary["predicted"] == 2

    # The professor confirms the level ProfPilot expected for question 1: from then on it counts as their rating.
    questions = run(service.get(exam["id"]))["questions"]
    confirmed = api.put(
        f"/api/rated-exams/{exam['id']}/ratings",
        json={"ratings": [{"questionId": questions[0]["id"], "difficulty": "hard"}]},
        headers=auth(),
    ).json()
    assert (confirmed["questions"][0]["difficulty"], confirmed["questions"][0]["basis"]) == ("hard", "rated")
    assert confirmed["ratedCount"] == 1 and confirmed["predictedCount"] == 1
    summary = run(service.summary_for_course(course["id"]))
    assert summary["questions"] == 1 and summary["hard"] == 1 and summary["predicted"] == 1


def test_an_assessment_reads_the_rated_exams_instead_of_its_own_uploads(api, ai, db_a):
    course = run(seed_course(db_a))
    assessment = run(seed_assessment(db_a, course_id=course["id"]))
    own = run(
        db_a.insert(
            "documents",
            {
                "exam_project_id": assessment["id"],
                "category": "previous_exam",
                "original_name": "uploaded here.pdf",
                "storage_path": f"{db_a.professor_id}/{assessment['id']}/previous_exam/a.pdf",
                "mime_type": "application/pdf",
            },
        )
    )[0]
    saved = seed_previous_exam(db_a, course["id"])
    listing(ai)
    exam = create(api, saved["id"]).json()
    context = AssessmentContextService(db_a)

    # Nothing rated yet: the assessment's own upload is what it has.
    assert {d.id for d in run(context.list_documents(assessment["id"]))} == {own["id"]}

    api.put(
        f"/api/rated-exams/{exam['id']}/ratings",
        json={"ratings": [{"questionId": exam["questions"][0]["id"], "percentCorrect": 60}]},
        headers=auth(),
    )
    assert {d.id for d in run(context.list_documents(assessment["id"]))} == {saved["id"]}

    # Unticked: the saved exams are disregarded and the assessment's own upload is used again.
    run(db_a.update("exam_projects", {"use_rated_exams": False}, filters=[("id", "eq", assessment["id"])]))
    assert {d.id for d in run(context.list_documents(assessment["id"]))} == {own["id"]}
    record = run(context.get_assessment(assessment["id"]))
    assert run(RatedExamService(db_a).calibration_for_assessment(record)) is None


def test_the_professor_can_change_the_level_a_percentage_suggests(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    listing(ai)
    exam = create(api, document["id"]).json()
    question = exam["questions"][0]["id"]
    saved = api.put(
        f"/api/rated-exams/{exam['id']}/ratings",
        json={"ratings": [{"questionId": question, "percentCorrect": 20, "difficulty": "medium"}]},
        headers=auth(),
    ).json()
    first = saved["questions"][0]
    assert (first["percentCorrect"], first["difficulty"], first["basis"]) == (20.0, "medium", "rated")


def test_two_professors_teaching_the_same_course_never_share_ratings(api, ai, db_a, db_b):
    # Each professor has their own course row, even with the same code and name.
    course_a = run(seed_course(db_a, code="CMPS 297U"))
    course_b = run(seed_course(db_b, code="CMPS 297U"))
    document = seed_previous_exam(db_a, course_a["id"])
    listing(ai)
    exam = create(api, document["id"]).json()
    api.put(
        f"/api/rated-exams/{exam['id']}/ratings",
        json={"ratings": [{"questionId": exam["questions"][0]["id"], "percentCorrect": 10}]},
        headers=auth(),
    )

    # Professor B sees nothing of A's, in their own course or by asking for A's.
    assert api.get(f"/api/courses/{course_b['id']}/rated-exams", headers=auth("token-b")).json() == []
    assert api.get(f"/api/courses/{course_a['id']}/rated-exams", headers=auth("token-b")).json() == []
    summary_b = api.get(f"/api/courses/{course_b['id']}/rated-exams/summary", headers=auth("token-b")).json()
    assert summary_b["questions"] == 0
    assert run(RatedExamService(db_b).calibration_for_course(course_b["id"])) is None

    # B's assessment in their own course is written without A's exams or ratings.
    assessment_b = run(seed_assessment(db_b, course_id=course_b["id"]))
    assert run(AssessmentContextService(db_b).list_documents(assessment_b["id"])) == []
    record_b = run(AssessmentContextService(db_b).get_assessment(assessment_b["id"]))
    assert run(RatedExamService(db_b).calibration_for_assessment(record_b)) is None


def _q(label: str, prompt: str) -> ExtractedQuestion:
    return ExtractedQuestion(label=label, prompt=prompt, type="short_answer", marks=None, topic="t", choices=[])


def test_a_short_exam_is_read_in_one_part():
    from app.services.rated_exams import split_exam_text

    assert split_exam_text("1. Define overfitting.") == ["1. Define overfitting."]


def test_a_long_exam_is_read_whole_in_overlapping_parts():
    from app.services.rated_exams import _PART_OVERLAP, _READ_BUDGET, split_exam_text

    text = "\n".join(f"{n}. Question number {n} asks something about the course material." for n in range(1, 4000))
    parts = split_exam_text(text)
    assert len(parts) > 1 and all(len(part) <= _READ_BUDGET for part in parts)
    # Nothing is lost: each part starts _PART_OVERLAP characters before the previous one ended, and the
    # last reaches the end.
    assert text.startswith(parts[0]) and text.endswith(parts[-1])
    end = len(parts[0])
    for part in parts[1:]:
        start = end - _PART_OVERLAP
        assert text[start : start + len(part)] == part
        end = start + len(part)
    assert end == len(text)


def test_a_question_listed_on_both_sides_of_a_seam_is_kept_once_and_whole():
    from app.services.rated_exams import join_parts

    first = [_q("1", "Define overfitting."), _q("2", "Derive the gradient of the squared")]
    second = [_q("2", "Derive the gradient of the squared loss for linear regression."), _q("3", "Name a regulariser.")]
    joined = join_parts([first, second])
    assert [q.label for q in joined] == ["1", "2", "3"]
    assert joined[1].prompt.endswith("linear regression.")


def test_a_new_section_restarting_its_numbers_is_not_mistaken_for_a_repeat():
    from app.services.rated_exams import join_parts

    joined = join_parts([[_q("1", "Define overfitting.")], [_q("1", "Compute the entropy of a fair coin.")]])
    assert [q.prompt for q in joined] == ["Define overfitting.", "Compute the entropy of a fair coin."]


def test_every_question_of_a_long_previous_exam_is_listed(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"], name="Final 2024.pdf")
    run(
        db_a.insert(
            "document_chunks",
            {"document_id": document["id"], "chunk_index": 1, "content": "x " * 70_000, "embedding": None},
        )
    )

    def by_part(call):
        if "part 1 of" in call["input"]:
            return ExtractedExam(title="Final, 2024", questions=[_q("1", "Define overfitting."), _q("2", "Derive the")])
        return ExtractedExam(title=None, questions=[_q("2", "Derive the gradient."), _q("3", "Name a regulariser.")])

    ai.on("list_previous_exam_questions", by_part)
    exam = create(api, document["id"]).json()
    assert len(ai.calls_for("list_previous_exam_questions")) >= 2
    assert exam["title"] == "Final, 2024"
    assert [(q["label"], q["prompt"]) for q in exam["questions"]] == [
        ("1", "Define overfitting."),
        ("2", "Derive the gradient."),
        ("3", "Name a regulariser."),
    ]


# -- How many students picked each choice -------------------------------------------------------------------------


def _save(api, exam_id: str, *ratings: dict):
    return api.put(f"/api/rated-exams/{exam_id}/ratings", json={"ratings": list(ratings)}, headers=auth())


def test_the_choices_of_a_previous_exams_question_are_its_printed_letters(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    unlisted = ExtractedQuestion(label="4", prompt="Pick one. a) x b) y c) z", type="mcq", marks=1, topic="t", choices=[])
    listing(ai, [*QUESTIONS, unlisted])
    exam = create(api, document["id"]).json()
    by_label = {q["label"]: q for q in exam["questions"]}
    assert [c["id"] for c in by_label["3"]["choices"]] == ["A", "B"]
    assert by_label["3"]["choices"][0] == {"id": "A", "text": None, "correct": None, "error": None}
    # A multiple-choice question whose letters weren't read offers A to E; any other question has no choices.
    assert [c["id"] for c in by_label["4"]["choices"]] == ["A", "B", "C", "D", "E"]
    assert by_label["1"]["choices"] is None and by_label["1"]["choiceCounts"] is None


def test_counts_per_choice_are_saved_kept_and_cleared(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    listing(ai)
    exam = create(api, document["id"]).json()
    mcq = exam["questions"][2]["id"]

    saved = _save(api, exam["id"], {"questionId": mcq, "percentCorrect": 95, "choiceCounts": {"b": 2, "A": 38}})
    assert saved.status_code == 200
    question = saved.json()["questions"][2]
    # By choice id, in the choices' order, whole numbers kept whole.
    assert question["choiceCounts"] == {"A": 38, "B": 2}
    assert list(question["choiceCounts"]) == ["A", "B"]

    # A rating that leaves the counts out keeps them; null clears them, as do only zeros.
    kept = _save(api, exam["id"], {"questionId": mcq, "percentCorrect": 90}).json()["questions"][2]
    assert kept["choiceCounts"] == {"A": 38, "B": 2} and kept["percentCorrect"] == 90
    zeros = _save(api, exam["id"], {"questionId": mcq, "choiceCounts": {"A": 0, "B": 0}}).json()["questions"][2]
    assert zeros["choiceCounts"] is None
    _save(api, exam["id"], {"questionId": mcq, "choiceCounts": {"A": 60.5, "B": 39.5}})
    cleared = _save(api, exam["id"], {"questionId": mcq, "choiceCounts": None}).json()["questions"][2]
    assert cleared["choiceCounts"] is None


def test_counts_must_fit_the_question(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    listing(ai)
    exam = create(api, document["id"]).json()
    short, _, mcq = (q["id"] for q in exam["questions"])

    no_such_choice = _save(api, exam["id"], {"questionId": mcq, "choiceCounts": {"A": 3, "C": 1}})
    assert no_such_choice.status_code == 422 and "has no choice C" in no_such_choice.json()["error"]["message"]
    not_mcq = _save(api, exam["id"], {"questionId": short, "choiceCounts": {"A": 3}})
    assert not_mcq.status_code == 422 and "isn't multiple choice" in not_mcq.json()["error"]["message"]
    assert _save(api, exam["id"], {"questionId": mcq, "choiceCounts": {"A": -1}}).status_code == 422
    # Nothing was written by a refused save.
    assert all(q["choiceCounts"] is None for q in api.get(f"/api/rated-exams/{exam['id']}", headers=auth()).json()["questions"])


def test_an_exam_profpilot_wrote_shows_each_wrong_choices_error_beside_its_count(api, supabase, db_a, ai):
    from app.services.rated_exams import RatedExamService
    from tests.test_revisions import ready_exam, write_all_keys
    from tests.test_workflow import A_SETTINGS

    def generated():
        exams = api.get(f"/api/courses/{course['id']}/rated-exams", headers=auth()).json()
        return next(e for e in exams if e["origin"] == "generated")

    course = run(seed_course(db_a))
    # Written without keys, so each wrong choice's writer names the error behind it; then keyed, and recorded again
    # (nothing entered yet, so the record follows the exam).
    exam = ready_exam(api, supabase, db_a, keys=False, **{**A_SETTINGS, "course_id": course["id"]})
    write_all_keys(api, exam["id"])
    run(RatedExamService(db_a).sync_generated(generated()["assessmentId"]))
    rated = generated()
    mcq = next(q for q in rated["questions"] if q["questionType"] == "mcq")
    choices = mcq["choices"]
    # The choice its writer meant as correct, and the error named behind every other one.
    assert sum(1 for c in choices if c["correct"]) == 1
    assert all(c["text"] for c in choices)
    assert all(c["error"] and not c["correct"] for c in choices if not c["correct"])
    assert all(c["error"] is None for c in choices if c["correct"])

    counts = {c["id"]: 1 if not c["correct"] else 40 for c in choices}
    saved = _save(api, rated["id"], {"questionId": mcq["id"], "choiceCounts": counts})
    assert saved.status_code == 200

    # Counts are the professor's work: writing the exam's record again leaves them as entered.
    run(RatedExamService(db_a).sync_generated(rated["assessmentId"]))
    again = api.get(f"/api/rated-exams/{rated['id']}", headers=auth()).json()
    assert next(q for q in again["questions"] if q["id"] == mcq["id"])["choiceCounts"] == counts


def test_choice_labels_and_the_key_of_a_written_question():
    from app.domain.choice_counts import choice_label, generated_choices, listed_choices

    assert [choice_label(label) for label in ["(b)", "b)", "B.", " c: "]] == ["B", "B", "B", "C"]
    assert listed_choices(["a)", "A.", "b)", ""]) == [{"id": "A"}, {"id": "B"}]
    assert listed_choices([]) is None
    question = {
        "type": "mcq",
        "choices": [{"id": "A", "text": "0.5"}, {"id": "B", "text": "0.73"}],
        "correct_choice": "B",
        "intended_answer": "0.5",
        "choice_errors": {"0.5": "Forgot to apply the sigmoid", "0.73": "unused"},
    }
    # The written key wins over the intended answer; the key carries no error.
    assert generated_choices(question) == [
        {"id": "A", "text": "0.5", "correct": False, "error": "Forgot to apply the sigmoid"},
        {"id": "B", "text": "0.73", "correct": True, "error": None},
    ]
    assert generated_choices({**question, "type": "short_answer"}) is None
