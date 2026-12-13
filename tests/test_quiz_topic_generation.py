import asyncio
from unittest.mock import AsyncMock

from fastapi import HTTPException
from pydantic import ValidationError
import pytest

from app.schemas.gradebook import QuizCTPolicyUpdate
from app.schemas.quiz import QuizGenerationRequest
from app.services.quiz_service import QuizService


class EmptyTopicResult:
    def mappings(self):
        return self

    def one_or_none(self):
        return None


class TopicResult(EmptyTopicResult):
    def __init__(self, row):
        self.row = row

    def one_or_none(self):
        return self.row


def test_generation_request_requires_a_syllabus_topic_id():
    request = QuizGenerationRequest(topic_id=12, question_count=3)

    assert request.topic_id == 12

    with pytest.raises(ValidationError):
        QuizGenerationRequest(topic="arbitrary topic", question_count=3)


def test_generate_questions_rejects_topic_from_another_course(monkeypatch):
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(return_value=EmptyTopicResult())
    quiz = {"quiz_id": 41, "course_id": 9, "status": "DRAFT"}
    teacher = {"user_id": 7, "role": "teacher"}
    monkeypatch.setattr(
        QuizService,
        "_require_quiz_teacher",
        AsyncMock(return_value=quiz),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            QuizService().generate_questions(
                41,
                QuizGenerationRequest(topic_id=12, question_count=3),
                teacher,
                session,
            )
        )

    assert error.value.status_code == 422
    assert "course" in error.value.detail
    assert session.execute.await_args.args[1] == {"topic_id": 12, "course_id": 9}


def test_generate_questions_rejects_sensitive_syllabus_topic(monkeypatch):
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(
        return_value=TopicResult({"topic_name": "Student email: student@example.com"})
    )
    quiz = {"quiz_id": 41, "course_id": 9, "status": "DRAFT"}
    teacher = {"user_id": 7, "role": "teacher"}
    monkeypatch.setattr(
        QuizService,
        "_require_quiz_teacher",
        AsyncMock(return_value=quiz),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            QuizService().generate_questions(
                41,
                QuizGenerationRequest(topic_id=12, question_count=3),
                teacher,
                session,
            )
        )

    assert error.value.status_code == 422
    assert "personal contact details" in error.value.detail


@pytest.mark.parametrize("policy", ["AVERAGE", "LATEST", "SUM_CAPPED"])
def test_quiz_ct_policy_schema_accepts_supported_teacher_choices(policy):
    assert QuizCTPolicyUpdate(policy=policy).policy == policy


def test_quiz_ct_policy_schema_rejects_unknown_choice():
    with pytest.raises(ValidationError):
        QuizCTPolicyUpdate(policy="CUSTOM")
