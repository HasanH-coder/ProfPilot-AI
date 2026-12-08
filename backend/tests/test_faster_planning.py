"""Planning without needless model calls: a mistyped id is mended in code, and only the professor's main targets
are worth a revision of the whole plan (smaller misses are shown as warnings)."""

import asyncio

from app.ai.openai_service import Usage
from app.schemas.ai import BloomSpec, DifficultySpec, ExamPlan, FormatSpec
from app.services.exam_generation import ExamPlanningService, check_plan, load_planning_context, tidy_plan_refs
from tests.model import slide_ids, well_behaved_interpretation, well_behaved_plan
from tests.seed import seed_assessment, seed_document
from tests.test_workflow import A_SETTINGS, interpret_and_approve


def run(coroutine):
    return asyncio.run(coroutine)


def spec(**changes):
    base = well_behaved_interpretation({"input": ""}).exam_spec
    targets = {
        "duration_minutes": 90,
        "bloom": None,
        "difficulty": DifficultySpec(easy_percent=30, medium_percent=40, hard_percent=30, source="professor"),
        "question_format": FormatSpec(mcq_percent=40, subjective_percent=60, source="professor"),
    }
    return base.model_copy(update={**targets, **changes})


def ten_questions() -> ExamPlan:
    """Ten 10-point questions: 40% multiple choice, 30/40/30 by difficulty, all at Apply, 72 minutes."""
    plan = well_behaved_plan({"input": ""})
    for question in plan.questions:
        question.cognitive_level = "apply"
        question.estimated_minutes = 7.2
    return plan


ALL_APPLY = BloomSpec(
    focus="balanced", remember_percent=0, understand_percent=0, apply_percent=100,
    analyze_percent=0, evaluate_percent=0, create_percent=0, source="professor",
)  # fmt: skip


# -- Ids mended in code ---------------------------------------------------------------------------


class Slides:
    """Just what tidy_plan_refs reads of a SlideIndex."""

    refs = {"F1:p2": None, "F1:p3": None, "F2:p7": None}


def test_ids_are_matched_whatever_their_case_and_spaces_and_unknown_ones_dropped():
    plan = ten_questions()
    plan.questions[0].knowledge_refs = ["l1.T1", "L9.t9", "L1.t1"]
    plan.questions[0].source_pages = ["f1:P2", " F2 : p7 ", "F1:p2", "F5:p40"]

    dropped = tidy_plan_refs(plan, {"L1.t1", "L2.t3"}, Slides())  # type: ignore[arg-type]

    assert plan.questions[0].knowledge_refs == ["L1.t1"]
    assert plan.questions[0].source_pages == ["F1:p2", "F2:p7"]
    assert dropped == ["L9.t9", "F5:p40"]


def test_slide_ids_are_left_alone_when_there_are_no_slides():
    plan = ten_questions()
    plan.questions[0].source_pages = ["F1:p2"]
    tidy_plan_refs(plan, None, None)
    assert plan.questions[0].source_pages == ["F1:p2"]


# -- Which misses are worth a revision ---------------------------------------------------------------


def test_a_plan_on_target_has_nothing_to_fix():
    check = check_plan(ten_questions(), spec(bloom=ALL_APPLY), set())
    assert (check.hard, check.revise, check.notes) == ([], [], [])


def test_a_difficulty_mix_off_target_is_revised():
    plan = ten_questions()
    plan.questions[0].difficulty = "hard"  # easy 20%, hard 40%: 10 points off each

    check = check_plan(plan, spec(), set())

    assert any("Easy questions" in problem for problem in check.revise)
    assert any("Hard questions" in problem for problem in check.revise)
    assert check.notes == []


def test_a_bloom_level_or_two_off_is_only_shown():
    plan = ten_questions()
    plan.questions[0].cognitive_level = "analyze"  # 10 points off

    check = check_plan(plan, spec(bloom=ALL_APPLY), set())

    assert check.revise == []
    assert any("Analyze-level" in note for note in check.notes)


