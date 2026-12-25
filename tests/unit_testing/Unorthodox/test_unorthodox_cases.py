import asyncio
import hashlib
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.repositories.gradebook_repository import GradebookRepository
from app.repositories.in_memory_store import InMemoryStore
from app.schemas.auth import ResetPasswordRequest
from app.schemas.poll import PollVoteRequest
from app.schemas.result_email import ResultEmailRequest
from app.services.assignment_service import (
    AssignmentService,
    get_submission_state,
)
from app.services.auth_service import AuthService
from app.services.course_service import CourseService
from app.services.email_otp_service import EmailOtpService
from app.services import poll_service
from app.services.poll_service import PollService
from app.services.result_email_service import ResultEmailService
from app.services.storage import StorageService


@pytest.fixture(autouse=True)
def reset_memory_store(monkeypatch):
    InMemoryStore.reset()
    monkeypatch.setattr(settings, "storage_backend", "memory")
    yield
    InMemoryStore.reset()


def _add_student(email="student@example.edu"):
    password_hash = hash_password("OldPassword1")
    user = {
        "user_id": 7,
        "full_name": "Test Student",
        "username": "teststudent",
        "email": email,
        "password": password_hash,
        "role": "student",
        "phone": "+8801712345678",
        "email_verified": True,
        "is_verified": True,
    }
    InMemoryStore.users[email] = user
    return user


def _seed_poll(closes_at=None):
    email = "student@example.edu"
    InMemoryStore.users[email] = {
        "user_id": 7,
        "email": email,
        "full_name": "Test Student",
        "role": "student",
    }
    InMemoryStore.courses[1] = {
        "course_id": 1,
        "course_name": "Test Course",
        "course_code": "TEST-101",
        "teacher_email": "teacher@example.edu",
        "is_active": True,
    }
    InMemoryStore.memberships.add((1, email))
    InMemoryStore.polls[1] = {
        "poll_id": 1,
        "course_id": 1,
        "course_code": "TEST-101",
        "course_name": "Test Course",
        "created_by": 9,
        "created_by_name": "Class Representative",
        "question": "Which option?",
        "options": ["A", "B"],
        "status": "OPEN",
        "closes_at": closes_at,
    }
    return {"user_id": 7, "email": email, "role": "student"}


def test_odd_u01_simultaneous_logout_is_one_time_in_memory():
    email = "student@example.edu"
    access = create_access_token(email, "student", 7)
    refresh = create_refresh_token(email, "student", 7)

    async def logout_twice():
        return await asyncio.gather(
            AuthService.logout(access, refresh),
            AuthService.logout(access, refresh),
            return_exceptions=True,
        )

    results = asyncio.run(logout_twice())

    assert sum(result is None for result in results) == 1
    rejected = [result for result in results if isinstance(result, HTTPException)]
    assert len(rejected) == 1
    assert rejected[0].status_code == 401
    for token, expected_type in ((access, "access"), (refresh, "refresh")):
        with pytest.raises(HTTPException) as error:
            decode_access_token(token, expected_type=expected_type)
        assert error.value.status_code == 401


def test_odd_u02_simultaneous_refresh_is_one_time_in_memory():
    user = _add_student()
    token = create_refresh_token(user["email"], user["role"], user["user_id"])

    async def refresh_twice():
        return await asyncio.gather(
            AuthService.refresh(token),
            AuthService.refresh(token),
            return_exceptions=True,
        )

    results = asyncio.run(refresh_twice())

    rotated = [result for result in results if isinstance(result, dict)]
    rejected = [result for result in results if isinstance(result, HTTPException)]
    assert len(rotated) == len(rejected) == 1
    assert rejected[0].status_code == 401
    with pytest.raises(HTTPException) as replay:
        decode_access_token(token, expected_type="refresh")
    assert replay.value.status_code == 401
    assert decode_access_token(rotated[0]["access_token"])["uid"] == user["user_id"]


def test_odd_u03_two_password_resets_cannot_consume_one_memory_otp_twice():
    user = _add_student()
    email = user["email"]
    otp = "123456"
    InMemoryStore.email_challenges[(email, "password_reset")] = {
        "digest": EmailOtpService._digest(email, "password_reset", otp),
        "expires_at": time.time() + 300,
        "attempts": 0,
    }
    payload = ResetPasswordRequest(
        email=email,
        otp=otp,
        new_password="NewPassword2",
        confirm_password="NewPassword2",
    )

    async def reset_twice():
        return await asyncio.gather(
            AuthService.reset_password(payload),
            AuthService.reset_password(payload),
            return_exceptions=True,
        )

    results = asyncio.run(reset_twice())

    assert sum(isinstance(result, dict) for result in results) == 1
    rejected = [result for result in results if isinstance(result, HTTPException)]
    assert len(rejected) == 1
    assert rejected[0].status_code == 400
    assert verify_password("NewPassword2", user["password"])
    assert not verify_password("OldPassword1", user["password"])


