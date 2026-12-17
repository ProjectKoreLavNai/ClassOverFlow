from typing import Literal
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


LecturePlanSection = Literal[
    "lecture_title",
    "course_context",
    "learning_objectives",
    "prerequisites",
    "key_concepts",
    "sequence",
    "teaching_points",
    "activities",
    "assessment",
    "recap",
    "homework",
]


class LecturePlanSequenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    minutes: int = Field(ge=1, le=600)
    phase: str = Field(min_length=1, max_length=200)
    teaching_points: list[str] = Field(default_factory=list, max_length=20)
    activities: list[str] = Field(default_factory=list, max_length=20)


class LecturePlanDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lecture_title: str = Field(min_length=1, max_length=300)
    course_context: str = Field(default="", max_length=1000)
    topic_context: str = Field(default="", max_length=1000)
    learning_objectives: list[str] = Field(default_factory=list, max_length=20)
    prerequisites: list[str] = Field(default_factory=list, max_length=20)
    key_concepts: list[str] = Field(default_factory=list, max_length=30)
    sequence: list[LecturePlanSequenceItem] = Field(default_factory=list, max_length=30)
    teaching_points: list[str] = Field(default_factory=list, max_length=30)
    activities: list[str] = Field(default_factory=list, max_length=30)
    assessment: list[str] = Field(default_factory=list, max_length=30)
    recap: list[str] = Field(default_factory=list, max_length=30)
    homework: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_sequence_duration(self) -> "LecturePlanDraft":
        if len(self.sequence) > 0:
            for item in self.sequence:
                if not item.phase.strip():
                    raise ValueError("Sequence phases cannot be blank")
        return self


class LecturePlanGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic_id: int | None = Field(default=None, gt=0)
    topic_name: str | None = Field(default=None, min_length=1, max_length=200)
    duration_minutes: int = Field(default=60, ge=10, le=600)
    instructions: str = Field(default="", max_length=2000)
    outline_file_id: int | None = Field(default=None, gt=0)

    @field_validator("topic_name", "instructions")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("instructions")
    @classmethod
    def reject_private_or_secret_instructions(cls, value: str | None) -> str | None:
        if value is None:
            return None
        patterns = (
            r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
            r"\b(?:password|secret|api[_ -]?key|access[_ -]?token|service[_ -]?role[_ -]?key)\b\s*[:=]\s*\S+",
            r"\b(?:student|learner)\s*(?:id|name|email|grade|score|marks|attendance)\b",
            r"(?<!\w)\+?\d[\d(). -]{8,}\d(?!\w)",
        )
        if any(re.search(pattern, value, re.IGNORECASE) for pattern in patterns):
            raise ValueError("Instructions cannot contain personal records or secrets")
        return value


class LecturePlanSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic_id: int | None = Field(default=None, gt=0)
    duration_minutes: int = Field(default=60, ge=10, le=600)
    instructions: str = Field(default="", max_length=2000)
    draft: LecturePlanDraft

    @field_validator("instructions")
    @classmethod
    def reject_private_or_secret_instructions(cls, value: str) -> str:
        if any(re.search(pattern, value, re.IGNORECASE) for pattern in (
            r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
            r"\b(?:password|secret|api[_ -]?key|access[_ -]?token)\b\s*[:=]\s*\S+",
            r"\b(?:student|learner)\s*(?:id|name|email|grade|score|marks|attendance)\b",
        )):
            raise ValueError("Instructions cannot contain personal records or secrets")
        return value.strip()


class LecturePlanUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    draft: LecturePlanDraft


class LecturePlanRegenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section: LecturePlanSection
