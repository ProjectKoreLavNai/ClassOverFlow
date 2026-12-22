#PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/AI_Quizzes_and_Attempts/test_ai_quiz_and_attempt_cases.py
import asyncio
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, Mock
import httpx

from fastapi import HTTPException
from pydantic import ValidationError
import pytest

from app.schemas.quiz import (
    AIQuestion,
    AIQuestionSet,
    QuizCreate,
    QuizFinalize,
    QuizGenerationRequest,
    QuizQuestionSelection,
    QuizSubmit,
    QuizTimingUpdate,
)
from app.services import quiz_service as quiz_service_module
from app.services.quiz_ai import settings as quiz_ai_settings
from app.services.quiz_ai import (
    MCQGenerationProxy,
    generation_cache_key,
    question_fingerprint,
)
from app.services.quiz_service import QuizService


class FakeResult:
    def __init__(self, value=None, rows=None):
        self.value = value
        self.rows = rows or []

    def scalar_one(self):
        return self.value

    def scalar_one_or_none(self):
        return self.value

    def mappings(self):
        return self

    def one(self):
        return self.value

    def one_or_none(self):
        if self.value is not None:
            return self.value
        return self.rows[0] if self.rows else None

    def all(self):
        return self.rows


def fake_session(*results):
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(side_effect=results)
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    return session


def question_payload(question_text="Question 1"):
    return {
        "question_text": question_text,
        "options": {"A": "One", "B": "Two", "C": "Three", "D": "Four"},
        "correct_option": "A",
        "explanation": "Option A is correct.",
    }


def test_aq01_quiz_creation_payload_validation():
    valid = QuizCreate(
        title="  Quiz title  ",
        topic_id=2,
        question_count=2,
        total_marks=Decimal("2.00"),
        duration_minutes=30,
    )
    assert valid.title == "Quiz title"
    assert len(
        QuizCreate(
            title="x" * 200,
            question_count=1,
            total_marks=Decimal("1"),
            duration_minutes=1,
        ).title
    ) == 200

    invalid_payloads = (
        {"title": " ", "question_count": 1, "total_marks": 1, "duration_minutes": 1},
        {"title": "x" * 201, "question_count": 1, "total_marks": 1, "duration_minutes": 1},
        {"title": "Quiz", "topic_id": 0, "question_count": 1, "total_marks": 1, "duration_minutes": 1},
        {"title": "Quiz", "question_count": 0, "total_marks": 1, "duration_minutes": 1},
        {"title": "Quiz", "question_count": 101, "total_marks": 101, "duration_minutes": 1},
        {"title": "Quiz", "question_count": 1, "total_marks": 0, "duration_minutes": 1},
        {"title": "Quiz", "question_count": 2, "total_marks": Decimal("0.01"), "duration_minutes": 1},
        {"title": "Quiz", "question_count": 1, "total_marks": 1, "duration_minutes": 0},
        {"title": "Quiz", "question_count": 1, "total_marks": 1, "duration_minutes": 601},
        {
            "title": "Quiz",
            "question_count": 1,
            "total_marks": 1,
            "duration_minutes": 1,
            "start_time": datetime(2026, 12, 17, 10),
        },
    )
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            QuizCreate(**payload)


def test_aq02_quiz_timing_payload_validation():
    start = datetime(2026, 12, 17, 10, tzinfo=timezone.utc)
    assert QuizTimingUpdate(
        duration_minutes=30, start_time=start, end_time=None
    ).duration_minutes == 30

    for duration in (0, 601):
        with pytest.raises(ValidationError):
            QuizTimingUpdate(duration_minutes=duration, start_time=None, end_time=None)
    for start_time, end_time in (
        (start, start),
        (start, datetime(2026, 12, 17, 9, tzinfo=timezone.utc)),
        (datetime(2026, 12, 17, 10), None),
        (None, datetime(2026, 12, 17, 11)),
    ):
        with pytest.raises(ValidationError):
            QuizTimingUpdate(
                duration_minutes=30, start_time=start_time, end_time=end_time
            )


def test_aq03_ai_generation_request_validation_and_sensitive_content_rejection():
    valid = QuizGenerationRequest(
        topic_id=1, question_count=3, difficulty="  medium  ", instructions=""
    )
    assert valid.difficulty == "medium"

    invalid_payloads = (
        {"topic_id": 0, "question_count": 1},
        {"topic_id": 1, "question_count": 0},
        {"topic_id": 1, "question_count": 101},
        {"topic_id": 1, "question_count": 1, "difficulty": " "},
        {"topic_id": 1, "question_count": 1, "instructions": "x" * 2001},
        {"topic_id": 1, "question_count": 1, "instructions": "student@example.com"},
        {"topic_id": 1, "question_count": 1, "instructions": "api_key=abc123"},
        {"topic_id": 1, "question_count": 1, "instructions": "student marks: 95"},
    )
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            QuizGenerationRequest(**payload)


def test_aq04_question_selection_and_finalization_payload_validation():
    assert QuizQuestionSelection(generation_question_ids=[1, 2]).generation_question_ids == [1, 2]
    assert QuizFinalize().generation_question_ids == []
    assert QuizFinalize(generation_question_ids=[1, 2]).generation_question_ids == [1, 2]

    for payload in ([], [0], [-1], [1, 1]):
        with pytest.raises(ValidationError):
            QuizQuestionSelection(generation_question_ids=payload)
    for payload in ([0], [-1], [1, 1]):
        with pytest.raises(ValidationError):
            QuizFinalize(generation_question_ids=payload)


def test_aq05_attempt_answer_payload_validation():
    valid = QuizSubmit(
        answers=[
            {"question_id": 1, "selected_option": "A"},
            {"question_id": 2, "selected_option": None},
        ]
    )
    assert len(valid.answers) == 2

    for answers in (
        [{"question_id": 0, "selected_option": "A"}],
        [{"question_id": 1, "selected_option": "E"}],
        [{"question_id": 1, "selected_option": "A"}, {"question_id": 1, "selected_option": "B"}],
        [{"question_id": index, "selected_option": "A"} for index in range(1, 102)],
    ):
        with pytest.raises(ValidationError):
            QuizSubmit(answers=answers)


