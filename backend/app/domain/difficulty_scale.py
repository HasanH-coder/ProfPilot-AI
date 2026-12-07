"""What easy, medium and hard mean: the share of students who answer a question correctly.

One definition for the whole app, so a professor's own results and the AI's labels speak the same
language. The cut-offs follow ProfPilot's difficulty plan:

- easy:   75% or more of the students get the question right (about 3 in 4 or more)
- medium: from 33% up to (not including) 75% (about 1 in 3 up to 3 in 4)
- hard:   under 33% (fewer than about 1 in 3)

For a question worth several marks, "got it right" means the class's average mark as a share of the
question's marks, which is what a professor reads off a grade sheet.

Pure code (no AI, no database) so every part of the app, and its tests, can rely on it.
"""

from typing import Literal

Level = Literal["easy", "medium", "hard"]
LEVELS: tuple[Level, ...] = ("easy", "medium", "hard")

# 75% and above is easy; below 33% is hard; everything between is medium.
EASY_AT_LEAST = 75.0
HARD_BELOW = 33.0

# Where a level's typical question sits, for showing a professor a sensible starting value or an
# estimate when a question was only given a level (never used to claim a measurement).
TYPICAL_PERCENT: dict[Level, float] = {"easy": 85.0, "medium": 55.0, "hard": 20.0}

LEVEL_RANGES: dict[Level, str] = {
    "easy": f"{EASY_AT_LEAST:g}% or more of students answer it correctly",
    "medium": f"{HARD_BELOW:g}% to under {EASY_AT_LEAST:g}% of students answer it correctly",
    "hard": f"under {HARD_BELOW:g}% of students answer it correctly",
}

# How trustworthy a label is, strongest first. Only the first two describe real students.
#   measured:  the professor entered the share of students who got it right
#   rated:     the professor said which level it is, from experience
#   predicted: ProfPilot's own expectation for an exam it wrote; nobody has checked it yet
BASES = ("measured", "rated", "predicted")
Basis = Literal["measured", "rated", "predicted"]
EVIDENCE_BASES: tuple[Basis, ...] = ("measured", "rated")


def validate_percent(percent: float) -> float:
    """The percentage as a number from 0 to 100, or ValueError."""
    if isinstance(percent, bool) or not isinstance(percent, int | float) or percent != percent:
        raise ValueError("The percentage must be a number.")
    if percent < 0 or percent > 100:
        raise ValueError("The percentage must be between 0 and 100.")
    return float(percent)


def level_for_percent(percent: float) -> Level:
    """The level of a question that this share (0-100) of students answered correctly."""
    value = validate_percent(percent)
    if value >= EASY_AT_LEAST:
        return "easy"
    if value < HARD_BELOW:
        return "hard"
    return "medium"


def level_for_ratio(correct: float, total: float) -> Level:
    """The level from counts: `correct` students (or marks) out of `total`."""
    if total <= 0:
        raise ValueError("The total must be above zero.")
    return level_for_percent(100 * correct / total)


def describe_scale() -> str:
    """The scale as one sentence, for prompts and screens."""
    return f"Easy: {LEVEL_RANGES['easy']}. Medium: {LEVEL_RANGES['medium']}. Hard: {LEVEL_RANGES['hard']}."
