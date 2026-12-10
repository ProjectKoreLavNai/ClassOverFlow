from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


MaterialType = Literal[
    "LECTURE_SLIDES",
    "BOOKS",
    "COURSE_OUTLINE",
    "RESOURCES",
]


def validate_external_url(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    parsed = urlsplit(normalized)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("external_url must be a valid HTTP or HTTPS URL")
    return normalized


class MaterialCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=20000)
    topic_id: int | None = Field(default=None, gt=0)
    material_type: MaterialType
    external_url: str | None = Field(default=None, max_length=2048)

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("title cannot be blank")
        return value.strip()

    @field_validator("external_url")
    @classmethod
    def external_url_is_valid(cls, value: str | None) -> str | None:
        return validate_external_url(value)

    @model_validator(mode="after")
    def require_matching_external_url(self) -> "MaterialCreate":
        if self.material_type != "RESOURCES" and self.external_url is not None:
            raise ValueError("external_url is only allowed for resources")
        return self


class MaterialUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=20000)
    topic_id: int | None = Field(default=None, gt=0)
    material_type: MaterialType | None = None
    external_url: str | None = Field(default=None, max_length=2048)

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("title cannot be blank")
        return value.strip() if value is not None else None

    @field_validator("external_url")
    @classmethod
    def external_url_is_valid(cls, value: str | None) -> str | None:
        return validate_external_url(value)

    @model_validator(mode="after")
    def reject_null_required_fields(self) -> "MaterialUpdate":
        for field in ("title", "material_type"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        if (
            self.material_type is not None
            and self.material_type != "RESOURCES"
            and "external_url" in self.model_fields_set
            and self.external_url is not None
        ):
            raise ValueError("external_url is only allowed for resources")
        return self
