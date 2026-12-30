from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AnnouncementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(default=None, max_length=200)
    content: str = Field(..., min_length=1, max_length=50000)

    @model_validator(mode="after")
    def normalize_optional_title(self) -> "AnnouncementCreate":
        if self.title is not None:
            title = self.title.strip()
            self.title = title or None
        return self


class AnnouncementUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(default=None, max_length=200)
    content: Optional[str] = Field(default=None, min_length=1, max_length=50000)

    @model_validator(mode="after")
    def reject_null_required_fields(self) -> "AnnouncementUpdate":
        if "content" in self.model_fields_set and self.content is None:
            raise ValueError("content cannot be null")
        if self.title is not None:
            title = self.title.strip()
            self.title = title or None
        return self