def test_odd_u04_double_poll_vote_is_rejected_in_memory():
    student = _seed_poll()

    async def vote_twice():
        return await asyncio.gather(
            PollService.cast_vote(1, PollVoteRequest(option_index=0), student),
            PollService.cast_vote(1, PollVoteRequest(option_index=0), student),
            return_exceptions=True,
        )

    results = asyncio.run(vote_twice())

    assert sum(not isinstance(result, Exception) for result in results) == 1
    rejected = [result for result in results if isinstance(result, HTTPException)]
    assert len(rejected) == 1
    assert rejected[0].status_code == 409
    assert InMemoryStore.poll_votes == {(1, student["user_id"]): 0}


@pytest.mark.parametrize(
    ("now_delta", "accepted"),
    [(timedelta(microseconds=-1), True), (timedelta(0), False)],
)
def test_odd_u05_poll_closing_instant_boundary(monkeypatch, now_delta, accepted):
    deadline = datetime(2026, 1, 1, tzinfo=timezone.utc)
    student = _seed_poll(closes_at=deadline)

    class FrozenDateTime:
        @staticmethod
        def now(tz=None):
            return deadline + now_delta

    monkeypatch.setattr(poll_service, "datetime", FrozenDateTime)

    if accepted:
        result = asyncio.run(
            PollService.cast_vote(1, PollVoteRequest(option_index=0), student)
        )
        assert result.my_vote == 0
        assert len(InMemoryStore.poll_votes) == 1
    else:
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                PollService.cast_vote(1, PollVoteRequest(option_index=0), student)
            )
        assert error.value.status_code == 409
        assert InMemoryStore.poll_votes == {}


def test_odd_u09_changed_uploaded_bytes_fail_manifest_integrity(monkeypatch):
    original = b"the file as uploaded"
    file_row = {
        "file_id": 1,
        "file_name": "work.pdf",
        "file_size": len(original),
        "storage_bucket": "private-course-files",
        "storage_url": "submission/object",
        "sha256_hash": hashlib.sha256(original).hexdigest(),
    }

    async def download_object(*_args, **_kwargs):
        return b"the file is changed!"

    monkeypatch.setattr(StorageService, "download_object", staticmethod(download_object))

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            AssignmentService.build_submission_manifest(
                [file_row],
                verify_contents=True,
            )
        )

    assert error.value.status_code == 409


def test_odd_u10_unsubmit_after_deadline_is_rejected_by_submission_state():
    deadline = datetime(2026, 1, 1, tzinfo=timezone.utc)
    just_after_deadline = deadline + timedelta(microseconds=1)

    with pytest.raises(ValueError, match="deadline has passed"):
        get_submission_state("SUBMITTED").unsubmit(deadline, just_after_deadline)


@pytest.fixture
def result_email_setup(monkeypatch):
    sent_messages = []
    course = {"course_code": "CSE 1", "course_name": "Test Course"}
    gradebook = {
        "classes_held": 1,
        "students": [
            {
                "student_id": 7,
                "full_name": "Test Student",
                "attendance_percent": None,
                "marks": [{"assessment_name": "CT", "marks_obtained": 8}],
            }
        ],
    }

    async def course_owner(*_args, **_kwargs):
        return course

    async def get_gradebook(*_args):
        return gradebook

    async def get_marks_distribution(*_args):
        return [{"name": "CT", "total_marks": 10}]

    async def student_emails(*_args):
        return {7: "student@example.edu"}

    async def send_batch(messages):
        sent_messages.extend(messages)

    monkeypatch.setattr(CourseService, "require_course_owner", staticmethod(course_owner))
    monkeypatch.setattr(GradebookRepository, "get_gradebook", get_gradebook)
    monkeypatch.setattr(GradebookRepository, "get_marks_distribution", get_marks_distribution)
    monkeypatch.setattr(GradebookRepository, "student_emails", student_emails)
    monkeypatch.setattr(EmailOtpService, "send_batch", staticmethod(send_batch))
    return sent_messages


def test_odd_u11_duplicate_student_ids_send_one_result_email(result_email_setup):
    result = asyncio.run(
        ResultEmailService.send(
            1,
            ResultEmailRequest(student_ids=[7, 7, 7], assessment_names=["CT"]),
            {"user_id": 1, "role": "teacher"},
            object(),
        )
    )

    assert result == {"sent": 1, "skipped": 0}
    assert len(result_email_setup) == 1
    assert result_email_setup[0][0] == "student@example.edu"


def test_odd_u12_valid_and_unknown_recipient_ids_send_nothing(result_email_setup):
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ResultEmailService.send(
                1,
                ResultEmailRequest(student_ids=[7, 999], assessment_names=["CT"]),
                {"user_id": 1, "role": "teacher"},
                object(),
            )
        )

    assert error.value.status_code == 422
    assert result_email_setup == []
