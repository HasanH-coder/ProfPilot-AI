"""Multiple-choice item-writing flaws, found in code, and the order of a question's choices.

Two jobs, both without AI:

- `arrange_choices`: the order of the choices of a multiple-choice question the AI has just written (before
  its key exists). Language models put the correct answer in the middle positions far more often than
  chance (in ProfPilot's own exams: A 15%, B 29%, C 35%, D 21%), which a test-wise student can exploit.
  Shuffling the choices makes every position equally likely, and `answer_positions` spreads an exam's
  intended answers evenly over the letters, so no letter holds most of them by chance. Numeric choices go in
  increasing order instead (the usual item-writing advice), and choices that refer to one another ("all of the above", "A and B",
  "I and II") keep the order the writer gave them. So do choices with a natural reading order: "True" before
  "False", and a scale ("Increases a lot", "Increases a little", "Stays the same"). "Cannot be determined"
  and the like go last.

- `mcq_flaws`: the classic item-writing flaws that let a student find the answer without knowing it, or
  that make a question harder to read than it should be (Haladyna, Downing & Rodriguez's guidelines, and
  the rule-based checks of Moore et al.). Each is reported to the professor, never fixed silently: some
  are deliberate, and only the professor knows which.
"""

import hashlib
import random
import re
from dataclasses import dataclass
from typing import Any

from app.schemas.ai import ChoiceOut, QuestionContent

# -----------------------------------------------------------------------------
# The order of the choices
# -----------------------------------------------------------------------------

# A choice that points at other choices, or a stem that names a choice by its letter: moving them would
# break the reference.
_CROSS_REFERENCE = re.compile(
    r"\b(all|none|both|neither|any|each)\s+of\s+(the\s+)?(above|these|them|those|the\s+(other\s+)?(choices|options))\b"
    r"|\b(choices?|options?|answers?)\s*\(?[A-H]\)?(?![A-Za-z])"
    r"|(?<![A-Za-z])[A-H]\s*(,|and|or|&|nor)\s*[A-H](?![A-Za-z])",
    re.IGNORECASE,
)
_NAMES_A_CHOICE = re.compile(r"\b(choices?|options?)\s*\(?[A-H]\)?(?![A-Za-z])", re.IGNORECASE)
# Statement combinations ("I and II only", "1 and 3", "(i) and (iii)") keep their conventional order.
_COMBINATION = re.compile(r"^[\s(]*(i{1,3}|iv|v|vi|[1-6])\)?\s*(only\b|and\b|or\b|&|,)", re.IGNORECASE)
# A plain number, with an optional currency, sign and short unit: "12.5 kg", "$40", "-3", "25%", "$0.75$".
_NUMBER = re.compile(r"^[$€£]?\s*([-−+]?\d[\d,]*(?:\.\d+)?)\s*(%|[A-Za-zµ°/²³]{0,6})\s*$")
# Pairs read in one conventional order: "True" before "False", "Yes" before "No".
_PAIRS = [("true", "false"), ("yes", "no"), ("correct", "incorrect"), ("agree", "disagree")]
# A short choice on a scale of change ("Increases a lot", "It stays the same", "Decreases"): three or more of
# them are a scale, kept in the order the writer gave it.
_SCALE = re.compile(
    r"^(?:(?:it|they|the\s+\w+)\s+)?(?:increases?|decreases?|stays?|remains?|is\s+unchanged|unchanged|doubles?"
    r"|halves|rises?|falls?|grows?|shrinks?|higher|lower|more|less|larger|smaller|no\s+change)\b",
    re.IGNORECASE,
)
_SCALE_WORDS = 6
# A choice that answers "none of the specific answers fits": read last, as students expect.
_CATCH_ALL = re.compile(
    r"^(?:it\s+)?(?:cannot|can't|can\s+not)\s+be\s+(?:determined|calculated|known|found)"
    r"|^(?:there\s+is\s+)?(?:not\s+enough|insufficient)\s+(?:information|data)"
    r"|^it\s+depends\b",
    re.IGNORECASE,
)


