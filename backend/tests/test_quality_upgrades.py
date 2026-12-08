"""The quality and cost upgrades: fair choice order, item-writing flaws found in code, blind checks of
multiple-choice keys, one data marker per assessment (so prompts can be cached), token and cost accounting, and
parallel batches that don't throw away each other's work."""

import asyncio
import hashlib
import random
import re
import time
from collections import Counter
from types import SimpleNamespace

import pytest

from app.ai.openai_service import OpenAIService, Usage, gather_limited
from app.ai.pricing import estimate_cost
from app.ai.prompts import DataFramer
from app.domain.item_flaws import answer_positions, arrange_choices, mcq_flaws, position_counts
from app.schemas.ai import AnswerKeyBatch, ChoiceOut, QuestionContent, QuestionKey, VariantBatch, VersionVariant
from app.services.answer_keys import internal_text_problems
from app.services.exam_generation import keep_last_copies, variant_problems
from app.services.key_check import KEY_DISPUTE
from tests.fakes import blind_solver, shown_questions
from tests.helpers import auth, wait_for_run
from tests.model import make_content, well_behaved_batch
from tests.seed import seed_assessment, seed_course
from tests.test_question_integrity import review
from tests.test_revisions import ready_exam, run, version_a
from tests.test_workflow import A_SETTINGS


def mcq(prompt: str, choices: list[str], correct: str | None = None) -> QuestionContent:
    return QuestionContent(
        type="mcq",
        difficulty="medium",
        cognitive_level="understand",
        points=2,
        prompt=prompt,
        choices=[ChoiceOut(id="ABCDEFGH"[index], text=text) for index, text in enumerate(choices)],
        correct_choice=correct,
        subparts=None,
        answer="",
        solution="",
        rubric=None,
        explanation=None,
        concepts=[],
        learning_objectives=[],
        source_excerpt_ids=[],
        estimated_minutes=2,
        figure_document_id=None,
    )


def row(prompt: str, choices: list[str], correct: str | None = None) -> dict:
    return {
        "type": "mcq",
        "prompt": prompt,
        "choices": [{"id": "ABCDEFGH"[index], "text": text} for index, text in enumerate(choices)],
        "correct_choice": correct,
    }


# -- The order of the choices ----------------------------------------------------------------------------------


def test_the_intended_answer_lands_in_every_position_about_equally_often():
    # The writer puts its intended answer second (a typical bias); after arranging, every position is used.
    landed = Counter()
    for index in range(800):
        content = mcq(
            f"Question {index}: which loss suits this classifier?",
            ["wrong one", "the intended answer", "wrong two", "wrong three"],
        )
        arranged = arrange_choices(content)
        landed[next(c.id for c in arranged.choices if c.text == "the intended answer")] += 1
    assert set(landed) == {"A", "B", "C", "D"}
    assert all(150 <= count <= 250 for count in landed.values()), landed  # 200 expected each


def test_the_same_question_is_always_arranged_the_same_way_and_keeps_its_ids():
    content = mcq("Which describes overfitting?", ["one", "two", "three", "four"])
    first, again = arrange_choices(content), arrange_choices(content)
    assert [c.text for c in first.choices] == [c.text for c in again.choices]
    assert [c.id for c in first.choices] == ["A", "B", "C", "D"]
    assert sorted(c.text for c in first.choices) == sorted(["one", "two", "three", "four"])


def test_numeric_choices_go_in_increasing_order():
    arranged = arrange_choices(mcq("What is the loss?", ["0.69", "$0.11$", "2.30", "1.20"]))
    assert [c.text for c in arranged.choices] == ["$0.11$", "0.69", "1.20", "2.30"]
    units = arrange_choices(mcq("How heavy?", ["12 kg", "3 kg", "7 kg", "1 kg"]))
    assert [c.text for c in units.choices] == ["1 kg", "3 kg", "7 kg", "12 kg"]


