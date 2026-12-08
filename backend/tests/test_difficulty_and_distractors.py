"""What a question's writer expected, checked against evidence: ProfPilot's predicted levels kept beside the professor's
results, each question's difficulty compared one by one with the professor's rated questions, and the student error
behind each wrong choice of a multiple-choice question."""

import re

from app.domain.difficulty_ranking import off_level, placement
from app.schemas.ai import ChoiceError
from app.services.difficulty_check import Comparison, Judgement
from app.services.exam_store import draft_to_content, question_problems
from tests.fakes import blind_solver
from tests.helpers import auth
from tests.model import make_content, make_draft
from tests.seed import seed_course
from tests.test_question_integrity import review
from tests.test_revisions import ready_exam, run, version_a, write_all_keys
from tests.test_workflow import A_SETTINGS

# -- Predicted against actual difficulty ------------------------------------------------------------------------


def _generated_exam(api, course_id: str) -> dict:
    exams = api.get(f"/api/courses/{course_id}/rated-exams", headers=auth()).json()
    return next(exam for exam in exams if exam["origin"] == "generated")


def test_the_level_profpilot_expected_stays_beside_the_professors_result(api, supabase, db_a, ai):
    course = run(seed_course(db_a))
    ready_exam(api, supabase, db_a, keys=False, **{**A_SETTINGS, "course_id": course["id"]})
    rated = _generated_exam(api, course["id"])
    assert all(q["basis"] == "predicted" and q["predictedDifficulty"] == q["difficulty"] for q in rated["questions"])

    hard = next(q for q in rated["questions"] if q["predictedDifficulty"] == "hard")
    saved = api.put(
        f"/api/rated-exams/{rated['id']}/ratings",
        json={"ratings": [{"questionId": hard["id"], "percentCorrect": 90}]},
        headers=auth(),
    ).json()
    result = next(q for q in saved["questions"] if q["id"] == hard["id"])
    assert (result["difficulty"], result["basis"], result["predictedDifficulty"]) == ("easy", "measured", "hard")

    # Clearing the result goes back to what ProfPilot expected; nothing is lost.
    cleared = api.put(
        f"/api/rated-exams/{rated['id']}/ratings",
        json={"ratings": [{"questionId": hard["id"], "percentCorrect": None, "difficulty": None}]},
        headers=auth(),
    ).json()
    result = next(q for q in cleared["questions"] if q["id"] == hard["id"])
    assert (result["difficulty"], result["basis"], result["percentCorrect"]) == ("hard", "predicted", None)


# -- Difficulty by comparison --------------------------------------------------------------------------------------

# Shares of students correct on six rated questions: two easy, two medium, two hard.
_SHARES = [90.0, 85.0, 55.0, 50.0, 20.0, 15.0]


def _judged(*verdicts: str) -> list[tuple[float, str]]:
    return list(zip(_SHARES, verdicts, strict=True))


def test_a_question_is_placed_between_the_rated_questions_it_is_harder_and_easier_than():
    assert placement(_judged(*["easier"] * 6)) == {"easy"}
    assert placement(_judged(*["harder"] * 6)) == {"hard"}
    # Harder than the easy ones, easier than the medium ones: between 55% and 85% of students correct.
    assert placement(_judged("harder", "harder", "easier", "easier", "easier", "easier")) == {"medium", "easy"}
    # About as hard as a medium one.
    assert placement(_judged("harder", "harder", "same", "easier", "easier", "easier")) == {"medium"}
    # One stray judgement doesn't move it; judgements that contradict each other place it nowhere.
    assert placement(_judged("easier", "easier", "easier", "easier", "easier", "harder")) == {"easy"}
    assert placement(_judged("easier", "easier", "easier", "harder", "harder", "harder")) is None


def test_only_a_question_clearly_on_one_side_of_its_planned_level_is_off_level():
    assert off_level("hard", frozenset({"medium", "easy"})) == "easier"
    assert off_level("easy", frozenset({"medium"})) == "harder"
    assert off_level("medium", frozenset({"medium", "easy"})) is None
    assert off_level("medium", frozenset({"easy", "hard"})) is None  # it could be either: nothing to say
    assert off_level("medium", None) is None


def _rate_course(db_a, course_id: str, title: str, prompts: list[str], *, exam_project_id: str | None = None) -> None:
    """A rated exam of the course with the professor's measured results, one share per prompt (from _SHARES)."""
    exam = run(db_a.insert("rated_exams", {"course_id": course_id, "origin": "generated" if exam_project_id else "uploaded",
                                           "exam_project_id": exam_project_id, "title": title}))[0]  # fmt: skip
    run(db_a.insert("rated_questions", [
        {"rated_exam_id": exam["id"], "position": index, "label": str(index), "prompt": prompt,
         "percent_correct": share, "difficulty": "easy" if share >= 75 else "medium" if share >= 33 else "hard",
         "basis": "measured"}
        for index, (prompt, share) in enumerate(zip(prompts, _SHARES, strict=True), start=1)
    ]))  # fmt: skip