def _natural_order(texts: list[str]) -> list[int] | None:
    """An order the choices must be read in, when they have one: a true/false-style pair, or a scale."""
    lowered = [text.strip().rstrip(".").lower() for text in texts]
    for first, second in _PAIRS:
        if sorted(lowered) == sorted([first, second]):
            return [lowered.index(first), lowered.index(second)]
    scale = [bool(_SCALE.match(text.strip())) and len(text.split()) <= _SCALE_WORDS for text in texts]
    if sum(scale) >= 3 and sum(scale) >= len(texts) - 1:
        return list(range(len(texts)))
    return None


def _number(text: str) -> tuple[float, str] | None:
    cleaned = text.strip().strip("$").strip()
    match = _NUMBER.match(cleaned)
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", "").replace("−", "-")), match.group(2).lower()
    except ValueError:
        return None


def _keeps_order(prompt: str, texts: list[str]) -> bool:
    if _NAMES_A_CHOICE.search(prompt):
        return True
    return any(_CROSS_REFERENCE.search(text) for text in texts) or sum(bool(_COMBINATION.match(t)) for t in texts) >= 2


def _rng(content: QuestionContent) -> random.Random:
    """A shuffle that depends only on the question, so the same question is always arranged the same way."""
    seed = hashlib.sha256((content.prompt + "\x00" + "\x00".join(c.text for c in content.choices or [])).encode())
    return random.Random(seed.digest())


def answer_positions(count: int, choices: int, seed: str) -> list[int]:
    """Where the correct choice goes in each of an exam's `count` multiple-choice questions, by position
    (0 = A): every position equally often (as near as the count allows), in an order that depends only on
    the seed, never three questions running on the same one.

    Shuffling each question on its own makes every position equally likely, but a 20-question exam can still
    come out with most of its answers on one or two letters, which a student guessing one letter exploits.
    """
    if count <= 0 or choices < 2:
        return []
    rng = random.Random(hashlib.sha256(seed.encode()).digest())
    letters = list(range(choices))
    rng.shuffle(letters)  # which positions get the extra questions when the count doesn't divide evenly
    positions = [letters[index % choices] for index in range(count)]
    rng.shuffle(positions)
    for index in range(2, count):
        if positions[index] == positions[index - 1] == positions[index - 2]:
            other = next((later for later in range(index + 1, count) if positions[later] != positions[index]), None)
            if other is not None:
                positions[index], positions[other] = positions[other], positions[index]
    return positions


def arrange_choices(content: QuestionContent, rng: random.Random | None = None, target: int | None = None) -> QuestionContent:
    """The question with its choices in a fair order (see the module docstring). Only a question without
    an answer key is rearranged: a key's text may name a choice by its letter. With a `target` (from
    answer_positions), a shuffled question's intended answer goes to that position, so the exam's answers are
    spread evenly over the letters; a question whose choices keep or follow an order is left as it is."""
    choices = content.choices or []
    if content.type != "mcq" or len(choices) < 2 or content.correct_choice:
        return content
    texts = [choice.text for choice in choices]
    if _keeps_order(content.prompt, texts):
        return content
    natural = _natural_order(texts)
    if natural is not None:
        order = natural
    else:
        # "Cannot be determined" and the like go last; the others are put in order or shuffled.
        last = [index for index, text in enumerate(texts) if _CATCH_ALL.match(text.strip())]
        rest = [index for index in range(len(texts)) if index not in last]
        numbers = {index: _number(texts[index]) for index in rest}
        if len(rest) >= 2 and all(numbers.values()) and len({n[1] for n in numbers.values() if n and n[1]}) <= 1:
            rest.sort(key=lambda index: numbers[index][0])  # type: ignore[index]
        else:
            (rng or _rng(content)).shuffle(rest)
            intended = next((index for index in rest if texts[index] == content.intended_answer), None)
            if target is not None and intended is not None and 0 <= target < len(rest):
                rest.remove(intended)
                rest.insert(target, intended)
        order = rest + last
    ids = [choice.id for choice in choices]
    arranged = content.model_copy(deep=True)
    arranged.choices = [ChoiceOut(id=ids[position], text=texts[index]) for position, index in enumerate(order)]
    return arranged


