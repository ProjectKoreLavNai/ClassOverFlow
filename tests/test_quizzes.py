import asyncio
import os
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

os.environ["STORAGE_BACKEND"] = "memory"
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-quiz-tests-32bytes")

from app.schemas.quiz import AIQuestionSet, QuizCreate, QuizGenerationRequest  # noqa: E402
from app.services.quiz_ai import (  # noqa: E402
    MCQGenerationProxy,
    chat_completions_endpoint,
    generation_cache_key,
    provider_http_error_message,
    question_fingerprint,
)
from app.services.quiz_service import QuizService, StandardMcqGradingStrategy  # noqa: E402


def _question(text: str = "What does SQL stand for?") -> dict:
    return {
        "question_text": text,
        "options": {
            "A": "Structured Query Language",
            "B": "Simple Question List",
            "C": "System Quality Level",
            "D": "Sequential Queue Logic",
        },
        "correct_option": "A",
        "explanation": "SQL is the standard language for relational databases.",
    }


def test_ai_question_output_requires_four_distinct_options_and_one_line_explanation():
    validated = AIQuestionSet.model_validate({"questions": [_question()]})
    assert validated.questions[0].options["A"] == "Structured Query Language"

    malformed = _question()
    malformed["options"] = {"A": "Same", "B": "Same", "C": "Third", "D": "Fourth"}
    with pytest.raises(ValidationError):
        AIQuestionSet.model_validate({"questions": [malformed]})

    multiline = _question()
    multiline["explanation"] = "First line.\nSecond line."
    with pytest.raises(ValidationError):
        AIQuestionSet.model_validate({"questions": [multiline]})


def test_ai_question_set_rejects_wrong_count_duplicate_and_prior_questions():
    valid = _question()
    with pytest.raises(ValueError, match="unexpected number"):
        MCQGenerationProxy._validate_output({"questions": [valid]}, 2, set())

    duplicate = _question()
    with pytest.raises(ValueError, match="duplicate"):
        MCQGenerationProxy._validate_output({"questions": [valid, duplicate]}, 2, set())

    fingerprint = question_fingerprint(valid)
    with pytest.raises(ValueError, match="previous generation"):
        MCQGenerationProxy._validate_output({"questions": [valid]}, 1, {fingerprint})


def test_generation_cache_key_tracks_safe_request_and_exclusions():
    first = generation_cache_key(
        topic="SQL joins",
        question_count=5,
        difficulty="medium",
        instructions="Use practical examples",
        excluded_fingerprints=[],
    )
    identical = generation_cache_key(
        topic="SQL joins",
        question_count=5,
        difficulty="medium",
        instructions="Use practical examples",
        excluded_fingerprints=[],
    )
    retry = generation_cache_key(
        topic="SQL joins",
        question_count=5,
        difficulty="medium",
        instructions="Use practical examples",
        excluded_fingerprints=["previous-question-hash"],
    )
    assert first == identical
    assert first != retry
    assert first != generation_cache_key(
        topic="SQL joins",
        question_count=5,
        difficulty="medium",
        instructions="Use practical examples",
        excluded_fingerprints=[],
        cache_scope=42,
    )


def test_chat_completions_endpoint_accepts_base_urls_and_full_endpoints():
    assert chat_completions_endpoint(
        "https://generativelanguage.googleapis.com/v1beta/openai/"
    ) == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert chat_completions_endpoint(
        "https://api.openai.com/v1/chat/completions"
    ) == "https://api.openai.com/v1/chat/completions"


def test_provider_http_errors_are_reported_without_exposing_response_content():
    assert "API key or model access" in provider_http_error_message(401)
    assert "endpoint or model" in provider_http_error_message(404)
    assert "quota or rate limit" in provider_http_error_message(429)


def test_standard_mcq_grading_awards_marks_only_for_correct_answers():
    questions = [
        {"question_id": 1, "correct_option": "A", "marks": Decimal("2.50")},
        {"question_id": 2, "correct_option": "C", "marks": Decimal("1.00")},
        {"question_id": 3, "correct_option": "B", "marks": Decimal("1.00")},
    ]
    graded = StandardMcqGradingStrategy().grade(questions, {1: "A", 2: "D"})

    assert [answer["earned_marks"] for answer in graded] == [
        Decimal("2.50"),
        Decimal("0"),
        Decimal("0"),
    ]
    assert [answer["is_correct"] for answer in graded] == [True, False, False]


