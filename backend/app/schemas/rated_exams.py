"""Request and response bodies for rated exams (JSON in camelCase)."""

from typing import Annotated, Literal

from pydantic import Field

from app.schemas.common import ApiModel

Level = Literal["easy", "medium", "hard"]
Basis = Literal["measured", "rated", "predicted"]
# What the professor enters for one choice: a number of students or a share of them.
ChoiceCount = Annotated[float, Field(ge=0, le=1_000_000)]


class RatedChoiceOut(ApiModel):
    """One answer choice of a rated multiple-choice question."""

    id: str
    # Known for a question ProfPilot wrote; for a previous exam only the letter is (its text is in the prompt).
    text: str | None = None
    # Whether it is the key: null when unknown.
    correct: bool | None = None
    # For a wrong choice of a question ProfPilot wrote: the student error its writer named behind it.
    error: str | None = None


class RatedQuestionOut(ApiModel):
    id: str
    position: int
    label: str
    prompt: str
    question_type: str | None
    marks: float | None
    topic: str | None
    percent_correct: float | None
    difficulty: Level | None
    basis: Basis | None
    # For a question ProfPilot wrote: the level it expected, kept once the professor enters how students did.
    predicted_difficulty: Level | None = None
    # For multiple choice: its choices, and what the professor entered for each (by choice id), if anything.
    choices: list[RatedChoiceOut] | None = None
    choice_counts: dict[str, float] | None = None


class RatedExamOut(ApiModel):
    id: str
    course_id: str
    origin: Literal["uploaded", "generated"]
    document_id: str | None
    assessment_id: str | None
    title: str
    questions: list[RatedQuestionOut]
    # How many questions carry evidence (measured or rated), and how many still wait for the professor.
    rated_count: int
    predicted_count: int
    unrated_count: int


class QuestionRatingIn(ApiModel):
    """One question's rating: the share of students who got it right, or a level. Both empty clears it.

    choice_counts, for multiple choice: how many students (or what share) picked each choice, by choice id. Left
    out, what was saved stays; null or empty clears it."""

    question_id: str
    percent_correct: float | None = Field(default=None, ge=0, le=100)
    difficulty: Level | None = None
    choice_counts: dict[str, ChoiceCount] | None = Field(default=None, max_length=26)


class SaveRatingsIn(ApiModel):
    ratings: list[QuestionRatingIn] = Field(max_length=500)


class CreateRatedExamIn(ApiModel):
    document_id: str


DefinitionText = Annotated[str, Field(min_length=1, max_length=1000)]


class LevelDefinitionsIn(ApiModel):
    """The professor's own words for what each level means in the course."""

    easy: DefinitionText
    medium: DefinitionText
    hard: DefinitionText


class LevelDefinitionsOut(ApiModel):
    course_id: str
    easy: str
    medium: str
    hard: str
    # Who wrote the version shown: ProfPilot ("ai") or the professor, and what ProfPilot wrote it from.
    source: Literal["ai", "professor"]
    written_from: Literal["ratings", "material"] | None
    updated_at: str | None


class CalibrationSummaryOut(ApiModel):
    """What a course's rated exams add up to, for the generation page's checkbox."""

    course_id: str
    exams: int
    questions: int
    easy: int
    medium: int
    hard: int
    # Questions whose level is only ProfPilot's own expectation: not counted above.
    predicted: int
