"""A professor's rated questions, turned into what the AI is shown about difficulty.

Pure code: no database, no AI. The service loads rated questions and hands their rows here.

Only questions with evidence of how this professor's students perform (a measured share of students
who got them right, or the professor's own level) are ever shown to the AI as examples. Questions
whose level is only ProfPilot's own expectation (basis "predicted") never are, because an AI
calibrated on its own guesses would only learn to agree with itself.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.domain.difficulty_scale import (
    EVIDENCE_BASES,
    LEVELS,
    TYPICAL_PERCENT,
    Level,
    describe_scale,
    level_for_percent,
    validate_percent,
)

# Examples shown per level, and how much of each question is shown.
EXAMPLES_PER_LEVEL = 4
EXAMPLE_CHARACTERS = 420
# Maximum question text sent for difficulty comparisons.
COMPARISON_CHARACTERS = 1500


class Framer(Protocol):
    def block(self, kind: str, label: str, content: str) -> str: ...


def clip(text: str, limit: int) -> str:
    """The text on one tidy run, cut at `limit` characters with an ellipsis when it was longer."""
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def rating_values(percent_correct: float | None, difficulty: str | None) -> dict[str, Any]:
    """The columns that record one rating, whatever the professor gave.

    - A share of students alone: the level follows from it by the shared scale ("measured").
    - A share and the same level: also "measured".
    - A share and a different level: the professor's own call wins; the share is kept for reference ("rated").
    - A level alone: the professor's own rating ("rated").
    - Neither: the rating is cleared.

    Raises ValueError for a share outside 0-100 or a level that isn't easy, medium or hard.
    """
    if difficulty is not None and difficulty not in LEVELS:
        raise ValueError("The level must be easy, medium or hard.")
    if percent_correct is not None:
        percent = round(validate_percent(percent_correct), 2)
        computed = level_for_percent(percent)
        if difficulty is None or difficulty == computed:
            return {"percent_correct": percent, "difficulty": computed, "basis": "measured"}
        return {"percent_correct": percent, "difficulty": difficulty, "basis": "rated"}
    if difficulty is not None:
        return {"percent_correct": None, "difficulty": difficulty, "basis": "rated"}
    return {"percent_correct": None, "difficulty": None, "basis": None}


def has_evidence(row: Mapping[str, Any]) -> bool:
    """Whether this question says something about how real students perform."""
    return row.get("difficulty") in LEVELS and row.get("basis") in EVIDENCE_BASES


@dataclass(frozen=True)
class Example:
    exam: str
    label: str
    prompt: str
    level: Level
    basis: str
    percent: float | None
    question_type: str | None
    topic: str | None


@dataclass(frozen=True)
class Calibration:
    """What the professor's rated exams say about difficulty for their students."""

    exams: int
    measured: int
    rated: int
    counts: dict[Level, int]
    # Average share of students correct among the measured questions of each level.
    average_percent: dict[Level, float | None]
    examples: dict[Level, list[Example]] = field(default_factory=dict)

    @property
    def questions(self) -> int:
        return self.measured + self.rated


def _closest_to_typical(rows: list[dict[str, Any]], level: Level) -> list[dict[str, Any]]:
    """Measured questions first, nearest the middle of their band first (the clearest examples)."""

    def key(row: dict[str, Any]) -> tuple[int, float]:
        measured = row.get("basis") == "measured"
        percent = row.get("percent_correct")
        distance = abs(float(percent) - TYPICAL_PERCENT[level]) if percent is not None else 0.0
        return (0 if measured else 1, distance)

    return sorted(rows, key=key)


def build_calibration(
    rows: Iterable[Mapping[str, Any]], exam_titles: Mapping[str, str], *, characters: int = EXAMPLE_CHARACTERS
) -> Calibration | None:
    """The calibration from rated question rows (any basis), or None when none has evidence.

    Each row needs rated_exam_id, label, prompt, difficulty, basis, percent_correct, question_type and
    topic. Examples are spread over the exams (round robin), so one long exam doesn't speak for all, and
    each shows at most `characters` of its question.
    """
    evidence = [dict(row) for row in rows if has_evidence(row)]
    if not evidence:
        return None
    by_level: dict[Level, list[dict[str, Any]]] = defaultdict(list)
    for row in evidence:
        by_level[row["difficulty"]].append(row)

    counts = {level: len(by_level.get(level, [])) for level in LEVELS}
    average: dict[Level, float | None] = {}
    for level in LEVELS:
        shares = [
            float(row["percent_correct"])
            for row in by_level.get(level, [])
            if row.get("basis") == "measured" and row.get("percent_correct") is not None
        ]
        average[level] = round(sum(shares) / len(shares), 1) if shares else None

    examples: dict[Level, list[Example]] = {}
    for level in LEVELS:
        per_exam: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in _closest_to_typical(by_level.get(level, []), level):
            per_exam[row["rated_exam_id"]].append(row)
        picked: list[dict[str, Any]] = []
        queues = [per_exam[key] for key in sorted(per_exam)]
        while queues and len(picked) < EXAMPLES_PER_LEVEL:
            for queue in list(queues):
                picked.append(queue.pop(0))
                if not queue:
                    queues.remove(queue)
                if len(picked) == EXAMPLES_PER_LEVEL:
                    break
        examples[level] = [
            Example(
                exam=exam_titles.get(row["rated_exam_id"], "a previous exam"),
                label=str(row.get("label") or ""),
                prompt=clip(row.get("prompt") or "", characters),
                level=level,
                basis=row["basis"],
                percent=float(row["percent_correct"]) if row.get("percent_correct") is not None else None,
                question_type=row.get("question_type"),
                topic=row.get("topic"),
            )
            for row in picked
        ]

    return Calibration(
        exams=len({row["rated_exam_id"] for row in evidence}),
        measured=sum(1 for row in evidence if row["basis"] == "measured"),
        rated=sum(1 for row in evidence if row["basis"] == "rated"),
        counts=counts,
        average_percent=average,
        examples=examples,
    )


