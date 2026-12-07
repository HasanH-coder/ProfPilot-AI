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
    ExtractedQuestion(label="1", prompt="Define overfitting.", type="short_answer", marks=5, topic="Generalisation"),
    ExtractedQuestion(label="2", prompt="Derive the gradient of the squared loss.", type="problem", marks=10, topic="Regression"),
    ExtractedQuestion(label="3", prompt="Which is a regulariser? A) L2 B) ReLU", type="mcq", marks=2, topic="Regularisation"),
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


def test_predicted_levels_are_never_evidence(db_a):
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
