"""Request and response bodies for rated exams (JSON in camelCase)."""

from typing import Literal

from pydantic import Field

from app.schemas.common import ApiModel

Level = Literal["easy", "medium", "hard"]
Basis = Literal["measured", "rated", "predicted"]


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
    """One question's rating: the share of students who got it right, or a level. Both empty clears it."""

    question_id: str
    percent_correct: float | None = Field(default=None, ge=0, le=100)
    difficulty: Level | None = None


class SaveRatingsIn(ApiModel):
    ratings: list[QuestionRatingIn] = Field(max_length=500)


class CreateRatedExamIn(ApiModel):
    document_id: str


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