def _example_line(example: Example) -> str:
    if example.percent is not None and example.basis == "measured":
        evidence = f"{example.percent:g}% of students answered correctly"
    elif example.percent is not None:
        evidence = f"{example.percent:g}% answered correctly, but the professor rates it {example.level}"
    else:
        evidence = "rated by the professor"
    bits = [part for part in (example.question_type, example.topic) if part]
    where = f"{example.exam}, question {example.label}" + (f" ({'; '.join(bits)})" if bits else "")
    return f"- [{example.level.upper()} · {evidence}] {where}: {example.prompt}"


def render_calibration(calibration: Calibration | None, framer: Framer) -> str:
    """The calibration for a prompt: the scale, what the professor's results show, and examples.

    The examples come from the professor's uploaded exams, so they are framed as data. Empty text when
    the professor has no rated exams (the caller then says nothing about it)."""
    if calibration is None:
        return ""
    lines = [
        "DIFFICULTY CALIBRATION (how this professor's own students performed)",
        "For this professor, difficulty is measured by results, not by feel: " + describe_scale(),
        f"The professor rated {calibration.questions} questions from {calibration.exams} of their exams "
        f"({calibration.measured} from the share of students who got them right, {calibration.rated} from their "
        "own experience of the class): " + ", ".join(f"{calibration.counts[level]} {level}" for level in LEVELS) + ".",
    ]
    measured_lines = [
        f"{level} questions were answered correctly by {calibration.average_percent[level]:g}% of students on average"
        for level in LEVELS
        if calibration.average_percent[level] is not None
    ]
    if measured_lines:
        lines.append("Where the share was measured: " + "; ".join(measured_lines) + ".")
    lines.append(
        "Use these questions as the reference for what easy, medium and hard mean for THESE students. When you plan, "
        "write or check a question, compare how much it asks of students (the steps, the ideas to connect, how new "
        "the situation is) with the examples of each level, and choose the level whose examples it resembles. Where "
        "they disagree with the generic scoring, follow the professor's results. Never copy them, and never make a "
        "question harder by length, tricks or obscure facts."
    )
    blocks: list[str] = []
    for level in LEVELS:
        chosen = calibration.examples.get(level) or []
        if not chosen:
            continue
        blocks.append(f"{level.upper()} examples:\n" + "\n".join(_example_line(example) for example in chosen))
    if blocks:
        lines.append(framer.block("rated_questions", "the professor's rated questions", "\n\n".join(blocks)))
    return "\n".join(lines)


class Definitions(Protocol):
    easy: str
    medium: str
    hard: str


def render_level_definitions(definitions: Definitions | None, framer: Framer) -> str:
    """What each level means in the course, in the professor's (or ProfPilot's first) words, for a prompt.
    The text may be the professor's own, so it is framed as data. Empty when the course has none."""
    if definitions is None:
        return ""
    text = "\n".join(f"{level.upper()}: {' '.join(getattr(definitions, level).split())}" for level in LEVELS)
    return (
        "WHAT THE LEVELS MEAN IN THIS COURSE (the professor's definitions of easy, medium and hard: the kind of "
        "question each level is for their students). Follow them whenever you choose, plan, write or check a "
        "question's level; the share of students expected to answer correctly still places each level.\n"
        + framer.block("level_definitions", "what the levels mean in this course", text)
    )


def summarize(rows: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """Counts for the generation page: how many questions carry evidence, per level, and how many are only predicted."""
    counts = {"questions": 0, "easy": 0, "medium": 0, "hard": 0, "predicted": 0}
    for row in rows:
        if has_evidence(row):
            counts["questions"] += 1
            counts[row["difficulty"]] += 1
        elif row.get("basis") == "predicted":
            counts["predicted"] += 1
    return counts
