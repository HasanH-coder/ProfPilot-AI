"""Where a question sits on a course's difficulty scale, from how it compares with questions of known difficulty.

Pure code: no database, no AI.

A model asked for a question's level barely tracks how students do, but it judges "which of these two is harder?"
more reliably (pairwise judgements beat absolute ones; Kolesnikova et al., 2026). So each new question is compared
with the professor's rated questions, whose share of students correct is known (or typical of their level), one
judgement each: harder, easier or about the same. The question belongs below the shares of the rated questions it
is harder than, above those it is easier than, and at the share of one it is about as hard as; the levels those
shares fall in are the ones it can be at. Judgements rarely agree perfectly, so the place that contradicts the fewest
of them is taken, and none when too many contradict every place (the model was guessing).
"""

from collections.abc import Sequence
from itertools import pairwise
from typing import Literal

from app.domain.difficulty_scale import EASY_AT_LEAST, HARD_BELOW, LEVELS, Level, level_for_percent

Verdict = Literal["harder", "easier", "same"]

# A placement is trusted only when it contradicts at most this share of its judgements.
_MAX_CONTRADICTED = 1 / 3
# The shares of students correct each level covers.
_BANDS: dict[Level, tuple[float, float]] = {
    "hard": (0.0, HARD_BELOW),
    "medium": (HARD_BELOW, EASY_AT_LEAST),
    "easy": (EASY_AT_LEAST, 100.0),
}


def _levels_at(low: float, high: float) -> set[Level]:
    """The levels of a question whose share of students correct is `low` (when `high` is the same), or between them."""
    if low == high:
        return {level_for_percent(low)}
    return {level for level, (start, end) in _BANDS.items() if low < end and high > start}


def _contradicted(judgements: Sequence[tuple[float, Verdict]], low: float, high: float) -> int:
    """How many judgements disagree with the question's share being `low` (when `high` is the same), or between them."""
    return sum(
        1
        for share, verdict in judgements
        # Harder than a question means fewer students correct than its share, so that share is above this place.
        if (verdict == "harder" and share <= low)
        or (verdict == "easier" and share >= high)
        or (verdict == "same" and not share == low == high)
    )


def placement(judgements: Sequence[tuple[float, Verdict]]) -> frozenset[Level] | None:
    """The levels a question can be at, given each rated question's share of students correct and whether the
    question is harder, easier or about the same. None when the judgements contradict each other too much."""
    shares = sorted({share for share, _ in judgements})
    places = [(low, high) for low, high in pairwise([0.0, *shares, 100.0]) if low < high] + [(s, s) for s in shares]
    scored = [(_contradicted(judgements, low, high), low, high) for low, high in places]
    fewest = min(score for score, _, _ in scored)
    if fewest > len(judgements) * _MAX_CONTRADICTED:
        return None
    return frozenset(level for score, low, high in scored if score == fewest for level in _levels_at(low, high))


def off_level(planned: str, levels: frozenset[Level] | None) -> Literal["easier", "harder"] | None:
    """Whether a question placed at `levels` is easier or harder than its planned level: None when it may be at
    that level, when it couldn't be placed, or when it may be on either side of it."""
    if planned not in LEVELS or not levels or planned in levels:
        return None
    sides = {"easier" if LEVELS.index(level) < LEVELS.index(planned) else "harder" for level in levels}
    return sides.pop() if len(sides) == 1 else None