def test_aq06_ai_generated_mcq_output_validation():
    valid_set = AIQuestionSet.model_validate({"questions": [question_payload()]})
    assert valid_set.questions[0].correct_option == "A"

    invalid_questions = (
        {**question_payload(), "unexpected": True},
        {**question_payload(), "options": {"A": "One", "B": "Two", "C": "Three"}},
        {**question_payload(), "correct_option": "E"},
        {**question_payload(), "question_text": " "},
        {**question_payload(), "options": {"A": "Same", "B": "Same", "C": "Three", "D": "Four"}},
        {**question_payload(), "explanation": "First line\nSecond line"},
    )
    for question in invalid_questions:
        with pytest.raises(ValidationError):
            AIQuestion.model_validate(question)

    with pytest.raises(ValueError, match="unexpected number"):
        MCQGenerationProxy._validate_output(
            {"questions": [question_payload()]}, 2, set()
        )
    with pytest.raises(ValueError, match="duplicate questions"):
        MCQGenerationProxy._validate_output(
            {"questions": [question_payload(), question_payload()]}, 2, set()
        )
    with pytest.raises(ValueError, match="previous generation"):
        MCQGenerationProxy._validate_output(
            {"questions": [question_payload()]},
            1,
            {question_fingerprint({"question_text": "Question 1"})},
        )


def test_aq07_course_teacher_can_create_quiz(monkeypatch):
    teacher = {"user_id": 7, "role": "teacher"}
    quiz_row = {
        "quiz_id": 41,
        "course_id": 3,
        "title": "Quiz",
        "status": "DRAFT",
    }
    session = fake_session(FakeResult(1), FakeResult(quiz_row))
    monkeypatch.setattr(
        QuizService, "_require_course_teacher", AsyncMock(return_value={"course_id": 3})
    )
    payload = QuizCreate(
        title="Quiz",
        topic_id=12,
        question_count=2,
        total_marks=Decimal("5"),
        duration_minutes=30,
    )

    result = asyncio.run(QuizService.create_quiz(3, payload, teacher, session))

    assert result == quiz_row
    assert session.execute.await_args_list[0].args[1] == {"topic_id": 12, "course_id": 3}
    assert session.execute.await_args_list[1].args[1] == {
        "course_id": 3,
        "created_by": 7,
        "title": "Quiz",
        "topic_id": 12,
        "question_count": 2,
        "total_marks": Decimal("5"),
        "duration_minutes": 30,
        "start_time": None,
        "end_time": None,
    }
    session.commit.assert_awaited_once()


@pytest.mark.parametrize(
    ("user", "expected_status"),
    [
        ({"user_id": 8, "role": "student"}, 403),
        ({"user_id": 9, "role": "admin"}, 403),
        ({"user_id": 10, "role": "teacher"}, 403),
    ],
)
def test_aq08_quiz_creation_rejects_users_without_course_teacher_permission(
    user, expected_status
):
    session = fake_session(FakeResult(None))
    payload = QuizCreate(
        title="Quiz", question_count=1, total_marks=Decimal("1"), duration_minutes=10
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(QuizService.create_quiz(3, payload, user, session))

    assert error.value.status_code == expected_status
    assert not any("INSERT INTO public.quizzes" in str(call.args[0]) for call in session.execute.await_args_list)
    session.commit.assert_not_awaited()


def test_aq09_archived_course_rejects_quiz_creation(monkeypatch):
    teacher = {"user_id": 7, "role": "teacher"}
    session = fake_session(FakeResult({"course_id": 3, "is_active": False}))
    payload = QuizCreate(
        title="Quiz", question_count=1, total_marks=Decimal("1"), duration_minutes=10
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(QuizService.create_quiz(3, payload, teacher, session))

    assert error.value.status_code == 409
    session.commit.assert_not_awaited()
    assert session.execute.await_count == 1


def test_aq10_course_teacher_can_update_quiz_timing(monkeypatch):
    updated = {
        "quiz_id": 41,
        "duration_minutes": 45,
        "start_time": None,
        "end_time": None,
    }
    session = fake_session(FakeResult(updated))
    teacher = {"user_id": 7, "role": "teacher"}
    monkeypatch.setattr(
        QuizService, "_require_quiz_teacher", AsyncMock(return_value={"quiz_id": 41})
    )
    payload = QuizTimingUpdate(duration_minutes=45, start_time=None, end_time=None)

    result = asyncio.run(QuizService.update_quiz_timing(41, payload, teacher, session))

    assert result == updated
    assert session.execute.await_args.args[1] == {
        "quiz_id": 41,
        "duration_minutes": 45,
        "start_time": None,
        "end_time": None,
    }
    session.commit.assert_awaited_once()


def test_aq11_timing_update_rejects_non_teacher_and_missing_quiz(monkeypatch):
    student = {"user_id": 8, "role": "student"}
    teacher = {"user_id": 7, "role": "teacher"}
    payload = QuizTimingUpdate(duration_minutes=30, start_time=None, end_time=None)

    with pytest.raises(HTTPException) as forbidden:
        asyncio.run(
            QuizService.update_quiz_timing(
                41,
                payload,
                student,
                fake_session(
                    FakeResult(
                        {
                            "quiz_id": 41,
                            "course_id": 3,
                            "is_active": True,
                        }
                    )
                ),
            )
        )
    assert forbidden.value.status_code == 403

    monkeypatch.setattr(
        QuizService, "_fetch_quiz", AsyncMock(side_effect=HTTPException(404, "Quiz not found"))
    )
    with pytest.raises(HTTPException) as missing:
        asyncio.run(
            QuizService.update_quiz_timing(999, payload, teacher, fake_session())
        )
    assert missing.value.status_code == 404


def test_aq12_delete_only_draft_quizzes_without_attempts(monkeypatch):
    teacher = {"user_id": 7, "role": "teacher"}
    monkeypatch.setattr(
        QuizService, "_require_quiz_teacher", AsyncMock(return_value={"status": "DRAFT"})
    )
    session = fake_session(FakeResult(False), FakeResult(41))

    result = asyncio.run(QuizService.delete_draft_quiz(41, teacher, session))

    assert result == {"quiz_id": 41, "deleted": True}
    assert "DELETE FROM public.quizzes" in str(session.execute.await_args_list[1].args[0])
    session.commit.assert_awaited_once()

    for quiz_status in ("PUBLISHED", "CLOSED"):
        monkeypatch.setattr(
            QuizService,
            "_require_quiz_teacher",
            AsyncMock(return_value={"status": quiz_status}),
        )
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                QuizService.delete_draft_quiz(41, teacher, fake_session())
            )
        assert error.value.status_code == 409

    monkeypatch.setattr(
        QuizService,
        "_require_quiz_teacher",
        AsyncMock(side_effect=HTTPException(status_code=404, detail="Quiz not found")),
    )
    with pytest.raises(HTTPException) as missing:
        asyncio.run(QuizService.delete_draft_quiz(999, teacher, fake_session()))
    assert missing.value.status_code == 404


def test_aq13_generation_stores_candidates_for_valid_syllabus_topic(monkeypatch):
    teacher = {"user_id": 7, "role": "teacher"}
    quiz = {
        "quiz_id": 41,
        "course_id": 3,
        "status": "DRAFT",
        "total_marks": Decimal("5"),
        "question_count": 1,
    }
    ai_question = AIQuestion.model_validate(question_payload())
    proxy = type("FakeProxy", (), {"generate": AsyncMock(return_value=[ai_question])})()
    session = fake_session(
        FakeResult(rows=[{"topic_name": "Fractions"}]),
        FakeResult(),
        FakeResult(False),
        FakeResult(rows=[]),
        FakeResult(92),
        FakeResult(),
        FakeResult(rows=[]),
        FakeResult(),
        FakeResult(),
        FakeResult(),
        FakeResult(),
    )
    monkeypatch.setattr(QuizService, "_require_quiz_teacher", AsyncMock(return_value=quiz))
    monkeypatch.setattr(
        QuizService,
        "get_generation",
        AsyncMock(return_value={"generation_id": 92, "status": "COMPLETED", "questions": []}),
    )
    service = QuizService(ai_proxy=proxy)
    payload = QuizGenerationRequest(topic_id=12, question_count=1)

    result = asyncio.run(service.generate_questions(41, payload, teacher, session))

    assert result["generation_id"] == 92
    proxy.generate.assert_awaited_once()
    assert proxy.generate.await_args.kwargs["topic"] == "Fractions"
    assert "INSERT INTO public.questions" in str(session.execute.await_args_list[8].args[0])
    assert "'CANDIDATE'" in str(session.execute.await_args_list[8].args[0])
    assert "'COMPLETED'" in str(session.execute.await_args_list[9].args[0])
    assert session.commit.await_count == 3


def test_aq14_generation_rejects_topic_outside_quiz_course(monkeypatch):
    teacher = {"user_id": 7, "role": "teacher"}
    quiz = {"quiz_id": 41, "course_id": 3, "status": "DRAFT"}
    session = fake_session(FakeResult(None))
    proxy = type("FakeProxy", (), {"generate": AsyncMock()})()
    monkeypatch.setattr(QuizService, "_require_quiz_teacher", AsyncMock(return_value=quiz))

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            QuizService(ai_proxy=proxy).generate_questions(
                41,
                QuizGenerationRequest(topic_id=99, question_count=1),
                teacher,
                session,
            )
        )

    assert error.value.status_code == 422
    assert "course" in error.value.detail
    proxy.generate.assert_not_awaited()
    assert session.execute.await_count == 1