# -----------------------------------------------------------------------------
# Item-writing flaws
# -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Flaw:
    code: str
    message: str


# Words that make a statement absolute; options that use them are usually wrong, and students know it.
_ABSOLUTE = re.compile(
    r"(?<![-\w])(always|never|guarantee[sd]?|completely|entirely|impossible|absolutely|certainly|invariably|"
    r"in all cases|under any circumstances|in every case|cannot ever|no exceptions?)(?![-\w])",
    re.IGNORECASE,
)
_ALL_ABOVE = re.compile(r"\ball\s+of\s+(the\s+)?(above|these)\b", re.IGNORECASE)
_NONE_ABOVE = re.compile(r"\bnone\s+of\s+(the\s+)?(above|these)\b", re.IGNORECASE)
# A negative question: "Which is NOT…", "All of these EXCEPT", "Which statement is false?", "least likely".
_NEGATIVE = re.compile(
    r"\b(which|what)\b[^?]*?\b((?:is|are|does|do|would|could|should|was|were)\s+not|except|false|incorrect|least)\b"
    r"|\b(except)\b[^.?!]*\?\s*$",
    re.IGNORECASE,
)
# Not a negative question: "at least", "whether or not", "false positives" (a term).
_NOT_NEGATIVE = re.compile(
    r"\b(whether or not|not only|if not|or not|at least|false (positive|negative|alarm|discover)\w*)\b", re.IGNORECASE
)
_EMPHASIS = re.compile(
    r"\*\*?(not|except|false|incorrect|least)\*?\*|_(not|except|false|incorrect|least)_|\b(NOT|EXCEPT|FALSE|INCORRECT|LEAST)\b"
)
_ARTICLE_END = re.compile(r"\b(a|an)\s*(_+|\.\.\.|…)?\s*[:?]?\s*$", re.IGNORECASE)
_STATEMENT = re.compile(r"(?<![A-Za-z])(i{1,3}|iv|vi?|[1-6])(?![A-Za-z0-9])", re.IGNORECASE)
_WORD = re.compile(r"[a-z][a-z'-]+")
_STOPWORDS = frozenset(
    "about above after again against among because been before being below between both cannot could does doing "
    "during each either every from further have having into itself more most much must neither other others "
    "ought same should since some such than that their theirs them then there these they this those through "
    "under until upon very what when where which while whom whose will with within without would your which "
    "following correct statement statements best describes answer option options choice choices true false "
    "question students student given value values".split()
)
# The correct choice is this much longer than every other one (Moore et al.'s rule: the longest distractor
# is under 80% of the key's length), and by at least _LONGER_BY characters, so short choices aren't flagged.
_LONGEST_RATIO = 1.25
_LONGER_BY = 10


def _words(text: str) -> set[str]:
    return {word for word in _WORD.findall(text.lower()) if len(word) >= 7 and word not in _STOPWORDS}


def _question_sentence(prompt: str) -> str:
    """The sentence that asks the question: the last one ending in '?', else the stem's last sentence.
    A scenario before it may say 'not' freely."""
    sentences = [s.strip() for s in re.split(r"(?<=[.?!])\s+|\n+", prompt) if s.strip()]
    asked = [s for s in sentences if s.endswith("?")]
    return (asked or sentences or [""])[-1]


def _normalized(text: str) -> str:
    return re.sub(r"[\s.,;:]+", " ", text.lower()).strip()


def _statements(text: str) -> frozenset[str] | None:
    """The statements a combination choice names ("I and III" → {"i", "iii"}), or None for another choice."""
    rest = _STATEMENT.sub(" ", text)
    if re.sub(r"\b(only|and|or|both|all|statements?|options?|&)\b|[\s,()]", "", rest, flags=re.I):
        return None
    found = frozenset(match.lower() for match in _STATEMENT.findall(text))
    return found or None