@pytest.mark.parametrize(
    "prompt, choices",
    [
        ("Which is true?", ["Gradient descent", "Momentum", "Adam", "All of the above"]),
        ("Which is true?", ["Only A", "Both A and B", "Neither", "A or C"]),
        ("Which statements are true?", ["I only", "I and II", "II and III", "I, II and III"]),
        ("Which is better than option B?", ["x", "y", "z", "w"]),
    ],
)
def test_choices_that_refer_to_each_other_keep_their_order(prompt, choices):
    content = mcq(prompt, choices)
    assert arrange_choices(content) is content


def test_a_question_with_a_key_is_never_rearranged():
    content = mcq("Which is right?", ["a", "b", "c", "d"], correct="B")
    assert arrange_choices(content) is content


def test_questions_are_written_with_their_choices_arranged(api, supabase, db_a, monkeypatch):
    from app.domain import item_flaws

    seen = []
    original = item_flaws.arrange_choices

    def spy(content, rng=None, target=None):
        seen.append((content.type, target))
        return original(content, rng, target)

    monkeypatch.setattr("app.services.exam_generation.arrange_choices", spy)
    ready_exam(api, supabase, db_a, keys=False, number_of_versions=2)
    # Every multiple-choice question, in every version, is given its place in the exam's spread of answers.
    assert ("mcq", None) not in seen and any(kind == "mcq" for kind, _ in seen)


# -- An exam's answers spread evenly over the letters --------------------------------------------------------------


@pytest.mark.parametrize("count, choices", [(20, 5), (22, 5), (7, 4), (3, 4), (1, 5)])
def test_an_exams_answers_are_planned_evenly_over_the_letters(count, choices):
    positions = answer_positions(count, choices, "assessment:A")
    assert len(positions) == count and set(positions) <= set(range(choices))
    counts = Counter(positions)
    assert max(counts.values()) - min(counts.get(p, 0) for p in range(choices) if count >= choices or p in counts) <= 1
    assert not any(positions[i] == positions[i - 1] == positions[i - 2] for i in range(2, count))
    assert answer_positions(count, choices, "assessment:A") == positions  # the same plan every time


def test_each_version_spreads_its_answers_in_its_own_order():
    assert answer_positions(20, 5, "assessment:A") != answer_positions(20, 5, "assessment:B")


def test_the_intended_answer_goes_where_the_plan_puts_it():
    texts = ["wrong one", "the intended answer", "wrong two", "wrong three", "wrong four"]
    for target in range(5):
        content = mcq("Which loss suits this classifier?", texts).model_copy(update={"intended_answer": "the intended answer"})
        arranged = arrange_choices(content, target=target)
        assert [c.text for c in arranged.choices].index("the intended answer") == target
        assert sorted(c.text for c in arranged.choices) == sorted(texts) and [c.id for c in arranged.choices] == list("ABCDE")


def test_a_question_whose_choices_keep_an_order_ignores_the_plan():
    numbers = mcq("What is the loss?", ["0.69", "0.11", "2.30", "1.20"]).model_copy(update={"intended_answer": "2.30"})
    assert [c.text for c in arrange_choices(numbers, target=0).choices] == ["0.11", "0.69", "1.20", "2.30"]
    # "Cannot be determined" stays last even when it is the answer and the plan says otherwise.
    unknown = mcq("z?", ["a", "b", "Cannot be determined", "c"]).model_copy(update={"intended_answer": "Cannot be determined"})
    assert arrange_choices(unknown, target=0).choices[-1].text == "Cannot be determined"
    # Without a known intended answer the choices are only shuffled.
    plain = mcq("Which?", ["one", "two", "three", "four"])
    assert arrange_choices(plain, target=2) == arrange_choices(plain)


# -- Item-writing flaws -----------------------------------------------------------------------------------------


def codes(question: dict) -> set[str]:
    return {flaw.code for flaw in mcq_flaws(question)}


def test_a_well_written_question_has_no_flaws():
    question = row(
        "A model's training error is 2% and its validation error is 19%. Which change is most likely to help?",
        ["Add more training data", "Add polynomial features", "Train for more epochs", "Lower the regularization"],
        "A",
    )
    assert codes(question) == set()


