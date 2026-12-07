"""The shared meaning of easy, medium and hard, and how rated questions become prompt text."""

import pytest

from app.domain.calibration import (
    EXAMPLES_PER_LEVEL,
    build_calibration,
    clip,
    has_evidence,
    rating_values,
    render_calibration,
    summarize,
)
from app.domain.difficulty_scale import (
    EASY_AT_LEAST,
    HARD_BELOW,
    describe_scale,
    level_for_percent,
    level_for_ratio,
    validate_percent,
)


class _Framer:
    def block(self, kind: str, label: str, content: str) -> str:
        return f"<<{kind}|{label}>>\n{content}\n<<end>>"


@pytest.mark.parametrize(
    ("percent", "level"),
    [(100, "easy"), (75, "easy"), (74.99, "medium"), (50, "medium"), (33, "medium"), (32.99, "hard"), (0, "hard")],
)
def test_percent_maps_to_level_at_the_agreed_cut_offs(percent: float, level: str) -> None:
    assert level_for_percent(percent) == level


def test_cut_offs_are_three_quarters_and_one_third() -> None:
    assert EASY_AT_LEAST == 75
    assert HARD_BELOW == 33


def test_ratio_converts_counts_or_marks_to_a_level() -> None:
    assert level_for_ratio(30, 40) == "easy"  # 75%
    assert level_for_ratio(2.5, 5) == "medium"  # 50%
    assert level_for_ratio(1, 10) == "hard"
    with pytest.raises(ValueError):
        level_for_ratio(1, 0)


@pytest.mark.parametrize("bad", [-1, 100.5, float("nan"), "50", None, True])
def test_a_percentage_outside_zero_to_hundred_is_refused(bad: object) -> None:
    with pytest.raises(ValueError):
        validate_percent(bad)  # type: ignore[arg-type]


def test_scale_is_described_in_one_sentence() -> None:
    text = describe_scale()
    assert "75% or more" in text
    assert "under 33%" in text


def test_a_share_of_students_sets_the_level_and_is_measured() -> None:
    assert rating_values(82, None) == {"percent_correct": 82.0, "difficulty": "easy", "basis": "measured"}
    assert rating_values(50, "medium") == {"percent_correct": 50.0, "difficulty": "medium", "basis": "measured"}


def test_the_professor_can_override_the_level_a_share_suggests() -> None:
    # 20% suggests hard; the professor knows better. The share is kept for reference.
    assert rating_values(20, "medium") == {"percent_correct": 20.0, "difficulty": "medium", "basis": "rated"}


def test_a_level_alone_is_the_professors_own_rating() -> None:
    assert rating_values(None, "medium") == {"percent_correct": None, "difficulty": "medium", "basis": "rated"}


def test_no_value_clears_the_rating() -> None:
    assert rating_values(None, None) == {"percent_correct": None, "difficulty": None, "basis": None}


def test_an_unknown_level_is_refused() -> None:
    with pytest.raises(ValueError):
        rating_values(None, "extreme")
    with pytest.raises(ValueError):
        rating_values(50, "extreme")


def test_an_overridden_question_is_shown_with_both_facts() -> None:
    rows = [_row("a", "4", "hard", basis="rated", percent=40, prompt="Q")]
    calibration = build_calibration(rows, {"a": "A"})
    assert calibration is not None
    assert calibration.average_percent["hard"] is None  # only measured shares make an average
    assert "40% answered correctly, but the professor rates it hard" in render_calibration(calibration, _Framer())


def test_predicted_questions_are_not_evidence() -> None:
    assert has_evidence({"difficulty": "hard", "basis": "measured"})
    assert has_evidence({"difficulty": "easy", "basis": "rated"})
    assert not has_evidence({"difficulty": "hard", "basis": "predicted"})
    assert not has_evidence({"difficulty": None, "basis": None})


def _row(exam: str, label: str, level: str, basis: str = "measured", percent: float | None = None, prompt: str = "Q") -> dict:
    return {
        "rated_exam_id": exam,
        "label": label,
        "prompt": prompt,
        "question_type": "mcq",
        "topic": "t",
        "difficulty": level,
        "basis": basis,
        "percent_correct": percent,
    }


def test_no_evidence_means_no_calibration() -> None:
    rows = [_row("a", "1", "hard", basis="predicted")]
    assert build_calibration(rows, {"a": "Midterm"}) is None
    assert render_calibration(None, _Framer()) == ""


def test_calibration_counts_and_averages_only_evidence() -> None:
    rows = [
        _row("a", "1", "easy", percent=90),
        _row("a", "2", "easy", percent=80),
        _row("a", "3", "hard", percent=10),
        _row("a", "4", "medium", basis="rated"),
        _row("a", "5", "hard", basis="predicted"),
    ]
    calibration = build_calibration(rows, {"a": "Midterm"})
    assert calibration is not None
    assert calibration.counts == {"easy": 2, "medium": 1, "hard": 1}
    assert calibration.measured == 3
    assert calibration.rated == 1
    assert calibration.average_percent == {"easy": 85.0, "medium": None, "hard": 10.0}


def test_examples_are_spread_over_exams_and_capped() -> None:
    rows = [_row("a", str(i), "easy", percent=85, prompt=f"a{i}") for i in range(10)]
    rows += [_row("b", str(i), "easy", percent=85, prompt=f"b{i}") for i in range(10)]
    calibration = build_calibration(rows, {"a": "A", "b": "B"})
    assert calibration is not None
    shown = calibration.examples["easy"]
    assert len(shown) == EXAMPLES_PER_LEVEL
    assert {example.exam for example in shown} == {"A", "B"}


def test_measured_examples_come_before_rated_ones() -> None:
    rows = [_row("a", "1", "hard", basis="rated"), _row("a", "2", "hard", percent=15)]
    calibration = build_calibration(rows, {"a": "A"})
    assert calibration is not None
    assert [example.label for example in calibration.examples["hard"]] == ["2", "1"]


def test_prompt_text_states_the_scale_and_frames_the_examples_as_data() -> None:
    rows = [_row("a", "3", "hard", percent=22, prompt="Derive the bound\n   and explain.")]
    calibration = build_calibration(rows, {"a": "Midterm 2025"})
    text = render_calibration(calibration, _Framer())
    assert "DIFFICULTY CALIBRATION" in text
    assert "75% or more" in text
    assert "<<rated_questions|" in text
    assert "22% of students answered correctly" in text
    assert "Derive the bound and explain." in text  # whitespace tidied onto one line
    assert "Midterm 2025, question 3" in text


def test_clip_cuts_long_text_with_an_ellipsis() -> None:
    assert clip("a  b\nc", 10) == "a b c"
    assert clip("x" * 50, 10) == "x" * 9 + "…"


def test_summary_counts_levels_and_predictions_apart() -> None:
    rows = [
        _row("a", "1", "easy", percent=90),
        _row("a", "2", "hard", basis="rated"),
        _row("a", "3", "medium", basis="predicted"),
        {"difficulty": None, "basis": None},
    ]
    assert summarize(rows) == {"questions": 2, "easy": 1, "medium": 0, "hard": 1, "predicted": 1}
