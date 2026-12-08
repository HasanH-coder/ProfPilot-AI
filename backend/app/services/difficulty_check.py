"""The difficulty check: each question of an exam compared, one by one, with the professor's rated questions.

A question's planned level is the writer's aim, and AI-written questions tend to come out easier than intended. So
the light model compares each question with a few of the course's rated questions of every level (the ones whose
difficulty the professor's students showed), "harder, easier or about the same?" each, without seeing either
side's level. Code then places the question on the course's scale (domain/difficulty_ranking.py). A question its
comparisons place away from its planned level is reported to the professor, who decides: it is never changed.

A comparison that fails (the AI is busy, its reply is unusable) leaves that question unchecked; it never stops the
quality check.
"""

import logging
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel

from app.ai.openai_service import OpenAIService, Usage, gather_limited
from app.ai.prompts import DataFramer, difficulty_comparison_instructions
from app.core.config import settings
from app.core.errors import AppError
from app.domain.calibration import Example
from app.domain.difficulty_ranking import Verdict, off_level, placement
from app.domain.difficulty_scale import LEVELS, TYPICAL_PERCENT, Level
from app.services.rated_exams import question_text

logger = logging.getLogger("profpilot.difficulty_check")

# Fewer rated questions than this place nothing reliably.
MIN_REFERENCES = 3


class Judgement(BaseModel):
    reference: int
    verdict: Literal["harder", "easier", "same"]


class Comparison(BaseModel):
    judgements: list[Judgement]


def comparison_problems(result: Comparison, count: int) -> list[str]:
    numbers = sorted(judgement.reference for judgement in result.judgements)
    if numbers != list(range(1, count + 1)):
        return [f"Give exactly one judgement for each earlier question, numbered 1 to {count}."]
    return []


def reference_share(example: Example) -> float:
    """A rated question's share of students correct: measured, or typical of the level the professor gave it."""
    return example.percent if example.basis == "measured" and example.percent is not None else TYPICAL_PERCENT[example.level]


def describe(planned: str, levels: frozenset[Level]) -> str:
    """How a question placed at `levels` differs from its planned level, for the professor."""
    side = off_level(planned, levels)
    return (
        f"is set {planned}, but compared one by one with your rated questions it reads as "
        f"{' or '.join(sorted(levels, key=LEVELS.index))}: {side} than planned. Make it "
        f"{'harder' if side == 'easier' else 'easier'}, or change its difficulty to match."
    )


class DifficultyCheck:
    def __init__(self, ai: OpenAIService, usage: Usage, framer: DataFramer) -> None:
        self.ai = ai
        self.usage = usage
        self.framer = framer

    async def misplaced(
        self, questions: Sequence[dict[str, Any]], references: Sequence[Example], cases: Sequence[str] = ()
    ) -> dict[int, frozenset[Level]]:
        """The questions (by index) whose comparisons place them away from their planned difficulty, with the
        levels they place them at. `cases`: the case text each question builds on, if any."""
        if not questions or len(references) < MIN_REFERENCES:
            return {}
        listing = "\n\n".join(
            self.framer.block("rated_question", f"earlier question {number}", example.prompt)
            for number, example in enumerate(references, start=1)
        )
        # The same for every question of the exam: cached after the first request.
        instructions = difficulty_comparison_instructions(self.framer) + "\n\nTHE EARLIER QUESTIONS\n" + listing
        shares = [reference_share(example) for example in references]

        async def place(index: int) -> frozenset[Level] | None:
            case = cases[index] if index < len(cases) else ""
            text = (f"{case}\n\n" if case else "") + question_text(questions[index])
            try:
                result = await self.ai.parse(
                    purpose="compare_difficulty",
                    instructions=instructions,
                    input="THE NEW QUESTION\n"
                    + self.framer.block("new_question", "new question", text)
                    + "\n\nCompare it with each earlier question now.",
                    schema=Comparison,
                    effort="low",
                    verbosity="low",
                    max_output_tokens=4_000,
                    validate=lambda result: comparison_problems(result, len(references)),
                    usage=self.usage,
                    model=settings.light_model,
                    cache_key=self.framer.cache_key("difficulty"),
                )
            except AppError as error:
                logger.info("A question's difficulty couldn't be compared (%s)", error.code)
                return None
            judgements: list[tuple[float, Verdict]] = [
                (shares[judgement.reference - 1], judgement.verdict) for judgement in result.judgements
            ]
            return placement(judgements)

        placed = await gather_limited(settings.max_concurrent_generation_calls, [place(i) for i in range(len(questions))])
        return {
            index: levels
            for index, levels in enumerate(placed)
            if levels is not None and off_level(questions[index].get("difficulty") or "", levels)
        }