def test_bloom_levels_far_off_are_revised():
    plan = ten_questions()
    for question in plan.questions[:2]:
        question.cognitive_level = "analyze"  # 20 points off

    check = check_plan(plan, spec(bloom=ALL_APPLY), set())

    assert any("Analyze-level" in problem for problem in check.revise)


def test_more_minutes_than_the_duration_is_only_shown():
    plan = ten_questions()
    for question in plan.questions:
        question.estimated_minutes = 12  # 120 minutes for a 90-minute exam

    check = check_plan(plan, spec(), set())

    assert check.revise == []
    assert any("minutes" in note for note in check.notes)


def test_too_many_questions_and_repeated_targets_are_revised():
    plan = ten_questions()
    plan.questions[0].assessment_target = "compute the mean of 4 values"
    plan.questions[1].assessment_target = "Compute the mean of 7 values"

    check = check_plan(plan, spec(question_count_max=8), set())

    assert any("at most 8 questions" in problem for problem in check.revise)
    assert any("same assessment target" in problem for problem in check.revise)


# -- The planner -----------------------------------------------------------------------------------


def planning(api, supabase, db_a):
    assessment = run(seed_assessment(db_a, **A_SETTINGS))
    run(seed_document(supabase, db_a, assessment["id"]))
    interpret_and_approve(api, assessment["id"])
    return run(load_planning_context(db_a, assessment["id"]))


def test_a_mistyped_slide_or_topic_id_costs_no_rewrite_of_the_plan(api, supabase, db_a, ai):
    def slipped(call):
        plan = well_behaved_plan(call)
        real = slide_ids(call["input"])[0]
        plan.questions[0].source_pages = [real.lower(), "F9:p99"]
        plan.questions[1].knowledge_refs = ["L9.t9"]
        return plan

    ai.on("plan_exam", slipped)
    ctx = planning(api, supabase, db_a)
    assert ctx.slides

    plan = run(ExamPlanningService(db_a, ai, Usage()).plan(ctx))

    first = ai.calls_for("plan_exam")[-1]
    assert first["problems"] == [[]]  # passed at once: no repair of the whole plan
    assert not ai.calls_for("replan_exam")
    by_number = {question.number: question for question in plan.questions}
    cited = [ref for question in plan.questions for ref in question.source_pages]
    assert all(ref in ctx.slides.refs for ref in cited)
    assert "F9:p99" not in cited
    assert by_number and all("L9.t9" not in question.knowledge_refs for question in plan.questions)


def test_a_question_left_without_slides_is_still_sent_back(api, supabase, db_a, ai):
    def unknown_only(call):
        plan = well_behaved_plan(call)
        plan.questions[0].source_pages = ["F9:p99"]
        return [plan, well_behaved_plan(call)]

    ai.on("plan_exam", unknown_only)
    ctx = planning(api, supabase, db_a)

    run(ExamPlanningService(db_a, ai, Usage()).plan(ctx))

    first = ai.calls_for("plan_exam")[-1]
    assert any("cites no slides" in problem for problem in first["problems"][0])


def test_small_misses_are_shown_without_another_model_call(api, supabase, db_a, ai):
    def long(call):
        plan = well_behaved_plan(call)
        for question in plan.questions:
            question.estimated_minutes = 12
        return plan

    ai.on("plan_exam", long)
    ctx = planning(api, supabase, db_a)

    plan = run(ExamPlanningService(db_a, ai, Usage()).plan(ctx))

    assert not ai.calls_for("replan_exam")
    assert any("minutes" in warning for warning in plan.warnings)


def test_a_main_target_missed_is_still_revised(api, supabase, db_a, ai):
    def lopsided(call):
        plan = well_behaved_plan(call)
        plan.questions[0].difficulty = "hard"
        return plan

    ai.on("plan_exam", lopsided)
    ai.on("replan_exam", well_behaved_plan)
    ctx = planning(api, supabase, db_a)

    plan = run(ExamPlanningService(db_a, ai, Usage()).plan(ctx))

    assert len(ai.calls_for("replan_exam")) == 1
    assert "Easy questions" in ai.calls_for("replan_exam")[0]["input"]
    assert [question.difficulty for question in plan.questions].count("easy") == 3
