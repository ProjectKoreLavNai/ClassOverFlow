from typing import Optional
import re

from pydantic import BaseModel, Field, model_validator


_EMAIL_DOMAIN_PATTERN = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)


def _normalize_email_domains(domains: list[str]) -> list[str]:
    normalized = [domain.strip().casefold() for domain in domains]
    if any(len(domain) > 253 or not _EMAIL_DOMAIN_PATTERN.fullmatch(domain) for domain in normalized):
        raise ValueError("Each item must be a valid email domain")
    if len(set(normalized)) != len(normalized):
        raise ValueError("Email domains must be unique")
    return normalized


class CourseCreate(BaseModel):
    course_name: str = Field(..., min_length=1, max_length=150)
    course_code: str = Field(..., min_length=1, max_length=30)
    description: Optional[str] = Field(default=None, max_length=50000)
    syllabus: Optional[str] = Field(default=None, max_length=200000)
    teacher_id: Optional[int] = Field(default=None, gt=0)
    email_domain_restriction_enabled: bool = False
    allowed_email_domains: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def validate_email_domains(self) -> "CourseCreate":
        self.allowed_email_domains = _normalize_email_domains(self.allowed_email_domains)
        if self.email_domain_restriction_enabled and not self.allowed_email_domains:
            raise ValueError("At least one email domain is required when the restriction is enabled")
        return self


class CourseUpdate(BaseModel):
    course_name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    course_code: Optional[str] = Field(default=None, min_length=1, max_length=30)
    description: Optional[str] = Field(default=None, max_length=50000)
    syllabus: Optional[str] = Field(default=None, max_length=200000)
    email_domain_restriction_enabled: bool | None = None
    allowed_email_domains: list[str] | None = Field(default=None, max_length=10)

    @model_validator(mode="after")
    def validate_update(self) -> "CourseUpdate":
        for field in ("course_name", "course_code"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        domain_fields = {"email_domain_restriction_enabled", "allowed_email_domains"}
        if self.model_fields_set & domain_fields:
            if self.email_domain_restriction_enabled is None or self.allowed_email_domains is None:
                raise ValueError("Both email-domain settings must be provided together")
            self.allowed_email_domains = _normalize_email_domains(self.allowed_email_domains)
            if self.email_domain_restriction_enabled and not self.allowed_email_domains:
                raise ValueError("At least one email domain is required when the restriction is enabled")
        return self


class MembershipCreate(BaseModel):
    class_code: str = Field(..., min_length=1, max_length=30, pattern=r"^[A-Za-z0-9_-]+$")


class CourseRepresentativeUpdate(BaseModel):
    student_id: Optional[int] = Field(..., gt=0)
