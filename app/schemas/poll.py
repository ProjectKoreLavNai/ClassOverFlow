from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PollCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., min_length=1, max_length=300)
    options: list[str] = Field(..., min_length=2, max_length=4)
    closes_at: datetime | None = None

    @field_validator("question")
    @classmethod
    def normalize_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Poll question cannot be blank")
        return cleaned

    @field_validator("options")
    @classmethod
    def validate_options(cls, values: list[str]) -> list[str]:
        cleaned = [item.strip() for item in values]
        if any(not item for item in cleaned):
            raise ValueError("Poll options cannot be blank")
        if any(len(item) > 120 for item in cleaned):
            raise ValueError("Each poll option must be at most 120 characters")
        if len({item.casefold() for item in cleaned}) != len(cleaned):
            raise ValueError("Poll options must be distinct")
        return cleaned

    @field_validator("closes_at")
    @classmethod
    def validate_closes_at(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("closes_at must include a timezone")
        if value.astimezone(timezone.utc) <= datetime.now(timezone.utc):
            raise ValueError("closes_at must be in the future")
        return value


class PollVoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    option_index: int = Field(..., ge=0, le=3)


class PollResultsEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(default="", max_length=2000)

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        return value.strip()


class PollOptionTally(BaseModel):
    index: int
    label: str
    votes: int
    percentage: float


class PollResponse(BaseModel):
    poll_id: int
    course_id: int
    course_code: str
    course_name: str
    created_by: int
    created_by_name: str
    question: str
    options: list[PollOptionTally]
    status: Literal["OPEN", "CLOSED"]
    is_open: bool
    total_votes: int
    my_vote: int | None = None
    closes_at: datetime | None = None
    created_at: datetime | None = None
