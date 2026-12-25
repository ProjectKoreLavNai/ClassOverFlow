import asyncio

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.config import settings
from app.repositories.gradebook_repository import GradebookRepository
from app.schemas.result_email import ResultEmailRequest
from app.services import email_otp_service
from app.services.course_service import CourseService
from app.services.result_email_service import ResultEmailService


TEACHER = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}


@pytest.fixture
def result_data(monkeypatch):
    course = {"course_code": "CSE 1", "course_name": "A <b> Course"}
    gradebook = {
        "classes_held": 4,
        "students": [
            {
                "student_id": 1,
                "full_name": "Asha",
                "attendance_percent": 50.0,
                "marks": [
                    {"assessment_name": "CT", "marks_obtained": 7.5},
                    {"assessment_name": "Final", "marks_obtained": 50},
                ],
            },
            {
                "student_id": 2,
                "full_name": "Badrul",
                "attendance_percent": None,
                "marks": [{"assessment_name": "CT", "marks_obtained": 9}],
            },
            {
                "student_id": 3,
                "full_name": "Chitra",
                "attendance_percent": None,
                "marks": [],
            },
        ],
    }
    categories = [
        {"name": "Attendance", "total_marks": 5},
        {"name": "CT", "total_marks": 10},
        {"name": "Final", "total_marks": 60},
    ]
    emails = {
        1: "asha@example.edu",
        2: "badrul@example.edu",
        3: "chitra@example.edu",
    }
    requests = []

    async def require_course_owner(*_args, **_kwargs):
        return course

    async def get_gradebook(*_args):
        return gradebook

    async def get_marks_distribution(*_args):
        return categories

    async def student_emails(*_args):
        return emails

    async def send_batch(messages):
        requests.append(messages)

    monkeypatch.setattr(CourseService, "require_course_owner", staticmethod(require_course_owner))
    monkeypatch.setattr(GradebookRepository, "get_gradebook", get_gradebook)
    monkeypatch.setattr(GradebookRepository, "get_marks_distribution", get_marks_distribution)
    monkeypatch.setattr(GradebookRepository, "student_emails", student_emails)
    monkeypatch.setattr(email_otp_service.EmailOtpService, "send_batch", staticmethod(send_batch))
    monkeypatch.setattr(settings, "brevo_api_key", "test-key")

    return requests


def _send(payload=None, session=object()):
    return asyncio.run(
        ResultEmailService.send(
            1,
            payload or ResultEmailRequest(),
            TEACHER,
            session,
        )
    )


def test_re01_result_email_payload_enforces_ids_names_and_extra_fields():
    assert ResultEmailRequest(student_ids=[1], assessment_names=["A"])
    assert ResultEmailRequest(student_ids=[1], assessment_names=["A" * 150])

    for payload in (
        {"student_ids": []},
        {"student_ids": [0]},
        {"assessment_names": [""]},
        {"assessment_names": ["A" * 151]},
        {"unexpected": True},
    ):
        with pytest.raises(ValidationError):
            ResultEmailRequest(**payload)


def test_re02_database_unavailable_returns_service_unavailable():
    with pytest.raises(HTTPException) as error:
        _send(session=None)

    assert error.value.status_code == 503


def test_re03_each_student_receives_only_their_own_escaped_marks(result_data):
    assert _send() == {"sent": 2, "skipped": 1}
    (messages,) = result_data
    first, second = messages

    assert first[0] == "asha@example.edu"
    assert "A &lt;b&gt; Course" in first[2]
    assert "2.5 / 5" in first[2]
    assert "7.5 / 10" in first[2]
    assert "50 / 60" in first[2]
    assert "60 / 75" in first[2]
    assert "Badrul" not in first[2]
    assert second[0] == "badrul@example.edu"
    assert "9 / 10" in second[2]
    assert "Asha" not in second[2]


def test_re04_selection_limits_emails_to_requested_student_and_category(result_data):
    assert _send(
        ResultEmailRequest(student_ids=[1], assessment_names=[" final "])
    ) == {"sent": 1, "skipped": 0}

    (messages,) = result_data
    assert len(messages) == 1
    assert messages[0][0] == "asha@example.edu"
    assert "50 / 60" in messages[0][2]
    assert "CT" not in messages[0][2]
    assert "Total so far" not in messages[0][2]


@pytest.mark.parametrize(
    ("payload", "detail"),
    [
        ({"student_ids": [99]}, "Every chosen student"),
        ({"assessment_names": ["Viva"]}, "marks distribution has changed"),
    ],
)
def test_re05_unknown_student_or_category_is_rejected_without_sending(
    result_data, payload, detail
):
    with pytest.raises(HTTPException) as error:
        _send(ResultEmailRequest(**payload))

    assert error.value.status_code == 422
    assert detail in error.value.detail
    assert result_data == []


def test_re06_students_without_marks_are_skipped_without_provider_call(result_data):
    assert _send(ResultEmailRequest(student_ids=[3])) == {"sent": 0, "skipped": 1}
    assert result_data == []


@pytest.mark.parametrize(
    ("provider_error", "detail"),
    [
        (httpx.ConnectError("connection failed"), "nothing was sent"),
        (httpx.ReadTimeout("provider timeout"), "may or may not"),
    ],
)
def test_re07_provider_failures_return_service_unavailable(
    result_data, monkeypatch, provider_error, detail
):
    async def fail_to_send(_messages):
        raise provider_error

    monkeypatch.setattr(
        email_otp_service.EmailOtpService,
        "send_batch",
        staticmethod(fail_to_send),
    )

    with pytest.raises(HTTPException) as error:
        _send()

    assert error.value.status_code == 503
    assert detail in error.value.detail
    assert len(result_data) == 0