def test_aq15_generation_rejects_sensitive_instructions_and_topic(monkeypatch):
    with pytest.raises(ValidationError):
        QuizGenerationRequest(
            topic_id=12, question_count=1, instructions="Student email: student@example.com"
        )

    teacher = {"user_id": 7, "role": "teacher"}
    quiz = {"quiz_id": 41, "course_id": 3, "status": "DRAFT"}
    session = fake_session(FakeResult(rows=[{"topic_name": "Student email: learner@example.com"}]))
    proxy = type("FakeProxy", (), {"generate": AsyncMock()})()
    monkeypatch.setattr(QuizService, "_require_quiz_teacher", AsyncMock(return_value=quiz))

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            QuizService(ai_proxy=proxy).generate_questions(
                41,
                QuizGenerationRequest(topic_id=12, question_count=1),
                teacher,
                session,
            )
        )

    assert error.value.status_code == 422
    assert "personal contact details" in error.value.detail
    proxy.generate.assert_not_awaited()
    assert session.execute.await_count == 1


def test_aq16_generation_rejects_second_pending_request(monkeypatch):
    teacher = {"user_id": 7, "role": "teacher"}
    quiz = {"quiz_id": 41, "course_id": 3, "status": "DRAFT"}
    session = fake_session(
        FakeResult(rows=[{"topic_name": "Fractions"}]),
        FakeResult(),
        FakeResult(True),
    )
    proxy = type("FakeProxy", (), {"generate": AsyncMock()})()
    monkeypatch.setattr(QuizService, "_require_quiz_teacher", AsyncMock(return_value=quiz))

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            QuizService(ai_proxy=proxy).generate_questions(
                41,
                QuizGenerationRequest(topic_id=12, question_count=1),
                teacher,
                session,
            )
        )

    assert error.value.status_code == 409
    assert "already running" in error.value.detail
    proxy.generate.assert_not_awaited()
    session.commit.assert_not_awaited()


class FakeProviderClient:
    def __init__(self, *, response=None, error=None):
        self.response = response
        self.error = error

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    async def post(self, *args, **kwargs):
        if self.error is not None:
            raise self.error
        return self.response


def _generation_failure_session():
    return fake_session(
        FakeResult(rows=[{"topic_name": "Fractions"}]),
        FakeResult(),
        FakeResult(False),
        FakeResult(rows=[]),
        FakeResult(92),
        FakeResult(),
        FakeResult(rows=[]),
        FakeResult(),
        FakeResult(),
        FakeResult(),
        FakeResult(),
    )


def _assert_generation_failure_recorded(monkeypatch, provider_error, expected_status):
    teacher = {"user_id": 7, "role": "teacher"}
    quiz = {
        "quiz_id": 41,
        "course_id": 3,
        "status": "DRAFT",
        "total_marks": Decimal("5"),
        "question_count": 1,
    }
    session = _generation_failure_session()
    proxy = type(
        "FailureProxy", (), {"generate": AsyncMock(side_effect=provider_error)}
    )()
    monkeypatch.setattr(QuizService, "_require_quiz_teacher", AsyncMock(return_value=quiz))

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            QuizService(ai_proxy=proxy).generate_questions(
                41,
                QuizGenerationRequest(topic_id=12, question_count=1),
                teacher,
                session,
            )
        )

    assert error.value.status_code == expected_status
    failed_update = session.execute.await_args_list[8]
    assert "'FAILED'" in str(failed_update.args[0])
    assert failed_update.args[1]["failure_reason"] == error.value.detail
    assert session.rollback.await_count == 1
    assert session.commit.await_count == 3
    return error.value


