from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class CalendarNoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note_date: date
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=5000)

    @field_validator("title", "body")
    @classmethod
    def text_not_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Text cannot be blank")
        return normalized


class CalendarNoteUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note_date: date | None = None
    title: str | None = Field(default=None, min_length=1, max_length=120)
    body: str | None = Field(default=None, min_length=1, max_length=5000)

    @field_validator("title", "body")
    @classmethod
    def text_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Text cannot be blank")
        return normalized

    @model_validator(mode="after")
    def validate_changes(self) -> "CalendarNoteUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        for field in ("note_date", "title", "body"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self
