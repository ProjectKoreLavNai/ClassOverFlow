import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

from fastapi import HTTPException
import pytest

from app.schemas.quiz import QuizAnswerInput, QuizSubmit
from app.services.quiz_service import QuizService


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value

    def scalar_one_or_none(self):
        return self.value


def _attempt(*, submitted_at=None, expires_at=None, answers=None):
    return {
        "attempt_id": 41,
        "quiz_id": 12,
        "student_id": 7,
        "score": None,
        "answers": answers if answers is not None else {"301": "B"},
        "started_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "submitted_at": submitted_at,
        "expires_at": expires_at or datetime.now(timezone.utc) + timedelta(minutes=5),
        "attempt_status": "IN_PROGRESS",
    }


def _quiz():
    return {
        "quiz_id": 12,
        "course_id": 3,
        "title": "Quiz",
        "question_count": 1,
        "total_marks": 1,
        "duration_minutes": 5,
        "start_time": None,
        "end_time": None,
        "quiz_status": "PUBLISHED",
        "is_active": True,
    }


def _session(*execute_results):
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(side_effect=execute_results)
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    return session


def test_finalize_saved_attempt_grades_latest_persisted_answers(monkeypatch):
    student = {"user_id": 7, "role": "student"}
    attempt = _attempt()
    quiz = _quiz()
    completed = {**attempt, "score": 1, "submitted_at": datetime.now(timezone.utc)}
    session = _session(
        FakeResult(datetime.now(timezone.utc)),
        FakeResult(None),
        FakeResult(41),
        FakeResult(None),
    )
    service = QuizService()
    get_attempt = AsyncMock(side_effect=[(attempt, quiz), (completed, quiz)])
    monkeypatch.setattr(QuizService, "_get_attempt_for_user", get_attempt)
    monkeypatch.setattr(
        QuizService,
        "_questions_for_grading",
        AsyncMock(return_value=[{"question_id": 301, "correct_option": "B", "marks": 1}]),
    )
    monkeypatch.setattr(QuizService, "_restore_user_context", AsyncMock())
    monkeypatch.setattr(
        QuizService, "_attempt_response", AsyncMock(return_value={"status": "SUBMITTED", "score": 1})
    )

    result = asyncio.run(service.finalize_saved_attempt(41, student, session))

    assert result == {"status": "SUBMITTED", "score": 1}
    saved_update = session.execute.await_args_list[2]
    assert saved_update.args[1]["score"] == 1
    assert saved_update.args[1]["answers"] == '{"301": "B"}'
    session.commit.assert_awaited_once()


def test_finalize_saved_attempt_atomically_uses_answers_from_exit_request(monkeypatch):
    student = {"user_id": 7, "role": "student"}
    attempt = _attempt()
    quiz = _quiz()
    completed = {**attempt, "score": 1, "submitted_at": datetime.now(timezone.utc)}
    session = _session(
        FakeResult(datetime.now(timezone.utc)),
        FakeResult(None),
        FakeResult(41),
        FakeResult(None),
    )
    service = QuizService()
    monkeypatch.setattr(
        QuizService, "_get_attempt_for_user",
        AsyncMock(side_effect=[(attempt, quiz), (completed, quiz)]),
    )
    monkeypatch.setattr(
        QuizService,
        "_questions_for_grading",
        AsyncMock(return_value=[{"question_id": 301, "correct_option": "C", "marks": 1}]),
    )
    monkeypatch.setattr(QuizService, "_restore_user_context", AsyncMock())
    monkeypatch.setattr(
        QuizService, "_attempt_response",
        AsyncMock(return_value={"status": "SUBMITTED", "score": 1}),
    )
    payload = QuizSubmit(
        answers=[QuizAnswerInput(question_id=301, selected_option="C")]
    )

    result = asyncio.run(service.finalize_saved_attempt(41, student, session, payload))

    assert result == {"status": "SUBMITTED", "score": 1}
    saved_update = session.execute.await_args_list[2]
    assert saved_update.args[1]["answers"] == '{"301": "C"}'