@pytest.mark.parametrize(
    ("failure_kind", "expected_status", "expected_detail"),
    [
        ("missing_key", 503, "not configured"),
        ("timeout", 502, "before timeout"),
        ("invalid_json", 502, "not valid JSON"),
        ("malformed_output", 502, "malformed MCQ output"),
        ("quota", 503, "quota or rate limit"),
        ("authentication", 502, "rejected the API key"),
        ("provider_server", 503, "temporarily unavailable"),
    ],
)
def test_aq17_provider_failures_are_reported_and_generation_marked_failed(
    monkeypatch, failure_kind, expected_status, expected_detail
):
    request = httpx.Request("POST", "https://provider.invalid/chat/completions")
    if failure_kind == "missing_key":
        monkeypatch.setattr(quiz_ai_settings, "ai_api_key", None)
    else:
        monkeypatch.setattr(quiz_ai_settings, "ai_api_key", "test-api-key")

    if failure_kind == "timeout":
        client = FakeProviderClient(
            error=httpx.ConnectTimeout("connection timed out", request=request)
        )
    elif failure_kind == "invalid_json":
        client = FakeProviderClient(
            response=httpx.Response(200, text="not-json", request=request)
        )
    elif failure_kind == "malformed_output":
        client = FakeProviderClient(
            response=httpx.Response(
                200,
                json={
                    "choices": [
                        {"message": {"content": json.dumps({"questions": [{"invalid": True}]})}}
                    ]
                },
                request=request,
            )
        )
    else:
        status_code = {"quota": 429, "authentication": 401, "provider_server": 503}.get(
            failure_kind
        )
        client = FakeProviderClient(
            response=httpx.Response(
                status_code,
                json={"error": "mock provider error"},
                request=request,
            )
        )
    monkeypatch.setattr(
        "app.services.quiz_ai.httpx.AsyncClient",
        lambda timeout: client,
    )

    proxy = MCQGenerationProxy()
    with pytest.raises((RuntimeError, ValueError)) as provider_error:
        asyncio.run(
            proxy._request_provider(
                topic="Fractions",
                question_count=1,
                difficulty="medium",
                instructions="",
                excluded_questions=[],
            )
        )
    assert expected_detail in str(provider_error.value)

    service_error = _assert_generation_failure_recorded(
        monkeypatch, provider_error.value, expected_status
    )
    assert expected_detail in service_error.detail


@pytest.mark.parametrize(
    "duplicate_error",
    [
        ValueError("AI returned duplicate questions"),
        ValueError("AI repeated questions from a previous generation"),
    ],
)
def test_aq18_duplicate_questions_fail_and_mark_generation(
    monkeypatch, duplicate_error
):
    error = _assert_generation_failure_recorded(monkeypatch, duplicate_error, 502)
    assert "question" in error.detail


def test_aq19_matching_generation_uses_cache_and_cache_key_is_scoped(monkeypatch):
    teacher = {"user_id": 7, "role": "teacher"}
    quiz = {
        "quiz_id": 41,
        "course_id": 3,
        "status": "DRAFT",
        "total_marks": Decimal("5"),
        "question_count": 1,
    }
    cached_row = {
        "question_text": "Cached question",
        "option_a": "One",
        "option_b": "Two",
        "option_c": "Three",
        "option_d": "Four",
        "correct_option": "A",
        "explanation": "Option A is correct.",
    }
    session = fake_session(
        FakeResult(rows=[{"topic_name": "Fractions"}]),
        FakeResult(),
        FakeResult(False),
        FakeResult(rows=[]),
        FakeResult(92),
        FakeResult(),
        FakeResult(rows=[cached_row]),
        FakeResult(),
        FakeResult(),
        FakeResult(),
    )
    proxy = MCQGenerationProxy()
    proxy._request_provider = AsyncMock(side_effect=AssertionError("provider must not be called"))
    monkeypatch.setattr(QuizService, "_require_quiz_teacher", AsyncMock(return_value=quiz))
    monkeypatch.setattr(
        QuizService,
        "get_generation",
        AsyncMock(return_value={"generation_id": 92, "status": "COMPLETED"}),
    )

    result = asyncio.run(
        QuizService(ai_proxy=proxy).generate_questions(
            41,
            QuizGenerationRequest(topic_id=12, question_count=1),
            teacher,
            session,
        )
    )

    assert result["status"] == "COMPLETED"
    proxy._request_provider.assert_not_awaited()
    assert session.commit.await_count == 2

    base = {
        "topic": "Fractions",
        "topic_id": 12,
        "question_count": 2,
        "difficulty": "medium",
        "instructions": "Practice",
        "excluded_fingerprints": ["old-fingerprint"],
        "cache_scope": 7,
    }

    def cache_key(**changes):
        return generation_cache_key(**(base | changes))

    baseline = cache_key()
    for changed in (
        {"topic": "Algebra"},
        {"difficulty": "hard"},
        {"instructions": "Exam practice"},
        {"excluded_fingerprints": ["another-fingerprint"]},
        {"cache_scope": 8},
    ):
        assert cache_key(**changed) != baseline
    original_model = quiz_ai_settings.ai_model
    monkeypatch.setattr(quiz_ai_settings, "ai_model", "alternate-model")
    assert cache_key() != baseline
    monkeypatch.setattr(quiz_ai_settings, "ai_model", original_model)


