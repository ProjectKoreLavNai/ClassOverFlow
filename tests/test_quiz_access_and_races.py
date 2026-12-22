import asyncio
from unittest.mock import AsyncMock, Mock

from sqlalchemy.exc import IntegrityError

from app.api.v1.routes import quizzes as quiz_routes
from app.services.quiz_service import QuizService


def _result(value=None, rows=None):
    result = Mock()
    result.scalar_one_or_none.return_value = value
    result.mappings.return_value.one_or_none.return_value = value
    result.mappings.return_value.all.return_value = rows or []
    return result


def test_teacher_can_read_results_of_archived_course():
    quiz = {"quiz_id": 41, "course_id": 3, "is_active": False}
    course = {"course_id": 3, "teacher_id": 7, "is_active": False}
    session = Mock()
    session.execute = AsyncMock(
        side_effect=[
            _result(quiz), _result(course),
            _result(quiz), _result(course),
            _result(rows=[{"attempt_id": 51}]),
        ]
    )

    response = asyncio.run(
        quiz_routes.list_quiz_results(3, 41, {"user_id": 7, "role": "teacher"}, session)
    )

    assert response == {"data": [{"attempt_id": 51}]}


def test_concurrent_start_flags_the_existing_attempt(monkeypatch):
    service = QuizService()
    quiz = {
        "quiz_id": 41, "course_id": 3, "is_active": True, "status": "PUBLISHED",
        "duration_minutes": 10, "start_time": None, "end_time": None,
    }
    monkeypatch.setattr(QuizService, "_fetch_quiz", AsyncMock(return_value=quiz))
    monkeypatch.setattr(QuizService, "_require_enrollment", AsyncMock())
    monkeypatch.setattr(QuizService, "_restore_user_context", AsyncMock())
    monkeypatch.setattr(service, "get_attempt", AsyncMock(return_value={"attempt_id": 51}))
    session = Mock(rollback=AsyncMock(), commit=AsyncMock())
    session.execute = AsyncMock(
        side_effect=[_result(), IntegrityError("insert", {}, Exception()), _result(51)]
    )

    result = asyncio.run(service.start_attempt(41, {"user_id": 13, "role": "student"}, session))

    assert result == {"attempt_id": 51, "existing_attempt": True}
