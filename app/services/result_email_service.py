from __future__ import annotations

import html
import math

import httpx
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.gradebook_repository import GradebookRepository
from app.schemas.result_email import ResultEmailRequest
from app.services.course_service import CourseService
from app.services.email_otp_service import EmailOtpService


def _score(student: dict, category: dict, classes_held: int) -> float | None:
    """The student's mark in one gradebook column, worked out the way the Gradebook tab shows it."""
    name = category["name"].casefold()
    if name == "attendance":
        percent = student["attendance_percent"]
        if not classes_held or percent is None:
            return None
        return math.floor(percent / 100 * float(category["total_marks"]) * 10 + 0.5) / 10
    for mark in student["marks"]:
        if mark["assessment_name"].casefold() == name:
            return float(mark["marks_obtained"])
    return None


def _number(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _result_html(course: dict, student: dict, rows: list[tuple[dict, float | None]], show_total: bool) -> str:
    lines = [
        (
            category["name"],
            "Not marked yet"
            if score is None
            else f"{_number(score)} / {_number(float(category['total_marks']))}",
        )
        for category, score in rows
    ]
    if show_total:
        total = sum(score for _, score in rows if score is not None)
        out_of = sum(float(category["total_marks"]) for category, _ in rows)
        lines.append(("Total so far", f"{_number(total)} / {_number(out_of)}"))
    cells = "".join(
        f'<tr><td style="padding:4px 24px 4px 0">{html.escape(name)}</td>'
        f"<td><strong>{value}</strong></td></tr>"
        for name, value in lines
    )
    return (
        f"<p>Hello {html.escape(student['full_name'])},</p>"
        f"<p>Your marks in {html.escape(course['course_code'])} – "
        f"{html.escape(course['course_name'])}:</p>"
        f"<table>{cells}</table>"
        "<p>Sent by your course teacher from ClassOverFlow.</p>"
    )


class ResultEmailService:
    @staticmethod
    async def send(
        course_id: int,
        payload: ResultEmailRequest,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        """Email each chosen student their own marks; students with none of those marks are skipped."""
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Persistent gradebook storage is unavailable",
            )
        course = await CourseService.require_course_owner(course_id, user, session)
        repository = GradebookRepository(session)
        gradebook = await repository.get_gradebook(course_id, user)
        categories = await repository.get_marks_distribution(course_id)

        students = gradebook["students"]
        if payload.student_ids is not None:
            wanted_ids = set(payload.student_ids)
            students = [student for student in students if student["student_id"] in wanted_ids]
            if len(students) != len(wanted_ids):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Every chosen student must be enrolled in this course",
                )
        if payload.assessment_names is not None:
            wanted_names = {name.strip().casefold() for name in payload.assessment_names}
            categories = [item for item in categories if item["name"].casefold() in wanted_names]
            if len(categories) != len(wanted_names):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="The marks distribution has changed. Reload the page and choose again.",
                )

        emails = await repository.student_emails(course_id)
        subject = f"Your marks in {course['course_code']}"
        messages = []
        for student in students:
            rows = [
                (category, _score(student, category, gradebook["classes_held"]))
                for category in categories
            ]
            if all(score is None for _, score in rows):
                continue
            body = _result_html(course, student, rows, payload.assessment_names is None)
            messages.append((emails[student["student_id"]], subject, body))

        if messages:
            try:
                await EmailOtpService.send_batch(messages)
            except (httpx.HTTPStatusError, httpx.ConnectError, httpx.ConnectTimeout) as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=(
                        "The email provider did not accept the emails, so nothing was sent. "
                        "The daily email limit may be used up. Try again later."
                    ),
                ) from exc
            except httpx.HTTPError as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=(
                        "The email provider did not answer, so the emails may or may not have been "
                        "sent. Check with a student before sending again."
                    ),
                ) from exc
        return {"sent": len(messages), "skipped": len(students) - len(messages)}