def test_aq20_select_and_deselect_generated_questions(monkeypatch):
    teacher = {"user_id": 7, "role": "teacher"}
    quiz = {"quiz_id": 41, "status": "DRAFT", "question_count": 2}
    selected_rows = [
        {"generation_question_id": 10},
        {"generation_question_id": 11},
    ]
    monkeypatch.setattr(QuizService, "_require_quiz_teacher", AsyncMock(return_value=quiz))
    monkeypatch.setattr(QuizService, "_ensure_not_finalized", AsyncMock())

    select_session = fake_session(
        FakeResult(rows=[(11,)]),
        FakeResult(rows=[(10,)]),
        FakeResult(),
        FakeResult(rows=selected_rows),
    )
    selected = asyncio.run(
        QuizService.select_questions(
            41, QuizQuestionSelection(generation_question_ids=[11]), teacher, select_session
        )
    )
    assert selected == selected_rows
    assert select_session.execute.await_args_list[2].args[1]["candidate_ids"] == [11]
    select_session.commit.assert_awaited_once()

    monkeypatch.setattr(
        QuizService,
        "_require_quiz_teacher",
        AsyncMock(return_value={**quiz, "status": "PUBLISHED"}),
    )
    published_session = fake_session()
    with pytest.raises(HTTPException) as published:
        asyncio.run(
            QuizService.select_questions(
                41,
                QuizQuestionSelection(generation_question_ids=[11]),
                teacher,
                published_session,
            )
        )
    assert published.value.status_code == 409
    published_session.execute.assert_not_awaited()
    published_session.commit.assert_not_awaited()
    monkeypatch.setattr(
        QuizService, "_require_quiz_teacher", AsyncMock(return_value=quiz)
    )

    overflow_session = fake_session(
        FakeResult(rows=[(11,), (12,)]),
        FakeResult(rows=[(10,)]),
    )
    with pytest.raises(HTTPException) as overflow:
        asyncio.run(
            QuizService.select_questions(
                41,
                QuizQuestionSelection(generation_question_ids=[11, 12]),
                teacher,
                overflow_session,
            )
        )
    assert overflow.value.status_code == 409
    overflow_session.commit.assert_not_awaited()

    deselect_session = fake_session(
        FakeResult(11),
        FakeResult(rows=[{"generation_question_id": 10}]),
    )
    remaining = asyncio.run(
        QuizService.deselect_question(41, 11, teacher, deselect_session)
    )
    assert remaining == [{"generation_question_id": 10}]
    assert deselect_session.execute.await_args_list[0].args[1]["question_id"] == 11
    deselect_session.commit.assert_awaited_once()


def test_aq21_finalize_exact_selection_and_distribute_marks(monkeypatch):
    teacher = {"user_id": 7, "role": "teacher"}
    quiz = {
        "quiz_id": 41,
        "status": "DRAFT",
        "question_count": 3,
        "total_marks": Decimal("10.00"),
    }
    candidates = [
        {"generation_question_id": 101, "question_fingerprint": "first"},
        {"generation_question_id": 102, "question_fingerprint": "second"},
        {"generation_question_id": 103, "question_fingerprint": "third"},
    ]
    monkeypatch.setattr(QuizService, "_require_quiz_teacher", AsyncMock(return_value=quiz))
    monkeypatch.setattr(QuizService, "_ensure_not_finalized", AsyncMock())
    session = fake_session(
        FakeResult(rows=candidates),
        FakeResult(501),
        FakeResult(502),
        FakeResult(503),
    )

    result = asyncio.run(QuizService.finalize_questions(41, None, teacher, session))

    assert result == {"quiz_id": 41, "finalized": True, "question_ids": [501, 502, 503]}
    updates = session.execute.await_args_list[1:]
    assert [call.args[1]["marks"] for call in updates] == [
        Decimal("3.34"),
        Decimal("3.33"),
        Decimal("3.33"),
    ]
    assert all("'FINALIZED'" in str(call.args[0]) for call in updates)
    session.commit.assert_awaited_once()

    for incomplete_rows in (
        candidates[:2],
        [candidates[0], {**candidates[1], "question_fingerprint": "first"}, candidates[2]],
    ):
        invalid_session = fake_session(FakeResult(rows=incomplete_rows))
        with pytest.raises(HTTPException) as invalid:
            asyncio.run(
                QuizService.finalize_questions(41, None, teacher, invalid_session)
            )
        assert invalid.value.status_code == 422
        invalid_session.commit.assert_not_awaited()


def test_aq22_publish_only_complete_valid_quiz(monkeypatch):
    teacher = {"user_id": 7, "role": "teacher"}
    quiz = {
        "quiz_id": 41,
        "course_id": 3,
        "status": "DRAFT",
        "question_count": 2,
        "total_marks": Decimal("5.00"),
        "duration_minutes": 30,
        "start_time": None,
        "end_time": None,
    }
    monkeypatch.setattr(QuizService, "_require_quiz_teacher", AsyncMock(return_value=quiz))
    def consume_background(coroutine):
        coroutine.close()

    stream = Mock(side_effect=consume_background)
    monkeypatch.setattr(quiz_service_module, "spawn_background", stream)
    student_safe_questions = [
        {"question_id": 1, "question_text": "Q1", "option_a": "A"},
        {"question_id": 2, "question_text": "Q2", "option_a": "A"},
    ]
    session = fake_session(
        FakeResult(),
        FakeResult(False),
        FakeResult(
            {
                "question_count": 2,
                "total_marks": Decimal("5.00"),
                "has_explanations": True,
            }
        ),
        FakeResult({"quiz_id": 41, "status": "PUBLISHED"}),
        FakeResult(rows=student_safe_questions),
    )

    result = asyncio.run(QuizService.publish_quiz(41, teacher, session))

    assert result == {"quiz_id": 41, "status": "PUBLISHED"}
    assert "correct_option" not in str(session.execute.await_args_list[4].args[0])
    assert "explanation" not in str(session.execute.await_args_list[4].args[0])
    session.commit.assert_awaited_once()
    stream.assert_called_once()

    incomplete_session = fake_session(
        FakeResult(),
        FakeResult(False),
        FakeResult(
            {
                "question_count": 1,
                "total_marks": Decimal("5.00"),
                "has_explanations": True,
            }
        ),
    )
    with pytest.raises(HTTPException) as incomplete:
        asyncio.run(QuizService.publish_quiz(41, teacher, incomplete_session))
    assert incomplete.value.status_code == 409
    incomplete_session.commit.assert_not_awaited()
    stream.assert_called_once()


def test_aq23_close_published_quiz_and_reject_invalid_transitions(monkeypatch):
    teacher = {"user_id": 7, "role": "teacher"}
    monkeypatch.setattr(
        QuizService,
        "_require_quiz_teacher",
        AsyncMock(return_value={"status": "PUBLISHED"}),
    )
    session = fake_session(
        FakeResult(False),
        FakeResult({"quiz_id": 41, "status": "CLOSED"}),
    )

    result = asyncio.run(QuizService.close_quiz(41, teacher, session))

    assert result == {"quiz_id": 41, "status": "CLOSED"}
    session.commit.assert_awaited_once()

    monkeypatch.setattr(
        QuizService,
        "_require_quiz_teacher",
        AsyncMock(return_value={"status": "CLOSED"}),
    )
    already_closed_session = fake_session()
    assert asyncio.run(
        QuizService.close_quiz(41, teacher, already_closed_session)
    ) == {"quiz_id": 41, "status": "CLOSED"}
    already_closed_session.execute.assert_not_awaited()
    already_closed_session.commit.assert_not_awaited()

    for quiz_status, active_attempt in (("DRAFT", False), ("PUBLISHED", True)):
        monkeypatch.setattr(
            QuizService,
            "_require_quiz_teacher",
            AsyncMock(return_value={"status": quiz_status}),
        )
        invalid_session = fake_session(FakeResult(active_attempt))
        with pytest.raises(HTTPException) as error:
            asyncio.run(QuizService.close_quiz(41, teacher, invalid_session))
        assert error.value.status_code == 409
        invalid_session.commit.assert_not_awaited()


