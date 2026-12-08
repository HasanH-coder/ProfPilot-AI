"""Independent checks of multiple-choice answer keys.

A key written by one AI call is otherwise never compared with anything, and research on AI-written questions
finds about one multiple-choice key in twenty wrong (more than one defensible choice, or a wrong one marked
correct). So every multiple-choice key is checked by a *blind* solve: another call answers the question without
seeing the key (a solver shown a claimed answer tends to agree with it), with the choices in another order (so
the solver's own position preferences don't line up with the writer's).

- The first solve uses the light model, at the same time as the key is written, so it adds no waiting and little
  cost.
- The question's writer recorded the choice it meant as correct (it never saw the key either, which was written
  later). When the first solve or the writer disagrees with the key, the reasoning model solves the question
  again, blind. The key stands when that solve agrees with it.
- When that solve rejects the key too, the key is still saved (the professor decides), with a visible note that
  starts with KEY_DISPUTE; the readiness screen counts these.

A check that fails (the AI is busy, its reply is unusable) never stops a key from being written: the key is
then simply unchecked, as before.
"""

import hashlib
import logging
import random
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.ai.openai_service import Effort, OpenAIService, Usage
from app.ai.prompts import DataFramer, blind_solver_instructions
from app.core.config import settings
from app.core.errors import AppError
from app.services.exam_store import render_question

logger = logging.getLogger("profpilot.key_check")

# The start of the note a disputed key carries in its explanation (read by the readiness screen).
KEY_DISPUTE = "Independent check:"


class BlindAnswer(BaseModel):
    number: int
    choice: str
    more_than_one_defensible: bool


class BlindAnswers(BaseModel):
    answers: list[BlindAnswer]


@dataclass(frozen=True)
class Solve:
    """One blind answer, in the question's own choice ids."""

    choice: str
    ambiguous: bool


def _order(row: dict[str, Any], salt: str) -> list[int]:
    """Another order for the question's choices, fixed for this question and this solve."""
    count = len(row.get("choices") or [])
    order = list(range(count))
    seed = hashlib.sha256(f"{salt}\x00{row.get('id', '')}\x00{row['prompt']}".encode()).digest()
    rng = random.Random(seed)
    for _ in range(4):
        rng.shuffle(order)
        if count < 2 or order != list(range(count)):
            break
    return order


def _shown(row: dict[str, Any], order: list[int]) -> dict[str, Any]:
    """The question as the solver sees it: choices in `order`, relabelled A, B, C…, and no key at all."""
    choices = row["choices"]
    ids = [choice["id"] for choice in choices]
    return {
        "type": row["type"],
        "difficulty": row.get("difficulty", "medium"),
        "points": row.get("points", 1),
        "prompt": row["prompt"],
        "choices": [{"id": ids[position], "text": choices[index]["text"]} for position, index in enumerate(order)],
    }


def check_problems(result: BlindAnswers, shown: list[dict[str, Any]]) -> list[str]:
    problems: list[str] = []
    numbers = list(range(1, len(shown) + 1))
    given = sorted(answer.number for answer in result.answers)
    if given != numbers:
        problems.append("Answer each question exactly once, numbered " + ", ".join(map(str, numbers)) + ".")
    for answer in result.answers:
        if 1 <= answer.number <= len(shown):
            ids = [choice["id"] for choice in shown[answer.number - 1]["choices"]]
            if answer.choice.strip().upper() not in ids:
                problems.append(f"Question {answer.number}: choice must be one of {', '.join(ids)}.")
    return problems


class KeyChecker:
    def __init__(self, ai: OpenAIService, usage: Usage, framer: DataFramer | None = None) -> None:
        self.ai = ai
        self.usage = usage
        self.framer = framer or DataFramer()

    async def solve(
        self,
        rows: Sequence[dict[str, Any]],
        *,
        context: str = "",
        files: Sequence[dict[str, Any]] = (),
        model: str | None = None,
        effort: Effort = "low",
        salt: str = "first",
    ) -> dict[int, Solve]:
        """Blind answers to these MCQs, by index in `rows`, in each question's own choice ids. Empty when
        the solve couldn't be done."""
        if not rows:
            return {}
        orders = [_order(row, salt) for row in rows]
        shown = [_shown(row, order) for row, order in zip(rows, orders, strict=True)]
        listing = "\n\n".join(render_question(row, number, include_key=False) for number, row in enumerate(shown, start=1))
        try:
            result = await self.ai.parse_with_files(
                purpose="check_answer_keys",
                instructions=blind_solver_instructions(self.framer),
                text="\n\n".join(
                    part
                    for part in [
                        context,
                        "THE QUESTIONS (application data)\n" + self.framer.block("questions", "questions", listing),
                        "Answer them now.",
                    ]
                    if part
                ),
                files=list(files),
                schema=BlindAnswers,
                effort=effort,
                max_output_tokens=12_000,
                validate=lambda answers: check_problems(answers, shown),
                usage=self.usage,
                model=model,
            )
        except AppError as error:
            logger.info("An answer-key check couldn't be done (%s)", error.code)
            return {}
        solves: dict[int, Solve] = {}
        for answer in result.answers:
            index = answer.number - 1
            if not 0 <= index < len(rows):
                continue
            # Back to the question's own ids: the solver's letter names a position in its order.
            ids = [choice["id"] for choice in shown[index]["choices"]]
            position = ids.index(answer.choice.strip().upper())
            original = rows[index]["choices"][orders[index][position]]["id"]
            solves[index] = Solve(choice=original, ambiguous=answer.more_than_one_defensible)
        return solves

    async def disputes(
        self,
        rows: Sequence[dict[str, Any]],
        keys: Sequence[str],
        first: dict[int, Solve],
        *,
        intended: Sequence[str | None] = (),
        context: str = "",
        files: Sequence[dict[str, Any]] = (),
    ) -> dict[int, str]:
        """The notes for keys a second blind solve rejects (by index in `rows`), solved again only when doubted:
        when the first, cheap solve (`first`) or the question's writer (`intended`: the choice it meant as
        correct, if known) chose another choice. A key nobody doubted, or that wasn't checked, gets none."""
        doubts = {
            index: [
                (who, choice)
                for who, choice in (
                    ("the question's writer", intended[index] if index < len(intended) else None),
                    ("a first solve", first[index].choice if index in first else None),
                )
                if choice and choice != keys[index]
            ]
            for index in range(len(rows))
        }
        doubtful = [index for index, against in doubts.items() if against]
        if not doubtful:
            return {}
        second = await self.solve(
            [rows[index] for index in doubtful],
            context=context,
            files=files,
            model=settings.reasoning_model,
            effort="medium",
            salt="second",
        )
        notes: dict[int, str] = {}
        for position, index in enumerate(doubtful):
            again = second.get(position)
            if again is None:
                continue
            if again.choice != keys[index]:
                against = [*doubts[index], ("a second solve", again.choice)]
                notes[index] = (
                    f"{KEY_DISPUTE} {' and '.join(who for who, _ in against)}, without seeing this key, chose "
                    f"{' and '.join(sorted({choice for _, choice in against}))}, not {keys[index]}. "
                    "Check which choice is correct."
                )
            elif again.ambiguous:
                notes[index] = f"{KEY_DISPUTE} more than one choice may be defensible. Check the choices."
        logger.info("Answer-key check: %d of %d keys doubted, %d disputed", len(doubtful), len(keys), len(notes))
        return notes