def test_stored_attempt_answers_are_used_for_grading_and_invalid_entries_are_ignored():
    selected = QuizService._stored_answers(
        {"answers": {"1": "A", "2": "D", "3": "X", "not-a-question-id": "B"}}
    )
    questions = [
        {"question_id": 1, "correct_option": "A", "marks": Decimal("1.00")},
        {"question_id": 2, "correct_option": "C", "marks": Decimal("1.00")},
        {"question_id": 3, "correct_option": "B", "marks": Decimal("1.00")},
    ]

    graded = StandardMcqGradingStrategy().grade(questions, selected)

    assert [answer["selected_option"] for answer in graded] == ["A", "D", None]
    assert [answer["earned_marks"] for answer in graded] == [
        Decimal("1.00"),
        Decimal("0"),
        Decimal("0"),
    ]


def test_quiz_requires_timezone_aware_window_and_enough_total_marks():
    with pytest.raises(ValidationError):
        QuizCreate(
            title="Quiz",
            question_count=3,
            total_marks="0.02",
            duration_minutes=10,
        )
    with pytest.raises(ValidationError):
        QuizCreate(
            title="Quiz",
            question_count=1,
            total_marks="1",
            duration_minutes=10,
            start_time="2026-01-01T10:00:00",
        )
    with pytest.raises(ValidationError):
        QuizCreate(
            title="Quiz",
            question_count=1,
            total_marks="1",
            duration_minutes=None,
        )


def test_completed_attempt_withholds_answers_until_database_release_gate():
    class Result:
        def scalar_one(self):
            return False

    class Session:
        async def execute(self, statement, params):
            assert "quiz_answer_review_released" in str(statement)
            return Result()

    response = asyncio.run(
        QuizService()._attempt_response(
            Session(),
            {
                "attempt_id": 7,
                "quiz_id": 3,
                "started_at": None,
                "expires_at": None,
                "submitted_at": object(),
                "attempt_status": "SUBMITTED",
                "score": Decimal("1.00"),
            },
            {"quiz_id": 3, "total_marks": Decimal("1.00")},
            {"role": "student"},
        )
    )

    assert response["review_available"] is False
    assert "answers" not in response
    assert "correct_option" not in response


def test_released_attempt_review_is_derived_from_finalized_questions_and_saved_answers():
    question = {
        "question_id": 31,
        "quiz_id": 3,
        "question_text": "Which option is correct?",
        "option_a": "A",
        "option_b": "B",
        "option_c": "C",
        "option_d": "D",
        "correct_option": "B",
        "marks": Decimal("1.00"),
        "explanation": "The second option is correct.",
    }

    class Result:
        def __init__(self, value):
            self.value = value

        def scalar_one(self):
            return self.value

        def mappings(self):
            return self

        def all(self):
            return [self.value]

    class Session:
        async def execute(self, statement, params):
            if "quiz_answer_review_released" in str(statement):
                return Result(True)
            assert "question_kind = 'FINALIZED'" in str(statement)
            return Result(question)

    response = asyncio.run(
        QuizService()._attempt_response(
            Session(),
            {
                "attempt_id": 8,
                "quiz_id": 3,
                "started_at": None,
                "expires_at": None,
                "submitted_at": object(),
                "attempt_status": "SUBMITTED",
                "score": Decimal("1.00"),
                "answers": {"31": "B"},
            },
            {"quiz_id": 3, "total_marks": Decimal("1.00")},
            {"role": "student"},
        )
    )

    assert response["answers"][0]["selected_option"] == "B"
    assert response["answers"][0]["correct_option"] == "B"
    assert response["answers"][0]["is_correct"] is True
    assert response["answers"][0]["earned_marks"] == Decimal("1.00")
    assert {
        response["answers"][0][f"option_{letter.lower()}"]
        for letter in "ABCD"
    } == {"A", "B", "C", "D"}


