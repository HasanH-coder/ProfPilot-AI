"""A new exam keeps the format of the professor's previous exams, and its PDF lays out cases well.

Tested on 8 December 2026 against a CMPS 262 midterm of 25 five-choice multiple-choice questions at 4 marks
each. A reviewer scored the generated exam 7/10, mainly because it turned two questions into written design
tasks with uneven marks (11 marks between them). Its PDF also left Case Study 7's heading alone at the foot of
a page and ended on a blank page.
"""

import io

from pypdf import PdfReader

from app.domain.exam_style import render_style_numbers, style_numbers, type_problems
from app.schemas.ai import ExamPlan, PlannedQuestion, PlannedSection
from app.services.exam_generation import equal_points, fit_points, plan_problems
from app.services.exam_store import FullExam
from app.services.pdf_export import ExportHeader, PdfExportService
from tests.test_progressive_plan import previous_style


def question(number: int, kind: str = "mcq", points: float = 4) -> PlannedQuestion:
    return PlannedQuestion(
        number=number,
        section_index=0,
        type=kind,
        difficulty="medium",
        points=points,
        topic=f"topic {number}",
        learning_objective=f"apply idea {number}",
        cognitive_level="apply",
        source_hint=None,
        estimated_minutes=2,
        figure_document_id=None,
    )


def plan_of(questions: list[PlannedQuestion]) -> ExamPlan:
    return ExamPlan(
        sections=[PlannedSection(title="Questions", instructions=None)],
        questions=questions,
        rationale="",
        coverage_notes="",
        warnings=[],
    )


# The generated midterm: 23 multiple-choice questions and 2 written ones, with uneven marks.
GENERATED = [question(n, "long_answer" if n in (18, 21) else "mcq", 5.5 if n in (18, 21) else 3.87) for n in range(1, 26)]


def test_the_previous_exams_marks_are_counted_and_given_to_the_planner():
    numbers = style_numbers(previous_style())
    assert numbers.marks == 4
    assert "- Marks: every question carries 4 marks." in render_style_numbers(numbers)
    # Uneven or missing marks are no pattern to follow.
    uneven = previous_style()
    uneven.questions[0].marks = 10
    assert style_numbers(uneven).marks is None
    unknown = previous_style()
    unknown.questions[3].marks = None
    assert style_numbers(unknown).marks is None


def test_written_questions_in_an_all_multiple_choice_course_are_sent_back():
    numbers = style_numbers(previous_style())
    problems = type_problems(GENERATED, numbers, professor_format=False)
    assert len(problems) == 1
    assert problems[0].startswith("Question(s) 18, 21 are long-answer, but every question of the professor's previous exams")
    assert "Make them multiple-choice questions" in problems[0]
    # The same types as before, or a split the professor set, are not problems.
    assert type_problems([question(n) for n in range(1, 26)], numbers, professor_format=False) == []
    assert type_problems(GENERATED, numbers, professor_format=True) == []
    assert type_problems(GENERATED, None, professor_format=False) == []


def test_the_plan_check_sends_the_written_questions_back_unless_the_professor_set_the_split():
    from app.schemas.ai import FormatSpec
    from tests.test_cost import spec

    numbers = style_numbers(previous_style())
    plan = plan_of([q.model_copy(update={"task": "conceptual"}) for q in GENERATED])
    open_spec = spec(duration_minutes=None, total_points=None, question_format=None, difficulty=None, bloom=None)
    _, soft = plan_problems(plan, open_spec, set(), style=numbers)
    assert any(problem.startswith("Question(s) 18, 21 are long-answer") for problem in soft)
    professor = FormatSpec(mcq_percent=89, subjective_percent=11, source="professor")
    _, soft = plan_problems(plan, open_spec.model_copy(update={"question_format": professor}), set(), style=numbers)
    assert not any("long-answer" in problem for problem in soft)


def test_every_question_gets_the_same_marks_when_the_previous_exams_did():
    numbers = style_numbers(previous_style())
    uneven = [question(n, points=3 + n % 3) for n in range(1, 26)]
    fitted = fit_points(plan_of(uneven), 100, style=numbers)
    assert [q.points for q in fitted.questions] == [4.0] * 25
    # Without a total, each question gets the previous exams' marks.
    assert {q.points for q in fit_points(plan_of(uneven), None, style=numbers).questions} == {4}
    # A question the professor set keeps its marks; the others share the rest.
    kept = equal_points(plan_of(uneven), 100, {1}, numbers)
    assert kept.questions[0].points == uneven[0].points
    assert {q.points for q in kept.questions[1:]} == {(100 - uneven[0].points) / 24}


def test_marks_are_left_alone_when_equal_marks_dont_fit():
    numbers = style_numbers(previous_style())
    # Another question type than the previous exams': points scale as planned, keeping their shares.
    assert equal_points(plan_of(GENERATED), 100, set(), numbers) is None
    fitted = fit_points(plan_of(GENERATED), 100, style=numbers)
    assert fitted.questions[17].points > fitted.questions[0].points
    # A total that doesn't share into whole or half marks.
    assert equal_points(plan_of([question(n) for n in range(1, 8)]), 100, set(), numbers) is None
    # No previous exams: nothing to match.
    assert equal_points(plan_of([question(n) for n in range(1, 26)]), 100, set(), None) is None


def _pages(questions: list[dict], sections: list[dict]) -> list[str]:
    full = FullExam(exam={}, versions=[dict(id="v", label="A")], sections=sections, questions=questions)
    data = PdfExportService().build(full, ExportHeader("CMPS 262", "Midterm", 60), "A", answer_key=False, figures={})
    return [page.extract_text() for page in PdfReader(io.BytesIO(data)).pages]


def _mcq(number: int, section: str, lines: int = 1) -> dict:
    return dict(
        id=f"q{number}",
        version_id="v",
        position=number,
        section_id=section,
        type="mcq",
        points=4,
        prompt="\n\n".join(f"Question {number} asks about line {line} of the case." for line in range(lines)),
        choices=[dict(id=letter, text=f"Choice {letter} of question {number}") for letter in "ABCDE"],
    )


def test_a_case_heading_is_printed_with_its_first_question():
    sections = [
        dict(id="s1", position=0, title="Case Study 1", instructions="A clinic tracks waiting times."),
        dict(id="s2", position=1, title="Case Study 2", instructions="A bank screens transactions for fraud."),
    ]
    # However much the first case fills its page, the second case's heading never ends a page.
    for lines in range(10, 40, 2):
        pages = _pages([_mcq(1, "s1", lines), _mcq(2, "s2")], sections)
        heading = next(page for page in pages if "Case Study 2" in page)
        assert "2) Question 2 asks" in heading, f"{lines} lines: the heading was left alone"
        assert "A bank screens transactions" in heading


def test_the_last_page_is_never_blank():
    sections = [dict(id="s1", position=0, title="Questions", instructions=None)]
    for lines in range(10, 45):
        pages = _pages([_mcq(1, "s1"), _mcq(2, "s1", lines)], sections)
        assert "Choice E of question 2" in pages[-1], f"{lines} lines: the PDF ends on an empty page"
