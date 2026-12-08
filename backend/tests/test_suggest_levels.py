"""ProfPilot suggests a level for each unrated question of a previous exam, for the professor to accept or change."""

from app.schemas.ai import LevelSuggestion, LevelSuggestions
from app.services.rated_exams import RatedExamService
from tests.helpers import auth
from tests.seed import seed_course
from tests.test_rated_exams import create, listing, run, seed_previous_exam


def suggest(api, exam_id: str, token: str = "token-a"):
    return api.post(f"/api/rated-exams/{exam_id}/suggestions", headers=auth(token))


def suggesting(ai, *levels: str):
    ai.on(
        "suggest_levels",
        lambda call: LevelSuggestions(
            suggestions=[LevelSuggestion(number=n, difficulty=level) for n, level in enumerate(levels, start=1)]
        ),
    )


def previous_exam(api, ai, db):
    course = run(seed_course(db))
    document = seed_previous_exam(db, course["id"])
    listing(ai)
    return course, create(api, document["id"]).json()


def test_every_unrated_question_gets_a_suggestion_that_is_not_evidence(api, ai, db_a):
    course, exam = previous_exam(api, ai, db_a)
    suggesting(ai, "easy", "hard", "medium")

    response = suggest(api, exam["id"])

    assert response.status_code == 200
    body = response.json()
    assert [(q["difficulty"], q["basis"]) for q in body["questions"]] == [
        ("easy", "predicted"),
        ("hard", "predicted"),
        ("medium", "predicted"),
    ]
    assert body["ratedCount"] == 0 and body["unratedCount"] == 0 and body["predictedCount"] == 3
    # A suggestion never tells ProfPilot how students did.
    assert run(RatedExamService(db_a).calibration_for_course(course["id"])) is None
    summary = api.get(f"/api/courses/{course['id']}/rated-exams/summary", headers=auth()).json()
    assert summary["questions"] == 0


def test_only_the_unrated_questions_are_sent_and_rated_ones_are_left_alone(api, ai, db_a):
    _, exam = previous_exam(api, ai, db_a)
    first = exam["questions"][0]["id"]
    api.put(
        f"/api/rated-exams/{exam['id']}/ratings",
        json={"ratings": [{"questionId": first, "percentCorrect": 20}]},
        headers=auth(),
    )
    suggesting(ai, "easy", "easy")

    body = suggest(api, exam["id"]).json()

    sent = ai.calls_for("suggest_levels")[0]["input"]
    assert "Define overfitting." not in sent
    assert "Q1 [problem, 10 marks, Regression]\nDerive the gradient" in sent
    assert "Q2 [mcq, 2 marks, Regularisation]" in sent
    by_label = {q["label"]: q for q in body["questions"]}
    assert (by_label["1"]["difficulty"], by_label["1"]["basis"], by_label["1"]["percentCorrect"]) == ("hard", "measured", 20.0)
    assert (by_label["2"]["difficulty"], by_label["2"]["basis"]) == ("easy", "predicted")
    assert (by_label["3"]["difficulty"], by_label["3"]["basis"]) == ("easy", "predicted")


def test_the_professors_ratings_of_other_exams_guide_the_suggestions(api, ai, db_a):
    course = run(seed_course(db_a))
    rated = seed_previous_exam(db_a, course["id"], name="Final 2024.pdf")
    listing(ai)
    other = create(api, rated["id"]).json()
    api.put(
        f"/api/rated-exams/{other['id']}/ratings",
        json={"ratings": [{"questionId": other["questions"][1]["id"], "percentCorrect": 10}]},
        headers=auth(),
    )
    unrated = seed_previous_exam(db_a, course["id"], name="Midterm 2025.pdf")
    exam = create(api, unrated["id"]).json()
    suggesting(ai, "hard", "hard", "hard")

    suggest(api, exam["id"])

    sent = ai.calls_for("suggest_levels")[0]["input"]
    assert sent.index("Derive the gradient") < sent.index("THE QUESTIONS TO SUGGEST A LEVEL FOR")


def test_nothing_unrated_costs_no_ai_call(api, ai, db_a):
    _, exam = previous_exam(api, ai, db_a)
    suggesting(ai, "easy", "easy", "easy")
    suggest(api, exam["id"])

    again = suggest(api, exam["id"])

    assert again.status_code == 200
    assert len(ai.calls_for("suggest_levels")) == 1


def test_accepting_a_suggestion_makes_it_the_professors_rating(api, ai, db_a):
    course, exam = previous_exam(api, ai, db_a)
    suggesting(ai, "easy", "hard", "medium")
    suggested = suggest(api, exam["id"]).json()

    saved = api.put(
        f"/api/rated-exams/{exam['id']}/ratings",
        json={"ratings": [{"questionId": q["id"], "difficulty": q["difficulty"]} for q in suggested["questions"]]},
        headers=auth(),
    ).json()

    assert [(q["difficulty"], q["basis"]) for q in saved["questions"]] == [
        ("easy", "rated"),
        ("hard", "rated"),
        ("medium", "rated"),
    ]
    assert saved["ratedCount"] == 3
    calibration = run(RatedExamService(db_a).calibration_for_course(course["id"]))
    assert calibration is not None and calibration.counts == {"easy": 1, "medium": 1, "hard": 1}


def test_a_suggestion_missing_a_question_is_asked_for_again(api, ai, db_a):
    _, exam = previous_exam(api, ai, db_a)

    def answer(*levels: str) -> LevelSuggestions:
        return LevelSuggestions(suggestions=[LevelSuggestion(number=n, difficulty=lv) for n, lv in enumerate(levels, start=1)])

    # The first answer skips question 3; the repair gives all three.
    ai.on("suggest_levels", lambda call: [answer("easy", "hard"), answer("easy", "hard", "medium")])

    body = suggest(api, exam["id"]).json()

    assert [q["difficulty"] for q in body["questions"]] == ["easy", "hard", "medium"]


def test_an_exam_profpilot_wrote_is_refused(api, ai, db_a):
    course = run(seed_course(db_a))
    exam = run(db_a.insert("rated_exams", {"course_id": course["id"], "origin": "generated", "title": "Written by ProfPilot"}))[0]

    response = suggest(api, exam["id"])

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "generated_exam"
    assert ai.calls_for("suggest_levels") == []


def test_another_professor_cannot_ask_for_suggestions(api, ai, db_a):
    _, exam = previous_exam(api, ai, db_a)
    suggesting(ai, "easy", "easy", "easy")

    assert suggest(api, exam["id"], "token-b").status_code == 404
    assert ai.calls_for("suggest_levels") == []