def _converges(choices: dict[str, str], correct: str) -> bool:
    """Combination choices where the correct one is the one sharing the most statements with the others:
    a student who picks the statements most choices name finds it without knowing why."""
    sets = {cid: _statements(text) for cid, text in choices.items()}
    if correct not in sets or sum(1 for s in sets.values() if s) < 3 or sets[correct] is None:
        return False
    counts: dict[str, int] = {}
    for found in sets.values():
        for statement in found or ():
            counts[statement] = counts.get(statement, 0) + 1
    scores = {cid: sum(counts[s] for s in found) / len(found) for cid, found in sets.items() if found}
    best = max(scores.values())
    return scores[correct] == best and sum(1 for score in scores.values() if score == best) == 1


def mcq_flaws(row: dict[str, Any]) -> list[Flaw]:
    """The item-writing flaws of one multiple-choice question as stored. Flaws that depend on the answer
    are only checked once the question has a key."""
    if row.get("type") != "mcq" or not row.get("choices"):
        return []
    choices = {choice["id"]: choice["text"] or "" for choice in row["choices"]}
    prompt = row.get("prompt") or ""
    flaws: list[Flaw] = []

    if any(_ALL_ABOVE.search(text) for text in choices.values()):
        flaws.append(Flaw("all_of_the_above", "uses 'all of the above', which students can find by spotting two true choices"))
    if any(_NONE_ABOVE.search(text) for text in choices.values()):
        flaws.append(Flaw("none_of_the_above", "uses 'none of the above', which tests what students know isn't the answer"))
    negative = _NEGATIVE.search(_NOT_NEGATIVE.sub(" ", _question_sentence(prompt)))
    if negative and not _EMPHASIS.search(prompt):
        word = (negative.group(2) or negative.group(3) or "").lower().split()[-1]
        flaws.append(Flaw("negative_stem", f"asks a negative question ('{word}') without making the negative stand out"))
    normalized = [_normalized(text) for text in choices.values()]
    if len(set(normalized)) < len(normalized):
        flaws.append(Flaw("duplicate_choices", "has two choices that say the same thing"))
    article = _ARTICLE_END.search(prompt)
    if article:
        vowel = [bool(re.match(r"[aeiou]", text.strip(), re.I)) for text in choices.values()]
        if (article.group(1).lower() == "an") != all(vowel) and any(vowel) != all(vowel):
            flaws.append(Flaw("grammatical_cue", f"ends with '{article.group(1)}', which fits only some of the choices"))

    correct = (row.get("correct_choice") or "").strip().upper()
    if correct not in choices:
        return flaws
    answer = choices[correct]
    others = [text for cid, text in choices.items() if cid != correct]
    longest_other = max((len(text) for text in others), default=0)
    if len(answer) >= _LONGEST_RATIO * longest_other and len(answer) - longest_other >= _LONGER_BY:
        flaws.append(Flaw("longest_correct", "its correct choice is clearly the longest, a cue students learn to use"))
    absolute = [text for text in others if _ABSOLUTE.search(text)]
    if absolute and not _ABSOLUTE.search(answer):
        word = _ABSOLUTE.search(absolute[0]).group(0)  # type: ignore[union-attr]
        flaws.append(
            Flaw("absolute_terms", f"only wrong choices use absolute words such as '{word.lower()}', which gives them away")
        )
    if _converges(choices, correct):
        flaws.append(Flaw("convergence", "its correct choice is the combination that shares the most statements with the others"))
    stem_words = _words(prompt)
    echoed = (stem_words & _words(answer)) - set().union(*(_words(text) for text in others))
    if len(echoed) >= 2:
        flaws.append(
            Flaw("word_repeat", f"only the correct choice repeats words from the stem ({', '.join(sorted(echoed)[:3])})")
        )
    return flaws


def position_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    """How often each position holds the correct choice, over these questions' keyed MCQs."""
    counts: dict[str, int] = {}
    for row in rows:
        ids = [choice["id"] for choice in row.get("choices") or []]
        if row.get("type") == "mcq" and row.get("correct_choice") in ids:
            counts[row["correct_choice"]] = counts.get(row["correct_choice"], 0) + 1
    return dict(sorted(counts.items()))