def test_cues_that_give_the_answer_away_are_found():
    longest = row(
        "Why does the loss rise?",
        ["Bias", "Noise", "Because the learning rate is too large, each step overshoots the minimum", "Data"],
        "C",
    )
    assert "longest_correct" in codes(longest)
    absolute = row(
        "What does regularization do?",
        ["It always removes every feature", "It shrinks large weights", "It never changes the weights", "It doubles the data"],
        "B",
    )
    assert "absolute_terms" in codes(absolute)
    # Statement I is in three choices, II and III in two each: "I only" is the one the others converge on.
    converging = row("Which statements are true?", ["I only", "I and II", "I and III", "II and III"], "A")
    assert "convergence" in codes(converging)
    assert "convergence" not in codes({**converging, "correct_choice": "D"})
    echo = row(
        "Which technique reduces overfitting through regularization penalties on large coefficients?",
        ["Early stopping", "Regularization penalties shrink large coefficients", "Feature scaling", "Batch normalization"],
        "B",
    )
    assert "word_repeat" in codes(echo)


def test_wording_flaws_are_found_without_a_key():
    assert "all_of_the_above" in codes(row("Which helps?", ["a", "b", "c", "All of the above"]))
    assert "none_of_the_above" in codes(row("Which helps?", ["a", "b", "c", "None of these"]))
    assert "negative_stem" in codes(row("Which of these is not a loss function?", ["a", "b", "c", "d"]))
    assert "negative_stem" not in codes(row("Which of these is NOT a loss function?", ["a", "b", "c", "d"]))
    # A scenario may say "not", and "at least" or "false positives" ask nothing negative.
    assert "negative_stem" not in codes(row("The model does not converge. Which change helps first?", ["a", "b", "c", "d"]))
    assert "negative_stem" not in codes(row("Which threshold keeps false positives at least below 5%?", ["a", "b", "c", "d"]))
    assert "duplicate_choices" in codes(row("Which?", ["Same text", "same text.", "other", "more"]))


def test_answer_positions_are_counted_over_keyed_questions():
    rows = [row("q", ["a", "b"], "B"), row("q", ["a", "b"], "B"), row("q", ["a", "b"], "A"), row("q", ["a", "b"])]
    assert position_counts(rows) == {"A": 1, "B": 2}


def test_readiness_reports_flaws_and_lopsided_answer_positions(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a, number_of_versions=1)
    first = next(q for q in version_a(exam) if q["type"] == "mcq")
    choices = [{**choice} for choice in first["choices"]]
    choices[-1]["text"] = "All of the above"
    api.patch(f"/api/questions/{first['id']}", json={"choices": choices}, headers=auth())
    checks = api.get(f"/api/exams/{exam['id']}/readiness", headers=auth()).json()["checks"]
    flaws = next(check for check in checks if check["id"].startswith("item_flaws"))
    assert flaws["status"] == "warning" and "all of the above" in flaws["detail"]


# -- Blind checks of multiple-choice keys ----------------------------------------------------------------------


def _saved_b(exam) -> dict[str, str]:
    """Each MCQ's prompt -> its second choice's text (the fake key writer marks B correct)."""
    return {q["prompt"]: q["choices"][1]["text"] for q in version_a(exam) if q["type"] == "mcq"}


def _choice_text(exam, choice_index: int):
    texts = {q["prompt"]: q["choices"][choice_index]["text"] for q in version_a(exam) if q["type"] == "mcq"}
    return lambda prompt: next(text for question, text in texts.items() if question in prompt)


def _write_keys(api, exam) -> None:
    started = api.post(f"/api/exams/{exam['id']}/answer-keys", headers=auth())
    assert started.status_code in (200, 202), started.text
    assert wait_for_run(api, started.json()["run"]["id"])["status"] == "succeeded"


