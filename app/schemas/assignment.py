from datetime import datetime
from decimal import Decimal
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# None gives the assignment to everyone in the course.
StudentIds = Optional[
    Annotated[list[Annotated[int, Field(gt=0)]], Field(min_length=1, max_length=1000)]
]


class AssignmentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=20000)
    deadline: Optional[datetime] = None
    total_marks: Decimal = Field(default=Decimal("100"), gt=0, max_digits=7, decimal_places=2)
    status: str = Field(default="PUBLISHED", pattern=r"^(DRAFT|PUBLISHED)$")
    course_id: Optional[int] = Field(default=None, gt=0)
    student_ids: StudentIds = None

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("title cannot be blank")
        return value.strip()


class AssignmentUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=20000)
    deadline: Optional[datetime] = None
    total_marks: Optional[Decimal] = Field(
        default=None,
        gt=0,
        max_digits=7,
        decimal_places=2,
    )
    status: Optional[str] = Field(default=None, pattern=r"^(DRAFT|PUBLISHED|CLOSED|ARCHIVED)$")
    student_ids: StudentIds = None

    @model_validator(mode="after")
    def reject_null_required_fields(self) -> "AssignmentUpdate":
        for field in ("title", "total_marks", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class AssignmentWeightItem(BaseModel):
    assignment_id: int = Field(gt=0)
    weight: Decimal = Field(ge=0, max_digits=6, decimal_places=2)


class AssignmentWeightsSave(BaseModel):
    items: list[AssignmentWeightItem] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def unique_assignments(self) -> "AssignmentWeightsSave":
        if len({item.assignment_id for item in self.items}) != len(self.items):
            raise ValueError("Each assignment can only have one weight")
        return self


class SubmissionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Optional[str] = Field(default=None, pattern=r"^(submit|unsubmit)$")
    marks_obtained: Optional[Decimal] = Field(default=None, ge=0, max_digits=7, decimal_places=2)
    feedback: Optional[str] = Field(default=None, max_length=20000)
    legacy_override: bool = False
    legacy_override_reason: Optional[str] = Field(default=None, min_length=10, max_length=1000)

    @model_validator(mode="after")
    def require_legacy_override_reason(self) -> "SubmissionUpdate":
        if self.action and (
            self.marks_obtained is not None
            or self.feedback is not None
            or self.legacy_override
            or self.legacy_override_reason is not None
        ):
            raise ValueError("A submission action cannot be combined with grading data")
        if self.legacy_override and (
            self.legacy_override_reason is None
            or len(self.legacy_override_reason.strip()) < 10
        ):
            raise ValueError("A reason is required for a legacy grading override")
        if not self.legacy_override and self.legacy_override_reason is not None:
            raise ValueError("legacy_override_reason requires legacy_override")
        return self


