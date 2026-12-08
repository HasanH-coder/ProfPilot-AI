"""The choices of a rated multiple-choice question, and how many students the professor says picked each.

A choice's share of the answers is its value over the sum of what was entered, so the professor may enter
numbers of students or shares of them. The frontend flags a wrong choice picked by under 5% of students: a
distractor nobody picks does no work (the usual threshold in item analysis).
"""

from collections.abc import Mapping
from typing import Any

# The letters offered for a multiple-choice question of a previous exam whose choices weren't listed.
DEFAULT_CHOICE_IDS = ("A", "B", "C", "D", "E")
MAX_CHOICES = 10


def choice_label(label: str) -> str:
    """A choice's label as a key: "(b)", "b)" and "B." are all "B"."""
    return label.strip().strip("().:]").strip().upper()[:4]


def listed_choices(labels: list[str]) -> list[dict[str, Any]] | None:
    """The choices of a question of a previous exam, from the labels the light model read: each once, in order."""
    ids: list[str] = []
    for label in labels:
        key = choice_label(label)
        if key and key not in ids:
            ids.append(key)
    return [{"id": key} for key in ids[:MAX_CHOICES]] or None


def generated_choices(question: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """The choices of a question ProfPilot wrote, with its key and the student error its writer named behind each
    wrong choice (exam_questions.choice_errors, by choice text). None for any other type."""
    if question.get("type") != "mcq" or not question.get("choices"):
        return None
    key = (question.get("correct_choice") or "").strip().upper()
    intended = question.get("intended_answer")
    errors = question.get("choice_errors") or {}
    choices: list[dict[str, Any]] = []
    for choice in question["choices"]:
        text = choice.get("text")
        # The key once written; before that, the choice its writer meant as correct.
        correct = choice_label(str(choice.get("id", ""))) == key if key else (text == intended if intended else None)
        choices.append(
            {
                "id": choice_label(str(choice.get("id", ""))),
                "text": text,
                "correct": correct,
                "error": None if correct else errors.get(text),
            }
        )
    return choices


def question_choices(row: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """The choices counts may be entered for: those saved, or A to E for a multiple-choice question whose choices
    weren't listed. None for a question that isn't multiple choice."""
    if row.get("choices"):
        return list(row["choices"])
    if row.get("question_type") == "mcq":
        return [{"id": key} for key in DEFAULT_CHOICE_IDS]
    return None


def clean_counts(row: Mapping[str, Any], counts: Mapping[str, float] | None) -> dict[str, float] | None:
    """What is saved of the counts the professor entered for one question: by choice id, in the choices' order,
    whole numbers kept whole. None when nothing (or only zeros) was entered. Raises ValueError for a question that
    isn't multiple choice or a choice it doesn't have."""
    if not counts:
        return None
    choices = question_choices(row)
    if choices is None:
        raise ValueError(f"Question {row.get('label', '')} isn't multiple choice, so it has no choices to count.")
    ids = [choice["id"] for choice in choices]
    given: dict[str, float] = {}
    for label, value in counts.items():
        key = choice_label(label)
        if key not in ids:
            raise ValueError(f"Question {row.get('label', '')} has no choice {label.strip() or '(blank)'}.")
        given[key] = int(value) if float(value).is_integer() else round(float(value), 2)
    if not any(given.values()):
        return None
    return {key: given[key] for key in ids if key in given}