def test_keys_a_blind_solve_agrees_with_carry_no_note(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a, keys=False, number_of_versions=1)
    ai.on("check_answer_keys", blind_solver(_choice_text(exam, 1)))
    _write_keys(api, exam)
    solved = ai.calls_for("check_answer_keys")
    assert solved and all("Correct choice:" not in call["input"] for call in solved)  # blind
    assert {call["model"] for call in solved} == {"gpt-6-luna"}  # agreement: no second solve
    keyed = api.get(f"/api/exams/{exam['id']}", headers=auth()).json()["questions"]
    assert not any(KEY_DISPUTE in (q.get("explanation") or "") for q in keyed)


def test_a_key_two_blind_solves_reject_is_kept_with_a_note_and_counted(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a, keys=False, number_of_versions=1)
    ai.on("check_answer_keys", blind_solver(_choice_text(exam, 0)))  # both solves choose A, the key says B
    _write_keys(api, exam)
    models = [call["model"] for call in ai.calls_for("check_answer_keys")]
    assert "gpt-6-luna" in models and "gpt-6.1-sol" in models
    mcqs = [q for q in api.get(f"/api/exams/{exam['id']}", headers=auth()).json()["questions"] if q["type"] == "mcq"]
    assert mcqs and all(q["correctChoice"] == "B" for q in mcqs)  # never changed silently
    assert all(KEY_DISPUTE in q["explanation"] and "chose A, not B" in q["explanation"] for q in mcqs)
    checks = api.get(f"/api/exams/{exam['id']}/readiness", headers=auth()).json()["checks"]
    disputes = next(check for check in checks if check["id"].startswith("key_disputes"))
    assert disputes["status"] == "warning" and str(len(mcqs)) in disputes["label"]


def test_a_doubt_the_second_solve_settles_leaves_the_key_as_it_is(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a, keys=False, number_of_versions=1)
    first_pick, second_pick = _choice_text(exam, 0), _choice_text(exam, 1)
    light = blind_solver(first_pick)
    strong = blind_solver(second_pick)
    ai.on("check_answer_keys", lambda call: (strong if call["model"] == "gpt-6.1-sol" else light)(call))
    _write_keys(api, exam)
    keyed = api.get(f"/api/exams/{exam['id']}", headers=auth()).json()["questions"]
    assert not any(KEY_DISPUTE in (q.get("explanation") or "") for q in keyed)


def _writer_meaning_a(call):
    """The question writer, meaning its choice A (before the choices are put in a fair order) as correct."""
    batch = well_behaved_batch(call)
    for draft in batch.questions:
        draft.intended_choice = "a " if draft.type == "mcq" else None  # tidied, like any id it gives
    return batch


def test_a_key_its_writer_meant_otherwise_is_solved_again_and_noted_when_that_solve_agrees(api, supabase, db_a, ai):
    ai.on("generate_questions", _writer_meaning_a)
    exam = ready_exam(api, supabase, db_a, keys=False, number_of_versions=1)
    mcqs = [q for q in version_a(exam) if q["type"] == "mcq"]
    meant = {q["prompt"]: next(c["text"] for c in q["choices"] if c["text"].startswith("Option A ")) for q in mcqs}
    # Kept as the choice's text, wherever the choice landed, and never shown.
    stored = run(db_a.select("exam_questions", filters=[("exam_id", "eq", exam["id"])]))
    assert {row["prompt"]: row["intended_answer"] for row in stored if row["type"] == "mcq"} == meant
    assert not any("intended" in field.lower() for q in exam["questions"] for field in q)

    # The first solve agrees with the key (B); a second, strong solve agrees with the writer.
    pick_b, pick_meant = _choice_text(exam, 1), lambda prompt: next(t for p, t in meant.items() if p in prompt)
    ai.on("check_answer_keys", lambda call: blind_solver(pick_meant if call["model"] == "gpt-6.1-sol" else pick_b)(call))
    _write_keys(api, exam)
    doubted = {q["prompt"] for q in mcqs if q["choices"][1]["text"] != meant[q["prompt"]]}
    again = [prompt for call in ai.calls_for("check_answer_keys") if call["model"] == "gpt-6.1-sol"
             for _, prompt, _ in shown_questions(call["input"])]  # fmt: skip
    assert doubted and sorted(next(p for p in meant if p in prompt) for prompt in again) == sorted(doubted)
    keyed = {q["prompt"]: q for q in api.get(f"/api/exams/{exam['id']}", headers=auth()).json()["questions"]}
    for prompt in meant:
        note = keyed[prompt].get("explanation") or ""
        assert (KEY_DISPUTE in note) == (prompt in doubted)
        assert prompt not in doubted or "the question's writer and a second solve, without seeing this key" in note