def _reads_easier_than_everything(call):
    count = call["instructions"].count("| rated_question |")
    return Comparison(judgements=[Judgement(reference=number, verdict="easier") for number in range(1, count + 1)])


def test_the_quality_check_flags_a_question_its_comparisons_place_below_its_planned_level(api, supabase, db_a, ai):
    course = run(seed_course(db_a))
    exam = ready_exam(api, supabase, db_a, **{**A_SETTINGS, "course_id": course["id"]})
    _rate_course(db_a, course["id"], "Midterm 2025", [f"Rated question {n} on gradients." for n in range(1, 7)])
    # This assessment's own exam, rated too, is never one of the questions it is compared with.
    _rate_course(
        db_a, course["id"], "This exam", [f"Own question {n}." for n in range(1, 7)], exam_project_id=exam["assessmentId"]
    )
    ai.on("compare_difficulty", _reads_easier_than_everything)

    reviewed = review(api, exam["id"])
    questions = version_a(reviewed)
    flagged = {i["questionNumber"]: i for i in reviewed["review"]["issues"] if "compared one by one" in i["message"]}
    assert all(i["category"] == "difficulty" and i["source"] == "check" for i in flagged.values())
    assert flagged and set(flagged) == {q["number"] for q in questions if q["difficulty"] != "easy"}
    assert all(i["severity"] == "warning" and "reads as easy: easier than planned" in i["message"] for i in flagged.values())
    assert reviewed["reviewStatus"] == "needs_attention"

    calls = ai.calls_for("compare_difficulty")
    assert len(calls) == len(questions) and all(call["model"] == "gpt-6-luna" for call in calls)
    listing = calls[0]["instructions"]
    assert listing.count("| rated_question |") == 6 and "Own question" not in listing
    # Blind on both sides: neither the rated questions' results nor the new question's planned level is shown.
    assert "%" not in listing and not any(re.search(r"\b(easy|medium|hard)\b", call["input"]) for call in calls)


def test_too_few_rated_questions_compare_nothing(api, supabase, db_a, ai):
    course = run(seed_course(db_a))
    exam = ready_exam(api, supabase, db_a, **{**A_SETTINGS, "course_id": course["id"]})
    exam_row = run(db_a.insert("rated_exams", {"course_id": course["id"], "origin": "uploaded", "title": "Quiz"}))[0]
    run(db_a.insert("rated_questions", [{"rated_exam_id": exam_row["id"], "position": 1, "label": "1", "prompt": "One question.",
                                         "percent_correct": 50, "difficulty": "medium", "basis": "measured"}]))  # fmt: skip
    ai.on("compare_difficulty", _reads_easier_than_everything)
    review(api, exam["id"])
    assert not ai.calls_for("compare_difficulty")


# -- The student error behind each wrong choice ---------------------------------------------------------------------


def test_every_wrong_choice_of_a_written_question_needs_its_student_error():
    draft = make_draft(make_content(1, "mcq", "medium", 2))
    draft.intended_choice = "A"
    draft.choice_errors = [
        ChoiceError(choice="B", error="Confuses the odds with the probability"),
        ChoiceError(choice="C", error=" "),
    ]
    problems = question_problems(draft_to_content(draft), label="Question 1", key=False)
    assert any("choice_errors" in problem and "(C, D)" in problem for problem in problems)

    draft.choice_errors = [ChoiceError(choice=c, error=f"Slip {c}") for c in "BCD"]  # the intended choice needs none
    assert not question_problems(draft_to_content(draft), label="Question 1", key=False)
    # And never carries one: the correct choice is no student's error.
    draft.choice_errors.append(ChoiceError(choice="a ", error="Slip A"))
    content = draft_to_content(draft)
    assert set(content.choice_errors) == {choice.text for choice in content.choices if choice.id != "A"}


def test_the_professor_sees_each_wrong_choices_error_but_the_key_writer_never_does(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a, keys=False, number_of_versions=1)
    question = next(q for q in version_a(exam) if q["type"] == "mcq")
    # Kept by the choice's text, so each error follows its choice wherever the choices were put in order.
    assert question["choiceErrors"] == {c["id"]: f"Misreads the idea behind {c['text'][7]}" for c in question["choices"]}

    rewritten = [{**c, "text": "A rewritten choice."} if c["id"] == "B" else c for c in question["choices"]]
    edited = api.patch(f"/api/questions/{question['id']}", json={"choices": rewritten}, headers=auth())
    assert edited.status_code == 200, edited.text
    assert set(edited.json()["question"]["choiceErrors"]) == {"A", "C", "D"}  # the professor's choice has none

    ai.on("check_answer_keys", blind_solver(lambda prompt: "Option A"))
    write_all_keys(api, exam["id"])
    seen = [
        call["input"] + call["instructions"] for name in ("write_answer_keys", "check_answer_keys") for call in ai.calls_for(name)
    ]
    assert seen and not any("Misreads the idea" in text for text in seen)
