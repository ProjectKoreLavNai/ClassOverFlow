import asyncio
from unittest.mock import AsyncMock

from app.services.quiz_service import QuizService


class ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value

    def scalar_one_or_none(self):
        return self.value


class QuizRowsResult:
    def mappings(self):
        return self

    def all(self):
        return [{
            "quiz_id": 41,
            "results_released": True,
            "student_attempt_status": "ABSENT",
            "student_score": 0,
            "total_marks": 5,
        }]


def test_ended_quiz_releases_absent_zero_mark_result(monkeypatch):
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(
        side_effect=[
            ScalarResult(1),
            ScalarResult(True),
            ScalarResult(0),
            QuizRowsResult(),
        ]
    )
    session.commit = AsyncMock()
    student = {"user_id": 13, "role": "student"}
    monkeypatch.setattr(QuizService, "_restore_user_context", AsyncMock())

    quizzes = asyncio.run(QuizService.list_course_quizzes(3, student, session))

    assert quizzes[0]["results_released"] is True
    assert quizzes[0]["student_attempt_status"] == "ABSENT"
    assert quizzes[0]["student_score"] == 0
    session.commit.assert_awaited_once()
    assert "public.finalize_expired_quiz_attempts()" in str(
        session.execute.await_args_list[2].args[0]
    )
    result_query = str(session.execute.await_args_list[3].args[0])
    assert "public.quiz_answer_review_released(q.quiz_id)" in result_query
    assert "COALESCE(attempt.score, 0)" in result_query