def test_the_professors_rewording_drops_the_writers_intended_answer(api, supabase, db_a, ai):
    ai.on("generate_questions", _writer_meaning_a)
    exam = ready_exam(api, supabase, db_a, keys=False, number_of_versions=1)
    question = next(q for q in version_a(exam) if q["type"] == "mcq")
    edited = api.patch(f"/api/questions/{question['id']}", json={"prompt": "A reworded stem?"}, headers=auth())
    assert edited.status_code == 200, edited.text
    row = run(db_a.select("exam_questions", filters=[("id", "eq", question["id"])]))[0]
    assert row["intended_answer"] is None


def test_the_reviewer_judges_a_question_close_in_meaning_to_one_of_a_previous_exam(api, supabase, db_a, ai):
    course = run(seed_course(db_a))
    exam = ready_exam(api, supabase, db_a, **{**A_SETTINGS, "course_id": course["id"]})
    copied = version_a(exam)[0]["prompt"]
    other = run(seed_assessment(db_a, course_id=course["id"]))
    earlier = run(db_a.insert("rated_exams", {"course_id": course["id"], "origin": "generated", "exam_project_id": other["id"],
                                              "title": "Midterm 2025"}))[0]  # fmt: skip
    run(db_a.insert("rated_questions", [
        {"rated_exam_id": earlier["id"], "position": 1, "label": "3", "prompt": copied + " Explain briefly."},
        {"rated_exam_id": earlier["id"], "position": 2, "label": "4", "prompt": "Name the river that flows through Paris."},
    ]))  # fmt: skip
    review(api, exam["id"])
    judged = ai.calls_for("review_exam")[-1]["input"].split("POSSIBLY THE SAME QUESTION", 1)[1]
    # The copy, as data, and nothing of an unrelated question or of this assessment's own exam in the rated list.
    assert 'Q1 and question 3 of "Midterm 2025"' in judged and judged.count("| previous_question |") == 1
    assert "river" not in judged


def test_a_check_that_cannot_run_never_stops_the_keys(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a, keys=False, number_of_versions=1)
    # No check scripted: the fake service is unavailable for it, like a busy AI.
    _write_keys(api, exam)
    keyed = api.get(f"/api/exams/{exam['id']}", headers=auth()).json()["questions"]
    assert all(q["hasAnswerKey"] for q in keyed)


def test_keys_that_talk_about_how_the_question_was_made_are_sent_back():
    def key(explanation: str) -> QuestionKey:
        return QuestionKey(
            number=1, correct_choice="A", answer="A is correct.", solution="", rubric=None,
            explanation=explanation, subparts=None, notes=None,
        )  # fmt: skip

    assert internal_text_problems(AnswerKeyBatch(keys=[key("The revised item requires students to compute it.")]))
    assert internal_text_problems(AnswerKeyBatch(keys=[key("This tests the Apply level of Bloom's taxonomy.")]))
    assert not internal_text_problems(AnswerKeyBatch(keys=[key("Using the previous question's result, B follows.")]))


# -- Prompt caching and cost accounting ------------------------------------------------------------------------


def test_a_jobs_question_writers_share_their_instructions_and_cache_key(api, supabase, db_a, ai):
    ready_exam(api, supabase, db_a, keys=False, number_of_versions=1)
    calls = ai.calls_for("generate_questions")
    assert len(calls) > 1
    # One marker code for the job, and the approved spec, brief and plan in the shared (cached) instructions…
    assert len({call["instructions"] for call in calls}) == 1
    shared = calls[0]["instructions"]
    assert "APPROVED EXAM SPEC" in shared and "FULL EXAM PLAN" in shared
    # …while data from uploaded files stays in each request's own input.
    assert all("APPROVED EXAM SPEC" not in call["input"] and "SLIDE" in call["input"].upper() for call in calls)
    keys = {call["cache_key"] for call in calls}
    assert len(keys) == 1 and next(iter(keys)).startswith("pp-questions-")