def test_finalize_saved_attempt_uses_timeout_status_after_expiry(monkeypatch):
    student = {"user_id": 7, "role": "student"}
    attempt = _attempt(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
    quiz = _quiz()
    completed = {
        **attempt,
        "score": 1,
        "submitted_at": datetime.now(timezone.utc),
        "attempt_status": "TIMED_OUT",
    }
    session = _session(FakeResult(datetime.now(timezone.utc)))
    service = QuizService()
    monkeypatch.setattr(
        QuizService,
        "_get_attempt_for_user",
        AsyncMock(side_effect=[(attempt, quiz), (completed, quiz)]),
    )
    monkeypatch.setattr(
        QuizService, "_questions_for_grading", AsyncMock(return_value=[{"question_id": 301}])
    )
    service._grade_attempt = AsyncMock(return_value=True)
    monkeypatch.setattr(QuizService, "_restore_user_context", AsyncMock())
    monkeypatch.setattr(
        QuizService, "_attempt_response", AsyncMock(return_value={"status": "TIMED_OUT", "score": 1})
    )

    payload = QuizSubmit(
        answers=[QuizAnswerInput(question_id=301, selected_option="C")]
    )
    result = asyncio.run(service.finalize_saved_attempt(41, student, session, payload))

    assert result == {"status": "TIMED_OUT", "score": 1}
    assert service._grade_attempt.await_args.kwargs["timed_out"] is True
    assert service._grade_attempt.await_args.args[3] == {301: "B"}
    session.commit.assert_awaited_once()


def test_finalize_saved_attempt_is_idempotent_for_completed_attempt(monkeypatch):
    student = {"user_id": 7, "role": "student"}
    completed = _attempt(submitted_at=datetime.now(timezone.utc))
    completed["attempt_status"] = "SUBMITTED"
    quiz = _quiz()
    session = _session()
    service = QuizService()
    monkeypatch.setattr(
        QuizService, "_get_attempt_for_user", AsyncMock(return_value=(completed, quiz))
    )
    service._grade_attempt = AsyncMock()
    monkeypatch.setattr(
        QuizService, "_attempt_response", AsyncMock(return_value={"status": "SUBMITTED", "score": 0})
    )

    result = asyncio.run(service.finalize_saved_attempt(41, student, session))

    assert result == {"status": "SUBMITTED", "score": 0}
    service._grade_attempt.assert_not_awaited()
    session.execute.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_finalize_saved_attempt_reports_unresolved_race(monkeypatch):
    student = {"user_id": 7, "role": "student"}
    attempt = _attempt()
    quiz = _quiz()
    session = _session(FakeResult(datetime.now(timezone.utc)))
    service = QuizService()
    monkeypatch.setattr(
        QuizService,
        "_get_attempt_for_user",
        AsyncMock(side_effect=[(attempt, quiz), (attempt, quiz)]),
    )
    monkeypatch.setattr(
        QuizService, "_questions_for_grading", AsyncMock(return_value=[])
    )
    service._grade_attempt = AsyncMock(return_value=False)
    monkeypatch.setattr(QuizService, "_restore_user_context", AsyncMock())

    with pytest.raises(HTTPException) as error:
        asyncio.run(service.finalize_saved_attempt(41, student, session))

    assert error.value.status_code == 409
    assert error.value.detail == "Attempt could not be finalized"
    session.rollback.assert_awaited_once()


def test_start_attempt_marks_existing_attempt_for_finalization(monkeypatch):
    student = {"user_id": 7, "role": "student"}
    session = _session(FakeResult(41))
    service = QuizService()
    existing = {"attempt_id": 41, "status": "IN_PROGRESS"}
    monkeypatch.setattr(QuizService, "_fetch_quiz", AsyncMock(return_value=_quiz()))
    monkeypatch.setattr(QuizService, "_require_enrollment", AsyncMock())
    service.get_attempt = AsyncMock(return_value=existing)

    result = asyncio.run(service.start_attempt(12, student, session))

    assert result == {**existing, "existing_attempt": True}
    service.get_attempt.assert_awaited_once_with(41, student, session)
