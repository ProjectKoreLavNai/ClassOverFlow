from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TopicCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic_name: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    weightage_pct: float = Field(default=10.0, ge=0.0, le=100.0)
    sequence_no: Optional[int] = Field(default=None, gt=0)

    @model_validator(mode="after")
    def strip_strings(self) -> "TopicCreate":
        self.topic_name = self.topic_name.strip()
        if not self.topic_name:
            raise ValueError("topic_name cannot be blank")
        if self.description is not None:
            cleaned = self.description.strip()
            self.description = cleaned if cleaned else None
        self.weightage_pct = round(float(self.weightage_pct), 2)
        return self


class TopicUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic_name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    weightage_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    is_completed: Optional[bool] = None

    @model_validator(mode="after")
    def validate_fields(self) -> "TopicUpdate":
        if "topic_name" in self.model_fields_set:
            if self.topic_name is None or not self.topic_name.strip():
                raise ValueError("topic_name cannot be null or blank")
            self.topic_name = self.topic_name.strip()
        if "description" in self.model_fields_set:
            if self.description is None:
                raise ValueError("description cannot be null")
            cleaned = self.description.strip()
            self.description = cleaned if cleaned else None
        if "weightage_pct" in self.model_fields_set:
            if self.weightage_pct is None:
                raise ValueError("weightage_pct cannot be null")
            self.weightage_pct = round(float(self.weightage_pct), 2)
        if "is_completed" in self.model_fields_set and self.is_completed is None:
            raise ValueError("is_completed cannot be null")
        return self


class TopicResponse(BaseModel):
    topic_id: int
    course_id: int
    topic_name: str
    description: Optional[str] = None
    sequence_no: int
    weightage_pct: float
    is_completed: bool
    completed_at: Optional[datetime] = None


class CourseSyllabusResponse(BaseModel):
    course_id: int
    topics: list[TopicResponse]
    coverage_pct: Optional[float] = None
    completed_count: int
    total_count: int
    completed_weightage_pct: float
    total_weightage_pct: float
