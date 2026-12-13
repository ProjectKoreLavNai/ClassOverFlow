import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock

from pydantic import ValidationError
import pytest

from app.schemas.quiz import QuizTimingUpdate
from app.services.quiz_service import QuizService


class UpdatedQuizResult:
    def mappings(self):
        return self

    def one(self):
        return {
            "quiz_id": 41,
            "duration_minutes": 30,
            "start_time": None,
            "end_time": None,
        }


def test_quiz_timing_update_requires_valid_duration_and_window():
    valid_time = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    assert QuizTimingUpdate(
        duration_minutes=30,
        start_time=valid_time,
        end_time=None,
    ).duration_minutes == 30

    with pytest.raises(ValidationError):
        QuizTimingUpdate(
            duration_minutes=601,
            start_time=valid_time,
            end_time=None,
        )
    with pytest.raises(ValidationError):
        QuizTimingUpdate(
            duration_minutes=30,
            start_time=valid_time,
            end_time=valid_time,
        )


def test_update_quiz_timing_saves_all_timing_fields(monkeypatch):
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(return_value=UpdatedQuizResult())
    session.commit = AsyncMock()
    teacher = {"user_id": 7, "role": "teacher"}
    monkeypatch.setattr(
        QuizService,
        "_require_quiz_teacher",
        AsyncMock(return_value={"quiz_id": 41}),
    )
    payload = QuizTimingUpdate(
        duration_minutes=30,
        start_time=None,
        end_time=None,
    )

    result = asyncio.run(
        QuizService.update_quiz_timing(41, payload, teacher, session)
    )

    assert result["duration_minutes"] == 30
    assert session.execute.await_args.args[1] == {
        "quiz_id": 41,
        "duration_minutes": 30,
        "start_time": None,
        "end_time": None,
    }
    session.commit.assert_awaited_once()