def _published_quiz(**changes):
    return {
        "quiz_id": 41,
        "course_id": 3,
        "status": "PUBLISHED",
        "is_active": True,
        "duration_minutes": 30,
        "start_time": None,
        "end_time": None,
    } | changes


def test_aq24_enrolled_student_can_start_available_quiz(monkeypatch):
    student = {"user_id": 13, "role": "student"}
    quiz = _published_quiz()
    started_at = datetime.now(timezone.utc)
    expires_at = started_at + timedelta(minutes=30)
    created_attempt = {
        "attempt_id": 51,
        "quiz_id": 41,
        "attempt_status": "IN_PROGRESS",
    }
    session = fake_session(FakeResult(None), FakeResult(created_attempt))
    response = {
        "attempt_id": 51,
        "status": "IN_PROGRESS",
        "started_at": started_at,
        "expires_at": expires_at,
        "questions": [{"question_id": 301}],
    }
    service = QuizService()
    monkeypatch.setattr(QuizService, "_fetch_quiz", AsyncMock(return_value=quiz))
    monkeypatch.setattr(QuizService, "_require_enrollment", AsyncMock())
    monkeypatch.setattr(QuizService, "_restore_user_context", AsyncMock())
    monkeypatch.setattr(service, "_attempt_response", AsyncMock(return_value=response))

    result = asyncio.run(service.start_attempt(41, student, session))

    assert result == response
    assert result["started_at"] == started_at
    assert result["expires_at"] == expires_at
    assert result["questions"] == [{"question_id": 301}]
    assert session.execute.await_args_list[1].args[1] == {
        "quiz_id": 41,
        "student_id": 13,
        "start_time": None,
        "end_time": None,
    }
    assert "clock_timestamp()" in str(session.execute.await_args_list[1].args[0])
    session.commit.assert_awaited_once()


def test_aq25_reject_invalid_attempt_start_roles_enrollment_and_quiz_state(monkeypatch):
    student = {"user_id": 13, "role": "student"}
    service = QuizService()
    for denied_user in (
        {"user_id": 7, "role": "teacher"},
        {"user_id": 1, "role": "admin"},
    ):
        with pytest.raises(HTTPException) as role_error:
            asyncio.run(
                service.start_attempt(41, denied_user, fake_session())
            )
        assert role_error.value.status_code == 403

    scenarios = [
        (_published_quiz(is_active=False), None, [FakeResult(None)], 409),
        (_published_quiz(status="DRAFT"), None, [FakeResult(None)], 409),
        (_published_quiz(duration_minutes=0), None, [FakeResult(None)], 409),
        (_published_quiz(), HTTPException(403, "Course enrollment required"), [], 403),
        (_published_quiz(), None, [FakeResult(None), FakeResult(None)], 403),
    ]
    for quiz, enrollment_error, results, expected_status in scenarios:
        monkeypatch.setattr(QuizService, "_fetch_quiz", AsyncMock(return_value=quiz))
        enrollment = AsyncMock()
        if enrollment_error is not None:
            enrollment.side_effect = enrollment_error
        monkeypatch.setattr(QuizService, "_require_enrollment", enrollment)
        session = fake_session(*results)
        with pytest.raises(HTTPException) as error:
            asyncio.run(service.start_attempt(41, student, session))
        assert error.value.status_code == expected_status


def test_aq26_existing_attempt_is_returned_without_creating_another(monkeypatch):
    student = {"user_id": 13, "role": "student"}
    existing = {"attempt_id": 51, "quiz_id": 41, "status": "IN_PROGRESS"}
    session = fake_session(FakeResult(51))
    service = QuizService()
    monkeypatch.setattr(QuizService, "_fetch_quiz", AsyncMock(return_value=_published_quiz()))
    monkeypatch.setattr(QuizService, "_require_enrollment", AsyncMock())
    monkeypatch.setattr(service, "get_attempt", AsyncMock(return_value=existing))

    result = asyncio.run(service.start_attempt(41, student, session))

    assert result == {**existing, "existing_attempt": True}
    service.get_attempt.assert_awaited_once_with(51, student, session)
    assert session.execute.await_count == 1
    session.commit.assert_not_awaited()


def test_aq27_save_valid_answers_and_reject_foreign_or_expired_answers(monkeypatch):
    student = {"user_id": 13, "role": "student"}
    attempt = {"attempt_id": 51, "submitted_at": None, "expires_at": datetime.now(timezone.utc) + timedelta(minutes=5)}
    quiz = {"quiz_id": 41}
    payload = QuizSubmit(answers=[{"question_id": 301, "selected_option": "C"}])
    monkeypatch.setattr(
        QuizService, "_get_attempt_for_user", AsyncMock(return_value=(attempt, quiz))
    )
    monkeypatch.setattr(
        QuizService,
        "_questions_for_grading",
        AsyncMock(return_value=[{"question_id": 301}]),
    )
    session = fake_session(
        FakeResult(datetime.now(timezone.utc)),
        FakeResult(51),
    )

    service = QuizService()
    result = asyncio.run(service.save_attempt_answers(51, payload, student, session))

    assert result == {"saved": True}
    save_call = session.execute.await_args_list[1]
    assert json.loads(save_call.args[1]["answers"]) == {"301": "C"}
    assert save_call.args[1]["student_id"] == 13
    assert "submitted_at IS NULL" in str(save_call.args[0])
    assert session.commit.await_count == 1

    foreign_session = fake_session(FakeResult(datetime.now(timezone.utc)))
    with pytest.raises(HTTPException) as foreign:
        asyncio.run(
            service.save_attempt_answers(
                51,
                QuizSubmit(answers=[{"question_id": 999, "selected_option": "A"}]),
                student,
                foreign_session,
            )
        )
    assert foreign.value.status_code == 422
    assert foreign_session.execute.await_count == 1
    foreign_session.commit.assert_not_awaited()

    expired_session = fake_session(
        FakeResult(datetime.now(timezone.utc)),
        FakeResult(),
    )
    expired_attempt = {
        **attempt,
        "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1),
    }
    monkeypatch.setattr(
        QuizService,
        "_get_attempt_for_user",
        AsyncMock(return_value=(expired_attempt, quiz)),
    )
    with pytest.raises(HTTPException) as expired:
        asyncio.run(
            service.save_attempt_answers(51, payload, student, expired_session)
        )
    assert expired.value.status_code == 409
    assert "finalize_expired_quiz_attempts" in str(
        expired_session.execute.await_args_list[1].args[0]
    )
    expired_session.commit.assert_awaited_once()