def test_usage_counts_cached_and_reasoning_tokens_and_estimates_cost():
    usage = Usage()
    response = SimpleNamespace(
        usage=SimpleNamespace(
            input_tokens=10_000,
            output_tokens=2_000,
            input_tokens_details=SimpleNamespace(cached_tokens=8_000, cache_write_tokens=0),
            output_tokens_details=SimpleNamespace(reasoning_tokens=1_500),
        )
    )
    OpenAIService._record_usage("generate_questions", response, usage, time.monotonic(), "gpt-6.1-sol")
    assert (usage.cached_input_tokens, usage.reasoning_tokens) == (8_000, 1_500)
    # 2,000 uncached at $2, 8,000 cached at $0.10, 2,000 out at $10 (per million).
    assert usage.estimated_cost() == pytest.approx((2_000 * 2 + 8_000 * 0.10 + 2_000 * 10) / 1_000_000)
    assert estimate_cost({"some-unknown-model": [1, 0, 0, 1]}) is None


def test_usage_reads_details_the_sdk_returns_as_dicts_or_extras():
    usage = Usage()
    response = SimpleNamespace(
        usage=SimpleNamespace(
            input_tokens=100, output_tokens=10, input_tokens_details={"cached_tokens": 64}, output_tokens_details=None
        )
    )
    OpenAIService._record_usage("x", response, usage, time.monotonic(), "gpt-6-luna")
    assert usage.cached_input_tokens == 64 and usage.reasoning_tokens == 0


# -- Parallel batches ---------------------------------------------------------------------------------------------


def test_a_failed_batch_lets_the_others_finish_then_reports_its_error():
    finished = []

    async def ok(index: int) -> int:
        await asyncio.sleep(0.01 * index)
        finished.append(index)
        return index

    async def fail() -> None:
        raise ValueError("batch failed")

    async def main() -> None:
        with pytest.raises(ValueError, match="batch failed"):
            await gather_limited(3, [fail(), ok(1), ok(2), ok(3)], finish_others=True)

    asyncio.run(main())
    assert sorted(finished) == [1, 2, 3]


def test_without_finish_others_a_failure_still_cancels_the_rest():
    finished = []

    async def slow() -> None:
        await asyncio.sleep(0.2)
        finished.append(1)

    async def fail() -> None:
        raise ValueError("stop")

    async def main() -> None:
        with pytest.raises(ValueError):
            await gather_limited(2, [fail(), slow()])

    asyncio.run(main())
    assert finished == []


def test_the_others_start_after_the_first_ones_head_start():
    started: list[float] = []

    async def mark() -> None:
        started.append(time.monotonic())

    async def main() -> None:
        await gather_limited(4, [mark() for _ in range(3)], head_start=0.05)

    asyncio.run(main())
    assert started[1] - started[0] >= 0.04 and abs(started[2] - started[1]) < 0.04


def test_random_arrangement_uses_the_rng_it_is_given():
    content = mcq("Which?", ["a", "b", "c", "d"])
    one = arrange_choices(content, random.Random(1))
    two = arrange_choices(content, random.Random(1))
    assert [c.text for c in one.choices] == [c.text for c in two.choices]


def _variant_of(prompt: str) -> VariantBatch:
    content = make_content(1, "short_answer", "medium", 6).model_copy(update={"prompt": prompt})
    return VariantBatch(variants=[VersionVariant(source_number=1, question=content, variation="new values")])


