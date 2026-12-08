"""What easy, medium and hard mean in a course: written by ProfPilot, editable by the professor, and followed
wherever ProfPilot chooses a level."""

from app.schemas.ai import LevelDefinitions, LevelSuggestion, LevelSuggestions
from tests.helpers import auth
from tests.seed import seed_assessment, seed_course, seed_document
from tests.test_rated_exams import create, listing, run, seed_previous_exam
from tests.test_workflow import generate, interpret_and_approve

WORDS = {
    "easy": "Recall of one definition or a single direct step.",
    "medium": "Applying one method to a familiar setting with a few steps.",
    "hard": "Combining several ideas, or a setting students haven't seen.",
}


def path(course_id: str) -> str:
    return f"/api/courses/{course_id}/level-definitions"


def writing(ai, **words: str):
    ai.on("define_levels", lambda call: LevelDefinitions(**{**WORDS, **words}))


def suggesting(ai, *levels: str):
    ai.on(
        "suggest_levels",
        lambda call: LevelSuggestions(
            suggestions=[LevelSuggestion(number=n, difficulty=level) for n, level in enumerate(levels, start=1)]
        ),
    )


def save(api, course_id: str, token: str = "token-a", **words: str):
    return api.put(path(course_id), json={**WORDS, **words}, headers=auth(token))


def seed_material(db, course_id: str) -> None:
    run(
        db.insert(
            "documents",
            {
                "course_id": course_id,
                "exam_project_id": None,
                "category": "course_material",
                "original_name": "Lecture 3.pdf",
                "storage_path": f"{db.professor_id}/{course_id}/sources/lecture-3.pdf",
                "mime_type": "application/pdf",
                "processing_status": "ready",
                "summary": {
                    "title": "Bias and variance",
                    "summary": "The bias-variance trade-off.",
                    "topics": ["bias", "variance"],
                },
            },
        )
    )


def test_a_course_starts_with_no_definitions(api, db_a):
    course = run(seed_course(db_a))

    response = api.get(path(course["id"]), headers=auth())

    assert response.status_code == 200
    assert response.json() is None


def test_without_ratings_profpilot_writes_them_from_the_course_material(api, ai, db_a):
    course = run(seed_course(db_a))
    seed_material(db_a, course["id"])
    writing(ai)

    response = api.post(f"{path(course['id'])}/draft", headers=auth())

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["source"], body["writtenFrom"]) == ("ai", "material")
    assert body["easy"] == WORDS["easy"]
    sent = ai.calls_for("define_levels")[0]["input"]
    assert "CMPS 297U Machine Learning" in sent
    assert "Bias and variance: The bias-variance trade-off. Topics: bias, variance." in sent
    assert api.get(path(course["id"]), headers=auth()).json() == body