def test_delete_draft_quiz_is_teacher_scoped_and_rejects_non_drafts_or_attempts():
    from fastapi import HTTPException

    class Result:
        def __init__(self, row=None, scalar=None):
            self.row = row
            self.scalar = scalar

        def mappings(self):
            return self

        def one_or_none(self):
            return self.row

        def scalar_one(self):
            return self.scalar

        def scalar_one_or_none(self):
            return self.scalar

    class Session:
        def __init__(self, quiz_status="DRAFT", has_attempts=False):
            self.quiz_status = quiz_status
            self.has_attempts = has_attempts
            self.deleted = False
            self.committed = False

        async def execute(self, statement, params):
            sql = str(statement)
            if "FROM public.quizzes q" in sql:
                return Result(
                    {
                        "quiz_id": 3,
                        "course_id": 9,
                        "created_by": 12,
                        "title": "Quiz",
                        "topic_id": None,
                        "question_count": 1,
                        "total_marks": Decimal("1.00"),
                        "duration_minutes": 10,
                        "start_time": None,
                        "end_time": None,
                        "status": self.quiz_status,
                        "created_at": datetime.now(timezone.utc),
                    }
                )
            if "FROM public.courses" in sql:
                return Result({"course_id": 9, "teacher_id": 12})
            if "SELECT EXISTS (SELECT 1 FROM public.quiz_attempts" in sql:
                return Result(scalar=self.has_attempts)
            if "DELETE FROM public.quizzes" in sql:
                self.deleted = True
                assert "status = 'DRAFT'" in sql
                return Result(scalar=3)
            raise AssertionError(f"Unexpected query: {sql}")

        async def commit(self):
            self.committed = True

        async def rollback(self):
            return None

    user = {"user_id": 12, "role": "teacher"}
    session = Session()
    result = asyncio.run(QuizService.delete_draft_quiz(3, user, session))
    assert result == {"quiz_id": 3, "deleted": True}
    assert session.deleted and session.committed

    for rejected_session in (Session(quiz_status="PUBLISHED"), Session(has_attempts=True)):
        with pytest.raises(HTTPException) as error:
            asyncio.run(QuizService.delete_draft_quiz(3, user, rejected_session))
        assert error.value.status_code == 409
        assert not rejected_session.deleted


def test_start_attempt_rejects_legacy_quiz_without_finite_duration():
    from fastapi import HTTPException

    class Result:
        def __init__(self, row=None, scalar=None):
            self.row = row
            self.scalar = scalar

        def mappings(self):
            return self

        def one_or_none(self):
            return self.row

        def scalar_one_or_none(self):
            return self.scalar

    class Session:
        def __init__(self):
            self.statements = []

        async def execute(self, statement, params):
            sql = str(statement)
            self.statements.append(sql)
            if "FROM public.quizzes q" in sql:
                return Result(
                    {
                        "quiz_id": 3,
                        "course_id": 9,
                        "created_by": 12,
                        "title": "Quiz",
                        "topic_id": None,
                        "question_count": 1,
                        "total_marks": Decimal("1.00"),
                        "duration_minutes": None,
                        "start_time": None,
                        "end_time": None,
                        "status": "PUBLISHED",
                        "created_at": datetime.now(timezone.utc),
                    }
                )
            if "FROM public.enrollments" in sql:
                return Result(scalar=1)
            if "FROM public.quiz_attempts" in sql:
                return Result(scalar=None)
            raise AssertionError(f"Unexpected query: {sql}")

    session = Session()
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            QuizService().start_attempt(
                3,
                {"user_id": 20, "role": "student"},
                session,
            )
        )

    assert error.value.status_code == 409
    assert not any("INSERT INTO public.quiz_attempts" in query for query in session.statements)


def test_generation_request_rejects_private_records_and_credentials():
    with pytest.raises(ValidationError):
        QuizGenerationRequest(
            topic="SQL",
            question_count=4,
            instructions="student marks: learner@example.edu received 80",
        )
    with pytest.raises(ValidationError):
        QuizGenerationRequest(
            topic="API security",
            question_count=4,
            instructions="password=not-for-sharing",
        )