def test_a_variant_with_new_values_in_the_same_short_stem_is_not_called_a_copy():
    # Seen live: a real variant of a short stem scored 0.98 alike, and every Version B job failed.
    stem = (
        "For an example with true label y={label}, a logistic model's predicted probability of class 1 changes "
        "from {a} to {b}. How does the cross-entropy loss for this example change, and why?"
    )
    source = {
        "type": "short_answer",
        "difficulty": "medium",
        "points": 6,
        "cognitive_level": "apply",
        "prompt": stem.format(label=0, a="0.60", b="0.90"),
    }
    copy = variant_problems(_variant_of(stem.format(label=0, a="0.60", b="0.90") + " "), {1: source})
    new_values = variant_problems(_variant_of(stem.format(label=1, a="0.40", b="0.10")), {1: source})
    assert any("identical to the original" in p for p in copy)
    assert not any("identical to the original" in p for p in new_values)


def test_a_question_written_twice_in_one_answer_keeps_its_last_copy():
    # Seen live: "You wrote 1, 1" (a draft, then the writer's own correction) cost every batch a second call.
    written = [(1, "First draft?"), (2, "Another question?"), (1, "Corrected question?")]
    batch = SimpleNamespace(questions=[SimpleNamespace(number=n, prompt=p) for n, p in written])
    keep_last_copies(batch)
    assert [(q.number, q.prompt) for q in batch.questions] == [(1, "Corrected question?"), (2, "Another question?")]


@pytest.mark.parametrize(
    ("texts", "expected"),
    [
        (["False", "True"], ["True", "False"]),
        (["No", "Yes"], ["Yes", "No"]),
        (
            ["Increases a lot", "Increases a little", "Stays the same", "Decreases"],
            ["Increases a lot", "Increases a little", "Stays the same", "Decreases"],
        ),
        (
            ["It increases", "It stays the same", "It decreases", "Cannot be determined"],
            ["It increases", "It stays the same", "It decreases", "Cannot be determined"],
        ),
    ],
)
def test_choices_with_a_natural_reading_order_keep_it(texts, expected):
    assert [c.text for c in arrange_choices(mcq("How?", texts)).choices] == expected


def test_cannot_be_determined_goes_last_and_numbers_still_go_in_order():
    arranged = arrange_choices(mcq("z?", ["0.5", "Cannot be determined", "1.0", "-0.5"]))
    assert [c.text for c in arranged.choices] == ["-0.5", "0.5", "1.0", "Cannot be determined"]
    for seed in range(20):
        texts = ["Gradient descent", "Not enough information", "Newton's method", "Grid search"]
        shuffled = arrange_choices(mcq("Which?", texts), random.Random(seed))
        assert shuffled.choices[-1].text == "Not enough information"
        assert [c.id for c in shuffled.choices] == ["A", "B", "C", "D"]


def test_choices_that_give_reasons_are_still_shuffled():
    # A direction of change with its reason is a full statement, not a point on a scale.
    texts = [
        "It decreases because the model becomes more confident in its most likely class.",
        "It stays the same because the example's true class has not changed.",
        "It stays the same because the model's most likely class has not changed.",
        "It increases because the model assigns less probability to the true class.",
    ]
    orders = {tuple(c.text for c in arrange_choices(mcq("How?", texts), random.Random(s)).choices) for s in range(10)}
    assert len(orders) > 1


def test_data_markers_are_shared_per_assessment_and_stay_secret():
    marker = DataFramer("assessment-1")
    assert marker.code == DataFramer("assessment-1").code != DataFramer("assessment-2").code
    # Derived from a server secret, so knowing the assessment's id isn't enough to forge it.
    assert marker.code not in hashlib.sha256(b"assessment-1").hexdigest()
    assert DataFramer().code != DataFramer().code
    assert marker.cache_key("plan") == f"pp-plan-{marker.code}"


def test_every_request_about_an_assessment_uses_its_one_marker(api, supabase, db_a, ai):
    ready_exam(api, supabase, db_a, keys=True, number_of_versions=1)
    purposes = ("interpret_assessment", "plan_exam", "generate_questions", "write_answer_keys")
    codes = {
        code
        for purpose in purposes
        for call in ai.calls_for(purpose)
        for code in re.findall(r"<<<DATA ([0-9a-f]+) \|", call["instructions"] + call["input"])
    }
    assert all(ai.calls_for(purpose) for purpose in purposes) and len(codes) == 1