def test_with_ratings_profpilot_writes_them_from_the_ratings(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    listing(ai)
    exam = create(api, document["id"]).json()
    api.put(
        f"/api/rated-exams/{exam['id']}/ratings",
        json={"ratings": [{"questionId": exam["questions"][1]["id"], "percentCorrect": 15}]},
        headers=auth(),
    )
    writing(ai)

    body = api.post(f"{path(course['id'])}/draft", headers=auth()).json()

    assert body["writtenFrom"] == "ratings"
    assert "Derive the gradient of the squared loss." in ai.calls_for("define_levels")[0]["input"]


def test_a_definition_too_long_is_asked_for_again(api, ai, db_a):
    course = run(seed_course(db_a))
    long = " ".join(["word"] * 120)
    ai.on("define_levels", lambda call: [LevelDefinitions(**{**WORDS, "hard": long}), LevelDefinitions(**WORDS)])

    body = api.post(f"{path(course['id'])}/draft", headers=auth()).json()

    assert body["hard"] == WORDS["hard"]
    assert "too long" in " ".join(ai.calls_for("define_levels")[0]["problems"][0])


def test_the_professors_own_words_are_saved_as_theirs(api, ai, db_a):
    course = run(seed_course(db_a))
    writing(ai)
    api.post(f"{path(course['id'])}/draft", headers=auth())

    response = save(api, course["id"], hard="A proof   the students\nhaven't seen.")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "professor"
    assert body["hard"] == "A proof the students haven't seen."
    assert len(run(db_a.select("course_level_definitions"))) == 1


def test_a_blank_definition_is_refused(api, db_a):
    course = run(seed_course(db_a))

    assert save(api, course["id"], medium="   ").status_code == 422
    assert save(api, course["id"], easy="").status_code == 422
    assert api.get(path(course["id"]), headers=auth()).json() is None


def test_another_professor_cannot_read_or_change_them(api, ai, db_a):
    course = run(seed_course(db_a))
    save(api, course["id"])
    writing(ai)

    assert api.get(path(course["id"]), headers=auth("token-b")).status_code == 404
    assert save(api, course["id"], "token-b").status_code == 404
    assert api.post(f"{path(course['id'])}/draft", headers=auth("token-b")).status_code == 404
    assert api.post(f"{path(course['id'])}/rerate", headers=auth("token-b")).status_code == 404
    assert ai.calls_for("define_levels") == []


def test_suggestions_follow_the_definitions(api, ai, db_a):
    course = run(seed_course(db_a))
    save(api, course["id"])
    document = seed_previous_exam(db_a, course["id"])
    listing(ai)
    exam = create(api, document["id"]).json()
    suggesting(ai, "easy", "hard", "medium")

    api.post(f"/api/rated-exams/{exam['id']}/suggestions", headers=auth())

    sent = ai.calls_for("suggest_levels")[0]["input"]
    assert "WHAT THE LEVELS MEAN IN THIS COURSE" in sent
    assert f"HARD: {WORDS['hard']}" in sent
    assert sent.index("WHAT THE LEVELS MEAN") < sent.index("THE QUESTIONS TO SUGGEST A LEVEL FOR")


def test_rating_again_changes_only_profpilots_suggestions(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    listing(ai)
    exam = create(api, document["id"]).json()
    suggesting(ai, "easy", "easy", "easy")
    api.post(f"/api/rated-exams/{exam['id']}/suggestions", headers=auth())
    api.put(
        f"/api/rated-exams/{exam['id']}/ratings",
        json={"ratings": [{"questionId": exam["questions"][0]["id"], "difficulty": "medium"}]},
        headers=auth(),
    )
    save(api, course["id"], easy="Only a definition, word for word from the slides.")
    suggesting(ai, "hard", "hard")

    response = api.post(f"{path(course['id'])}/rerate", headers=auth())

    assert response.status_code == 200, response.text
    [body] = response.json()
    assert [(q["difficulty"], q["basis"]) for q in body["questions"]] == [
        ("medium", "rated"),
        ("hard", "predicted"),
        ("hard", "predicted"),
    ]
    sent = ai.calls_for("suggest_levels")[-1]["input"]
    assert "Only a definition, word for word from the slides." in sent
    assert "Define overfitting." not in sent  # the professor's own rating is not asked about


def test_rating_again_with_nothing_of_profpilots_costs_no_ai_call(api, ai, db_a):
    course = run(seed_course(db_a))
    document = seed_previous_exam(db_a, course["id"])
    listing(ai)
    exam = create(api, document["id"]).json()
    api.put(
        f"/api/rated-exams/{exam['id']}/ratings",
        json={"ratings": [{"questionId": q["id"], "difficulty": "easy"} for q in exam["questions"]]},
        headers=auth(),
    )
    save(api, course["id"])

    response = api.post(f"{path(course['id'])}/rerate", headers=auth())

    assert response.status_code == 200
    assert ai.calls_for("suggest_levels") == []


def test_interpreting_planning_and_writing_follow_the_definitions(api, supabase, ai, db_a):
    course = run(seed_course(db_a))
    save(api, course["id"])
    assessment = run(seed_assessment(db_a, course_id=course["id"], exam_name="Midterm", use_rated_exams=False))
    run(seed_document(supabase, db_a, assessment["id"]))

    interpret_and_approve(api, assessment["id"])
    generate(api, assessment["id"])

    for purpose in ("interpret_assessment", "plan_exam", "generate_questions"):
        call = ai.calls_for(purpose)[0]
        seen = call["instructions"] + call["input"]
        assert f"MEDIUM: {WORDS['medium']}" in seen, purpose


def test_an_assessment_without_a_course_has_no_definitions(api, supabase, ai, db_a):
    course = run(seed_course(db_a))
    save(api, course["id"])
    assessment = run(seed_assessment(db_a, exam_name="Quiz"))
    run(seed_document(supabase, db_a, assessment["id"]))

    interpret_and_approve(api, assessment["id"])

    assert "WHAT THE LEVELS MEAN" not in ai.calls_for("interpret_assessment")[0]["input"]