def test_aq28_submit_grades_answers_and_rejects_resubmission(monkeypatch):
    student = {"user_id": 13, "role": "student"}
    now = datetime.now(timezone.utc)
    attempt = {
        "attempt_id": 51,
        "quiz_id": 41,
        "student_id": 13,
        "submitted_at": None,
        "expires_at": now + timedelta(minutes=5),
        "attempt_status": "IN_PROGRESS",
        "answers": {},
    }
    quiz = {"quiz_id": 41}
    completed = {**attempt, "submitted_at": now, "attempt_status": "SUBMITTED", "score": Decimal("2")}
    session = fake_session(FakeResult(now), FakeResult(), FakeResult(51), FakeResult())
    service = QuizService()
    monkeypatch.setattr(
        QuizService, "_get_attempt_for_user", AsyncMock(side_effect=[(attempt, quiz), (completed, quiz)])
    )
    monkeypatch.setattr(
        QuizService,
        "_questions_for_grading",
        AsyncMock(
            return_value=[
                {"question_id": 301, "correct_option": "B", "marks": Decimal("2")},
                {"question_id": 302, "correct_option": "A", "marks": Decimal("3")},
            ]
        ),
    )
    monkeypatch.setattr(QuizService, "_restore_user_context", AsyncMock())
    monkeypatch.setattr(
        service,
        "_attempt_response",
        AsyncMock(return_value={"status": "SUBMITTED", "score": Decimal("2")}),
    )
    payload = QuizSubmit(
        answers=[
            {"question_id": 301, "selected_option": "B"},
            {"question_id": 302, "selected_option": "C"},
        ]
    )

    result = asyncio.run(service.submit_attempt(51, payload, student, session))

    assert result == {"status": "SUBMITTED", "score": Decimal("2")}
    grade_update = session.execute.await_args_list[2].args[1]
    assert grade_update["score"] == Decimal("2")
    assert grade_update["attempt_status"] == "SUBMITTED"
    assert json.loads(grade_update["answers"]) == {"301": "B", "302": "C"}
    session.commit.assert_awaited_once()

    already_submitted = {**completed, "submitted_at": now}
    monkeypatch.setattr(
        QuizService, "_get_attempt_for_user", AsyncMock(return_value=(already_submitted, quiz))
    )
    repeat_session = fake_session()
    with pytest.raises(HTTPException) as repeat:
        asyncio.run(service.submit_attempt(51, payload, student, repeat_session))
    assert repeat.value.status_code == 409
    repeat_session.execute.assert_not_awaited()
    repeat_session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    ("use_payload", "timed_out"),
    [(False, False), (True, False), (True, True)],
)
def test_aq29_exit_finalization_uses_submitted_or_saved_answers(
    monkeypatch, use_payload, timed_out
):
    student = {"user_id": 13, "role": "student"}
    now = datetime.now(timezone.utc)
    attempt = {
        "attempt_id": 51,
        "quiz_id": 41,
        "student_id": 13,
        "answers": {"301": "B"},
        "score": None,
        "started_at": now - timedelta(minutes=5),
        "submitted_at": None,
        "expires_at": (
            now - timedelta(seconds=1)
            if timed_out
            else now + timedelta(minutes=5)
        ),
        "attempt_status": "IN_PROGRESS",
    }
    quiz = {"quiz_id": 41, "is_active": True, "total_marks": 1}
    completed = {**attempt, "submitted_at": now, "attempt_status": "SUBMITTED"}
    service = QuizService()
    session = fake_session(FakeResult(now))
    monkeypatch.setattr(
        QuizService, "_get_attempt_for_user", AsyncMock(side_effect=[(attempt, quiz), (completed, quiz)])
    )
    monkeypatch.setattr(
        QuizService,
        "_questions_for_grading",
        AsyncMock(return_value=[{"question_id": 301}]),
    )
    service._grade_attempt = AsyncMock(return_value=True)
    monkeypatch.setattr(QuizService, "_restore_user_context", AsyncMock())
    payload = (
        QuizSubmit(answers=[{"question_id": 301, "selected_option": "C"}])
        if use_payload
        else None
    )

    result = asyncio.run(service.finalize_saved_attempt(51, student, session, payload))
    assert result["submitted_at"] == now
    expected_answers = {301: "C"} if use_payload and not timed_out else {301: "B"}
    assert service._grade_attempt.await_args.args[3] == expected_answers
    assert service._grade_attempt.await_args.kwargs["timed_out"] is timed_out
    session.commit.assert_awaited_once()


def test_aq29_unresolved_finalization_race_returns_conflict(monkeypatch):
    student = {"user_id": 13, "role": "student"}
    now = datetime.now(timezone.utc)
    attempt = {
        "attempt_id": 51,
        "quiz_id": 41,
        "student_id": 13,
        "answers": {"301": "B"},
        "submitted_at": None,
        "expires_at": now + timedelta(minutes=5),
        "attempt_status": "IN_PROGRESS",
    }
    quiz = {"quiz_id": 41, "is_active": True}
    service = QuizService()
    session = fake_session(FakeResult(now))
    monkeypatch.setattr(
        QuizService,
        "_get_attempt_for_user",
        AsyncMock(side_effect=[(attempt, quiz), (attempt, quiz)]),
    )
    monkeypatch.setattr(
        QuizService,
        "_questions_for_grading",
        AsyncMock(return_value=[{"question_id": 301}]),
    )
    service._grade_attempt = AsyncMock(return_value=False)
    monkeypatch.setattr(QuizService, "_restore_user_context", AsyncMock())

    with pytest.raises(HTTPException) as race:
        asyncio.run(service.finalize_saved_attempt(51, student, session))

    assert race.value.status_code == 409
    assert race.value.detail == "Attempt could not be finalized"
    session.rollback.assert_awaited_once()
    session.commit.assert_not_awaited()


