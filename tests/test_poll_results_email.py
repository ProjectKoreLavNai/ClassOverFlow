import asyncio

import pytest
from fastapi import HTTPException

from app.repositories.in_memory_store import InMemoryStore
from app.schemas.poll import PollResultsEmailRequest
from app.services.email_otp_service import EmailOtpService
from app.services.poll_service import PollService


@pytest.fixture(autouse=True)
def clear_memory_store():
    InMemoryStore.reset()
    InMemoryStore.courses[1] = {
        "course_id": 1,
        "course_name": "Test Course",
        "course_code": "TEST-101",
        "teacher_email": "teacher@example.edu",
        "is_active": True,
    }
    InMemoryStore.memberships.add((1, "cr@example.edu"))
    InMemoryStore.course_representatives[1] = "cr@example.edu"
    InMemoryStore.polls[7] = {
        "poll_id": 7,
        "course_id": 1,
        "course_code": "TEST-101",
        "course_name": "Test Course",
        "created_by": 10,
        "created_by_name": "Test CR",
        "question": "Move the lab?",
        "options": ["Keep current time", "Move to Friday"],
        "status": "CLOSED",
        "closes_at": None,
    }
    InMemoryStore.poll_votes[(7, 10)] = 0
    InMemoryStore.poll_votes[(7, 11)] = 1
    yield
    InMemoryStore.reset()


def test_closed_poll_results_email_includes_tallies_and_cr_message(monkeypatch):
    sent = []

    async def capture_email(email, subject, content):
        sent.append((email, subject, content))

    monkeypatch.setattr(EmailOtpService, "send_text_email", staticmethod(capture_email))

    result = asyncio.run(
        PollService.send_results_email(
            7,
            PollResultsEmailRequest(message="The class prefers Friday."),
            {"user_id": 10, "role": "student", "email": "cr@example.edu"},
        )
    )

    assert result == {"sent": True}
    assert len(sent) == 1
    email, subject, content = sent[0]
    assert email == "teacher@example.edu"
    assert subject == "Poll results for TEST-101"
    assert "Move the lab?" in content
    assert "Keep current time: 1 vote (50.0%)" in content
    assert "Move to Friday: 1 vote (50.0%)" in content
    assert "The class prefers Friday." in content


def test_open_poll_results_cannot_be_emailed(monkeypatch):
    sent = []

    async def capture_email(*args):
        sent.append(args)

    monkeypatch.setattr(EmailOtpService, "send_text_email", staticmethod(capture_email))
    InMemoryStore.polls[7]["status"] = "OPEN"

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            PollService.send_results_email(
                7,
                PollResultsEmailRequest(),
                {"user_id": 10, "role": "student", "email": "cr@example.edu"},
            )
        )

    assert error.value.status_code == 409
    assert sent == []


def test_only_the_appointed_poll_creator_can_email_results(monkeypatch):
    sent = []

    async def capture_email(*args):
        sent.append(args)

    monkeypatch.setattr(EmailOtpService, "send_text_email", staticmethod(capture_email))
    InMemoryStore.memberships.add((1, "other@example.edu"))

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            PollService.send_results_email(
                7,
                PollResultsEmailRequest(),
                {"user_id": 11, "role": "student", "email": "other@example.edu"},
            )
        )

    assert error.value.status_code == 403
    assert sent == []
