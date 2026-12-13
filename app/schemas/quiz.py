from datetime import datetime
from decimal import Decimal
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def validate_quiz_prompt_text(value: str) -> str:
    sensitive_patterns = (
        r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
        r"\b(?:password|secret|api[_ -]?key|access[_ -]?token|service[_ -]?role[_ -]?key)\b\s*[:=]\s*\S+",
        r"\b(?:student|learner)\s*(?:id|name|email|grade|score|marks|attendance)\s*[:=]",
        r"\b(?:attendance|student\s+marks|student\s+grades)\s*[:=]",
        r"(?<!\w)\+?\d[\d(). -]{8,}\d(?!\w)",
    )
    if any(re.search(pattern, value, re.IGNORECASE) for pattern in sensitive_patterns):
        raise ValueError("Do not include student records, marks, attendance, credentials, or personal contact details")
    return value


class QuizCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    topic_id: int | None = Field(default=None, gt=0)
    question_count: int = Field(ge=1, le=100)
    total_marks: Decimal = Field(gt=0, max_digits=7, decimal_places=2)
    duration_minutes: int = Field(gt=0, le=600)
    start_time: datetime | None = None
    end_time: datetime | None = None

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("title cannot be blank")
        return value

    @model_validator(mode="after")
    def valid_window(self) -> "QuizCreate":
        if self.total_marks * 100 < self.question_count:
            raise ValueError("total_marks must provide at least 0.01 marks per question")
        if self.start_time and self.start_time.tzinfo is None:
            raise ValueError("start_time must include a timezone")
        if self.end_time and self.end_time.tzinfo is None:
            raise ValueError("end_time must include a timezone")
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class QuizTimingUpdate(BaseModel):
    duration_minutes: int = Field(gt=0, le=600)
    start_time: datetime | None
    end_time: datetime | None

    @model_validator(mode="after")
    def valid_window(self) -> "QuizTimingUpdate":
        if self.start_time and self.start_time.tzinfo is None:
            raise ValueError("start_time must include a timezone")
        if self.end_time and self.end_time.tzinfo is None:
            raise ValueError("end_time must include a timezone")
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class QuizGenerationRequest(BaseModel):
    topic_id: int = Field(gt=0)
    question_count: int = Field(ge=1, le=100)
    difficulty: str = Field(default="medium", min_length=1, max_length=40)
    instructions: str = Field(default="", max_length=2000)

    @field_validator("difficulty")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("value cannot be blank")
        return value

    @field_validator("instructions")
    @classmethod
    def reject_private_or_secret_material(cls, value: str) -> str:
        return validate_quiz_prompt_text(value)


class QuizQuestionSelection(BaseModel):
    generation_question_ids: list[int] = Field(min_length=1, max_length=100)

    @field_validator("generation_question_ids")
    @classmethod
    def unique_question_ids(cls, values: list[int]) -> list[int]:
        if any(value < 1 for value in values) or len(values) != len(set(values)):
            raise ValueError("question IDs must be positive and unique")
        return values


class QuizFinalize(BaseModel):
    generation_question_ids: list[int] = Field(default_factory=list, max_length=100)

    @field_validator("generation_question_ids")
    @classmethod
    def unique_question_ids(cls, values: list[int]) -> list[int]:
        if any(value < 1 for value in values) or len(values) != len(set(values)):
            raise ValueError("question IDs must be positive and unique")
        return values


class QuizAnswerInput(BaseModel):
    question_id: int = Field(gt=0)
    selected_option: Literal["A", "B", "C", "D"] | None


class QuizSubmit(BaseModel):
    answers: list[QuizAnswerInput] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def unique_answers(self) -> "QuizSubmit":
        ids = [answer.question_id for answer in self.answers]
        if len(ids) != len(set(ids)):
            raise ValueError("Each question may be answered only once")
        return self


class AIQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_text: str = Field(min_length=1, max_length=2000)
    options: dict[str, str]
    correct_option: Literal["A", "B", "C", "D"]
    explanation: str = Field(min_length=1, max_length=300)

    @field_validator("question_text", "explanation")
    @classmethod
    def strip_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text cannot be blank")
        return value

    @field_validator("options")
    @classmethod
    def validate_options(cls, value: dict[str, str]) -> dict[str, str]:
        if set(value) != {"A", "B", "C", "D"}:
            raise ValueError("options must contain exactly A, B, C, and D")
        normalized = {key: item.strip() for key, item in value.items()}
        if any(not item for item in normalized.values()):
            raise ValueError("options cannot be blank")
        if len({item.casefold() for item in normalized.values()}) != 4:
            raise ValueError("options must be distinct")
        return normalized

    @field_validator("explanation")
    @classmethod
    def one_line_explanation(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("explanation must be one line")
        return value


class AIQuestionSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: list[AIQuestion] = Field(min_length=1, max_length=100)