def test_aq30_expired_and_completed_attempts_cannot_be_submitted_again(monkeypatch):
    student = {"user_id": 13, "role": "student"}
    payload = QuizSubmit(answers=[])
    quiz = {"quiz_id": 41, "total_marks": Decimal("5")}
    expired_attempt = {
        "attempt_id": 51,
        "quiz_id": 41,
        "started_at": datetime.now(timezone.utc) - timedelta(minutes=5),
        "submitted_at": None,
        "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1),
    }
    monkeypatch.setattr(
        QuizService,
        "_get_attempt_for_user",
        AsyncMock(return_value=(expired_attempt, quiz)),
    )
    expired_session = fake_session(
        FakeResult(datetime.now(timezone.utc)),
        FakeResult(),
    )
    with pytest.raises(HTTPException) as expired:
        asyncio.run(
            QuizService().submit_attempt(51, payload, student, expired_session)
        )
    assert expired.value.status_code == 409
    assert "automatically" in expired.value.detail
    expired_session.commit.assert_awaited_once()

    completed_attempt = {
        **expired_attempt,
        "submitted_at": datetime.now(timezone.utc),
        "attempt_status": "SUBMITTED",
    }
    monkeypatch.setattr(
        QuizService,
        "_get_attempt_for_user",
        AsyncMock(return_value=(completed_attempt, quiz)),
    )
    completed_session = fake_session()
    with pytest.raises(HTTPException) as completed:
        asyncio.run(
            QuizService().submit_attempt(51, payload, student, completed_session)
        )
    assert completed.value.status_code == 409
    completed_session.execute.assert_not_awaited()
    completed_session.commit.assert_not_awaited()

    completed_attempt = {
        **completed_attempt,
        "score": Decimal("4"),
    }
    monkeypatch.setattr(
        QuizService,
        "_get_attempt_for_user",
        AsyncMock(return_value=(completed_attempt, quiz)),
    )
    asyncio.run(
        QuizService().finalize_saved_attempt(
            51, student, fake_session()
        )
    )


def test_aq31_attempt_access_is_owner_scoped_and_in_progress_result_is_not_complete(
    monkeypatch,
):
    student = {"user_id": 13, "role": "student"}
    row = {
        "attempt_id": 51,
        "quiz_id": 41,
        "student_id": 13,
        "score": None,
        "answers": {"301": "B"},
        "started_at": datetime.now(timezone.utc),
        "submitted_at": None,
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=5),
        "attempt_status": "IN_PROGRESS",
        "course_id": 3,
        "title": "Quiz",
        "question_count": 1,
        "total_marks": Decimal("5"),
        "duration_minutes": 30,
        "start_time": None,
        "end_time": None,
        "quiz_status": "PUBLISHED",
        "is_active": True,
    }
    monkeypatch.setattr(QuizService, "_require_enrollment", AsyncMock())
    owner_session = fake_session(FakeResult(row))
    own_attempt, _ = asyncio.run(
        QuizService._get_attempt_for_user(owner_session, 51, student)
    )
    assert own_attempt["attempt_id"] == 51
    assert "a.student_id = :user_id" in str(owner_session.execute.await_args.args[0])

    outsider_session = fake_session(FakeResult(None))
    with pytest.raises(HTTPException) as outsider:
        asyncio.run(
            QuizService._get_attempt_for_user(
                outsider_session, 51, {"user_id": 99, "role": "student"}
            )
        )
    assert outsider.value.status_code == 404

    with pytest.raises(HTTPException) as forbidden:
        asyncio.run(
            QuizService._get_attempt_for_user(
                fake_session(), 51, {"user_id": 1, "role": "admin"}
            )
        )
    assert forbidden.value.status_code == 403

    quiz = {
        "quiz_id": 41,
        "total_marks": Decimal("5"),
    }
    question = {
        "question_id": 301,
        "question_text": "Question",
        "option_a": "One",
        "option_b": "Two",
        "option_c": "Three",
        "option_d": "Four",
        "marks": Decimal("5"),
    }
    response = asyncio.run(
        QuizService()._attempt_response(
            fake_session(FakeResult(rows=[question])), own_attempt, quiz, student
        )
    )
    assert response["status"] == "IN_PROGRESS"
    assert response["submitted_at"] is None
    assert response["selected_answers"] == {301: "B"}
    assert "answers" not in response
    assert "review_available" not in response


def test_aq32_release_results_for_students_and_list_teacher_results(monkeypatch):
    student = {"user_id": 13, "role": "student"}
    unreleased_quiz = {
        "quiz_id": 41,
        "results_released": False,
        "student_attempt_status": None,
        "student_score": None,
    }
    unreleased_session = fake_session(
        FakeResult(1),
        FakeResult(False),
        FakeResult(rows=[unreleased_quiz]),
    )
    monkeypatch.setattr(QuizService, "_restore_user_context", AsyncMock())
    unreleased = asyncio.run(
        QuizService.list_course_quizzes(3, student, unreleased_session)
    )
    assert unreleased == [unreleased_quiz]
    assert unreleased_session.execute.await_count == 3
    unreleased_session.commit.assert_not_awaited()

    released_quiz = {
        "quiz_id": 41,
        "results_released": True,
        "student_attempt_status": "ABSENT",
        "student_score": 0,
    }
    student_session = fake_session(
        FakeResult(1),
        FakeResult(True),
        FakeResult(),
        FakeResult(rows=[released_quiz]),
    )

    listed = asyncio.run(QuizService.list_course_quizzes(3, student, student_session))

    assert listed == [released_quiz]
    assert "finalize_expired_quiz_attempts" in str(
        student_session.execute.await_args_list[2].args[0]
    )
    result_query = str(student_session.execute.await_args_list[3].args[0])
    assert "quiz_answer_review_released(q.quiz_id)" in result_query
    assert "COALESCE(attempt.score, 0)" in result_query
    student_session.commit.assert_awaited_once()

    teacher = {"user_id": 7, "role": "teacher"}
    teacher_results = [
        {
            "attempt_id": 51,
            "student_id": 13,
            "score": Decimal("4"),
            "attempt_status": "SUBMITTED",
        },
        {
            "attempt_id": None,
            "student_id": 14,
            "score": None,
            "attempt_status": "ABSENT",
        },
    ]
    teacher_session = fake_session(FakeResult(rows=teacher_results))
    monkeypatch.setattr(
        QuizService,
        "_require_quiz_teacher",
        AsyncMock(return_value={"course_id": 3}),
    )

    results = asyncio.run(QuizService.list_results(41, teacher, teacher_session))

    assert results == teacher_results
    assert teacher_session.execute.await_args.args[1] == {
        "quiz_id": 41,
        "course_id": 3,
        "teacher_id": 7,
    }
