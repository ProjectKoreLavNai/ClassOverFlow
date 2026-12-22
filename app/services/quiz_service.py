from __future__ import annotations

import asyncio
import json
import logging
from abc import ABC, abstractmethod
from decimal import Decimal

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_background
from app.db.connection import AsyncSessionLocal
from app.schemas.quiz import (
    AIQuestion,
    QuizCreate,
    QuizFinalize,
    QuizGenerationRequest,
    QuizQuestionSelection,
    QuizSubmit,
    QuizTimingUpdate,
    validate_quiz_prompt_text,
)
from app.services.course_service import CourseService
from app.services.quiz_ai import (
    MCQGenerationProxy,
    QUIZ_PROMPT_SCHEMA_VERSION,
    generation_cache_key,
    question_fingerprint,
)

logger = logging.getLogger(__name__)


class McqGradingStrategy(ABC):
    @abstractmethod
    def grade(self, questions: list[dict], selected_answers: dict[int, str | None]) -> list[dict]:
        raise NotImplementedError


class StandardMcqGradingStrategy(McqGradingStrategy):
    """Deterministic MCQ grading strategy; alternative graders can implement the same contract."""

    def grade(self, questions: list[dict], selected_answers: dict[int, str | None]) -> list[dict]:
        graded = []
        for question in questions:
            selected = selected_answers.get(int(question["question_id"]))
            correct = selected is not None and selected == question["correct_option"]
            marks = Decimal(str(question["marks"]))
            graded.append(
                {
                    "question_id": int(question["question_id"]),
                    "selected_option": selected,
                    "is_correct": correct,
                    "earned_marks": marks if correct else Decimal("0"),
                }
            )
        return graded


class QuizService:
    def __init__(
        self,
        ai_proxy: MCQGenerationProxy | None = None,
        grading_strategy: McqGradingStrategy | None = None,
    ):
        self.ai_proxy = ai_proxy or MCQGenerationProxy()
        self.grading_strategy = grading_strategy or StandardMcqGradingStrategy()

    @staticmethod
    def _require_database(session: AsyncSession | None) -> AsyncSession:
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Persistent quiz storage is unavailable",
            )
        return session

    @staticmethod
    async def create_quiz(
        course_id: int,
        payload: QuizCreate,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = QuizService._require_database(session)
        await QuizService._require_course_teacher(session, course_id, user)
        if payload.total_marks * 100 < payload.question_count:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="total_marks must provide at least 0.01 marks per question",
            )
        if payload.topic_id is not None:
            topic = await session.execute(
                text("SELECT 1 FROM public.topics WHERE topic_id = :topic_id AND course_id = :course_id"),
                {"topic_id": payload.topic_id, "course_id": course_id},
            )
            if topic.scalar_one_or_none() is None:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Topic is not in this course")

        result = await session.execute(
            text(
                "INSERT INTO public.quizzes "
                "(course_id, created_by, title, topic_id, question_count, total_marks, "
                "duration_minutes, start_time, end_time, status) "
                "VALUES (:course_id, :created_by, :title, :topic_id, :question_count, :total_marks, "
                ":duration_minutes, :start_time, :end_time, 'DRAFT') "
                "RETURNING quiz_id, course_id, title, topic_id, question_count, total_marks, "
                "duration_minutes, start_time, end_time, status, created_at"
            ),
            {
                "course_id": course_id,
                "created_by": user["user_id"],
                "title": payload.title,
                "topic_id": payload.topic_id,
                "question_count": payload.question_count,
                "total_marks": payload.total_marks,
                "duration_minutes": payload.duration_minutes,
                "start_time": payload.start_time,
                "end_time": payload.end_time,
            },
        )
        quiz = dict(result.mappings().one())
        await session.commit()
        return quiz

    @staticmethod
    async def list_course_quizzes(
        course_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        session = QuizService._require_database(session)
        if user.get("role") == "teacher":
            await QuizService._require_course_teacher(
                session, course_id, user, require_active=False
            )
            visibility = "TRUE"
        elif user.get("role") == "student":
            enrolled = await session.execute(
                text(
                    "SELECT 1 FROM public.enrollments "
                    "WHERE course_id = :course_id AND student_id = :student_id"
                ),
                {"course_id": course_id, "student_id": user["user_id"]},
            )
            if enrolled.scalar_one_or_none() is None:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course enrollment required")
            visibility = "q.status IN ('PUBLISHED', 'CLOSED')"
            ended_quizzes = await session.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM public.quizzes "
                    "WHERE course_id = :course_id AND status IN ('PUBLISHED', 'CLOSED') "
                    "AND (status = 'CLOSED' OR end_time <= clock_timestamp()))"
                ),
                {"course_id": course_id},
            )
            if ended_quizzes.scalar_one():
                await session.execute(
                    text("SELECT public.finalize_expired_quiz_attempts()")
                )
                await session.commit()
                await QuizService._restore_user_context(session, user)
        else:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Quiz access required")

        if user.get("role") == "student":
            result_fields = (
                "quiz_release.results_released, "
                "CASE WHEN quiz_release.results_released "
                "THEN COALESCE(attempt.attempt_status, 'ABSENT') END "
                "AS student_attempt_status, "
                "CASE WHEN quiz_release.results_released "
                "THEN COALESCE(attempt.score, 0) END AS student_score "
            )
            result_joins = (
                "LEFT JOIN public.quiz_attempts attempt "
                "ON attempt.quiz_id = q.quiz_id AND attempt.student_id = :student_id "
                "CROSS JOIN LATERAL (SELECT "
                "public.quiz_answer_review_released(q.quiz_id) AS results_released) quiz_release "
            )
            params = {"course_id": course_id, "student_id": user["user_id"]}
        else:
            result_fields = (
                "FALSE AS results_released, "
                "NULL::TEXT AS student_attempt_status, "
                "NULL::NUMERIC AS student_score "
            )
            result_joins = ""
            params = {"course_id": course_id}

        result = await session.execute(
            text(
                "SELECT q.quiz_id, q.course_id, q.title, q.topic_id, q.question_count, q.total_marks, "
                "q.duration_minutes, q.start_time, q.end_time, q.status, q.created_at, "
                "clock_timestamp() AS server_now, "
                f"{result_fields}"
                "FROM public.quizzes q "
                f"{result_joins}"
                "WHERE q.course_id = :course_id AND "
                f"{visibility} ORDER BY q.created_at DESC, q.quiz_id DESC"
            ),
            params,
        )
        return [dict(row) for row in result.mappings().all()]

    @staticmethod
    async def delete_draft_quiz(
        quiz_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = QuizService._require_database(session)
        quiz = await QuizService._require_quiz_teacher(session, quiz_id, user, lock=True)
        QuizService._require_draft(quiz)

        attempts = await session.execute(
            text("SELECT EXISTS (SELECT 1 FROM public.quiz_attempts WHERE quiz_id = :quiz_id)"),
            {"quiz_id": quiz_id},
        )
        if attempts.scalar_one():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A quiz with attempts cannot be deleted",
            )

        deleted = await session.execute(
            text(
                "DELETE FROM public.quizzes WHERE quiz_id = :quiz_id AND status = 'DRAFT' "
                "RETURNING quiz_id"
            ),
            {"quiz_id": quiz_id},
        )
        if deleted.scalar_one_or_none() is None:
            await session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Quiz is no longer a draft",
            )
        await session.commit()
        return {"quiz_id": quiz_id, "deleted": True}

    @staticmethod
    async def update_quiz_timing(
        quiz_id: int,
        payload: QuizTimingUpdate,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = QuizService._require_database(session)
        await QuizService._require_quiz_teacher(session, quiz_id, user, lock=True)
        result = await session.execute(
            text(
                "UPDATE public.quizzes SET duration_minutes = :duration_minutes, "
                "start_time = :start_time, end_time = :end_time "
                "WHERE quiz_id = :quiz_id "
                "RETURNING quiz_id, duration_minutes, start_time, end_time"
            ),
            {
                "quiz_id": quiz_id,
                "duration_minutes": payload.duration_minutes,
                "start_time": payload.start_time,
                "end_time": payload.end_time,
            },
        )
        updated = result.mappings().one()
        await session.commit()
        return dict(updated)

    @staticmethod
    async def get_quiz(
        quiz_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = QuizService._require_database(session)
        quiz = await QuizService._fetch_quiz(session, quiz_id)
        if user.get("role") == "teacher":
            await QuizService._require_course_teacher(
                session, quiz["course_id"], user, require_active=False
            )
            return await QuizService._quiz_with_questions(session, quiz, teacher=True)
        await QuizService._require_enrollment(session, quiz["course_id"], user)
        if quiz["status"] != "PUBLISHED":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quiz not found")
        window = await session.execute(
            text(
                "SELECT clock_timestamp() >= COALESCE(:start_time, '-infinity'::timestamptz) "
                "AND clock_timestamp() < COALESCE(:end_time, 'infinity'::timestamptz)"
            ),
            {"start_time": quiz["start_time"], "end_time": quiz["end_time"]},
        )
        if not window.scalar_one():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Quiz is outside its available time window")
        return await QuizService._quiz_with_questions(session, quiz, teacher=False)

    async def generate_questions(
        self,
        quiz_id: int,
        payload: QuizGenerationRequest,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = self._require_database(session)
        quiz = await self._require_quiz_teacher(session, quiz_id, user, lock=True)
        self._require_draft(quiz)
        topic_result = await session.execute(
            text(
                "SELECT topic_name FROM public.topics "
                "WHERE topic_id = :topic_id AND course_id = :course_id"
            ),
            {"topic_id": payload.topic_id, "course_id": quiz["course_id"]},
        )
        topic_row = topic_result.mappings().one_or_none()
        if topic_row is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Select a syllabus topic from this course",
            )
        try:
            generation_topic = validate_quiz_prompt_text(
                str(topic_row["topic_name"]).strip()
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc
        if not generation_topic or len(generation_topic) > 300:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The selected syllabus topic cannot be used for generation",
            )
        await session.execute(
            text(
                "UPDATE public.questions SET generation_data = generation_data || "
                "jsonb_build_object('status', 'FAILED', 'failure_reason', "
                "'Generation request timed out', 'completed_at', clock_timestamp()) "
                "WHERE quiz_id = :quiz_id AND question_kind = 'GENERATION' "
                "AND generation_data->>'status' = 'PENDING' "
                "AND (generation_data->>'created_at')::timestamptz "
                "< clock_timestamp() - INTERVAL '5 minutes'"
            ),
            {"quiz_id": quiz_id},
        )
        pending = await session.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM public.questions "
                "WHERE quiz_id = :quiz_id AND question_kind = 'GENERATION' "
                "AND generation_data->>'status' = 'PENDING')"
            ),
            {"quiz_id": quiz_id},
        )
        if pending.scalar_one():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A question generation is already running for this quiz",
            )
        previous = await session.execute(
            text(
                "SELECT question_fingerprint, question_text FROM public.questions "
                "WHERE quiz_id = :quiz_id AND question_kind IN ('CANDIDATE', 'FINALIZED') "
                "AND question_text IS NOT NULL "
                "ORDER BY question_id"
            ),
            {"quiz_id": quiz_id},
        )
        prior_rows = [dict(row) for row in previous.mappings().all()]
        excluded_fingerprints = {
            str(row["question_fingerprint"]).strip()
            if row["question_fingerprint"] is not None
            else question_fingerprint({"question_text": row["question_text"]})
            for row in prior_rows
        }
        excluded_texts = [row["question_text"] for row in prior_rows]
        cache_key = generation_cache_key(
            topic=generation_topic,
            topic_id=payload.topic_id,
            question_count=payload.question_count,
            difficulty=payload.difficulty,
            instructions=payload.instructions,
            excluded_fingerprints=list(excluded_fingerprints),
            cache_scope=int(user["user_id"]),
        )
        generation_result = await session.execute(
            text(
                "INSERT INTO public.questions (quiz_id, question_kind, marks, explanation, generation_data) "
                "VALUES (:quiz_id, 'GENERATION', NULL, NULL, jsonb_build_object("
                "'requested_by', CAST(:requested_by AS INTEGER), "
                "'topic', CAST(:topic AS TEXT), "
                "'topic_id', CAST(:topic_id AS INTEGER), "
                "'question_count', CAST(:question_count AS INTEGER), "
                "'difficulty', CAST(:difficulty AS TEXT), "
                "'instructions', CAST(:instructions AS TEXT), "
                "'schema_version', CAST(:schema_version AS TEXT), "
                "'cache_key', CAST(:cache_key AS TEXT), "
                "'status', 'PENDING', 'created_at', clock_timestamp())) "
                "RETURNING question_id"
            ),
            {
                "quiz_id": quiz_id,
                "requested_by": user["user_id"],
                "topic": generation_topic,
                "topic_id": payload.topic_id,
                "question_count": payload.question_count,
                "difficulty": payload.difficulty,
                "instructions": payload.instructions,
                "schema_version": QUIZ_PROMPT_SCHEMA_VERSION,
                "cache_key": cache_key,
            },
        )
        generation_id = int(generation_result.scalar_one())
        await session.commit()
        await QuizService._restore_user_context(session, user)

        try:
            cached = await session.execute(
                text(
                    "SELECT candidate.question_text, candidate.option_a, candidate.option_b, "
                    "candidate.option_c, candidate.option_d, candidate.correct_option, candidate.explanation "
                    "FROM public.questions generation "
                    "JOIN public.questions candidate "
                    "ON candidate.quiz_id = generation.quiz_id "
                    "AND candidate.generation_id = generation.question_id "
                    "AND candidate.question_kind IN ('CANDIDATE', 'FINALIZED') "
                    "WHERE generation.question_id = ("
                    "SELECT MAX(source.question_id) FROM public.questions source "
                    "WHERE source.question_kind = 'GENERATION' "
                    "AND source.generation_data->>'status' = 'COMPLETED' "
                    "AND source.generation_data->>'cache_key' = :cache_key "
                    "AND source.generation_data->>'requested_by' = :requested_by"
                    ") ORDER BY candidate.question_id"
                ),
                {
                    "cache_key": cache_key,
                    "requested_by": str(user["user_id"]),
                },
            )
            cached_rows = [dict(row) for row in cached.mappings().all()]
            cached_questions = (
                [
                    AIQuestion(
                        question_text=row["question_text"],
                        options={
                            "A": row["option_a"],
                            "B": row["option_b"],
                            "C": row["option_c"],
                            "D": row["option_d"],
                        },
                        correct_option=row["correct_option"],
                        explanation=row["explanation"],
                    )
                    for row in cached_rows
                ]
                if len(cached_rows) == payload.question_count
                else None
            )
            if cached_questions is None:
                # The AI call can take up to AI_TIMEOUT_SECONDS (120 s). End the read-only
                # transaction first so this request does not hold a pooled database connection
                # "idle in transaction" the whole time, starving every other user's request.
                await session.commit()
            questions = await self.ai_proxy.generate(
                cached_questions=cached_questions,
                topic=generation_topic,
                question_count=payload.question_count,
                difficulty=payload.difficulty,
                instructions=payload.instructions,
                excluded_questions=excluded_texts,
                excluded_fingerprints=excluded_fingerprints,
            )
            if cached_questions is None:
                # New transaction after the AI wait: re-apply the row-level-security context.
                await QuizService._restore_user_context(session, user)
            total_cents = int(Decimal(str(quiz["total_marks"])) * 100)
            base_marks = Decimal(total_cents // int(quiz["question_count"])) / 100
            candidate_rows = [
                {
                    "generation_id": generation_id,
                    "quiz_id": quiz_id,
                    "question_text": question.question_text,
                    "option_a": question.options["A"],
                    "option_b": question.options["B"],
                    "option_c": question.options["C"],
                    "option_d": question.options["D"],
                    "correct_option": question.correct_option,
                    "marks": base_marks,
                    "explanation": question.explanation,
                    "question_fingerprint": question_fingerprint(question),
                }
                for question in questions
            ]
            if candidate_rows:
                # One batched executemany instead of one INSERT round trip per question.
                await session.execute(
                    text(
                        "INSERT INTO public.questions "
                        "(quiz_id, question_kind, generation_id, question_text, option_a, option_b, "
                        "option_c, option_d, correct_option, marks, explanation, question_fingerprint) "
                        "VALUES (:quiz_id, 'CANDIDATE', :generation_id, :question_text, :option_a, "
                        ":option_b, :option_c, :option_d, :correct_option, :marks, :explanation, "
                        ":question_fingerprint)"
                    ),
                    candidate_rows,
                )
            await session.execute(
                text(
                    "UPDATE public.questions SET generation_data = generation_data || "
                    "jsonb_build_object('status', 'COMPLETED', 'completed_at', clock_timestamp()) "
                    "WHERE question_id = :generation_id AND question_kind = 'GENERATION'"
                ),
                {"generation_id": generation_id},
            )
            await session.commit()
            await QuizService._restore_user_context(session, user)
        except (RuntimeError, ValueError, ValidationError, IntegrityError) as exc:
            await session.rollback()
            await QuizService._restore_user_context(session, user)
            if str(exc).startswith("AI question generation is not configured"):
                message = "AI question generation is not configured on the server"
            elif isinstance(exc, IntegrityError):
                message = "The database rejected the generated questions; check the quiz question constraints"
            elif isinstance(exc, ValidationError):
                message = "AI returned malformed MCQ output"
            else:
                message = str(exc) or "AI question generation failed"
            await session.execute(
                text(
                    "UPDATE public.questions SET generation_data = generation_data || "
                    "jsonb_build_object('status', 'FAILED', 'failure_reason', CAST(:failure_reason AS TEXT), "
                    "'completed_at', clock_timestamp()) "
                    "WHERE question_id = :generation_id AND question_kind = 'GENERATION'"
                ),
                {"generation_id": generation_id, "failure_reason": message},
            )
            await session.commit()
            http_status = (
                status.HTTP_503_SERVICE_UNAVAILABLE
                if message.startswith("AI question generation is not configured")
                or "quota or rate limit" in message
                or "temporarily unavailable" in message
                else status.HTTP_502_BAD_GATEWAY
            )
            raise HTTPException(status_code=http_status, detail=message) from exc

        return await QuizService.get_generation(quiz_id, generation_id, user, session)

    @staticmethod
    async def list_generations(
        quiz_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        session = QuizService._require_database(session)
        await QuizService._require_quiz_teacher(
            session, quiz_id, user, require_active=False
        )
        result = await session.execute(
            text(
                "SELECT question_id AS generation_id, quiz_id, "
                "(generation_data->>'topic_id')::int AS topic_id, generation_data->>'topic' AS topic, "
                "(generation_data->>'question_count')::int AS question_count, "
                "generation_data->>'difficulty' AS difficulty, "
                "generation_data->>'instructions' AS instructions, "
                "generation_data->>'status' AS status, "
                "generation_data->>'failure_reason' AS failure_reason, "
                "(generation_data->>'created_at')::timestamptz AS created_at, "
                "(generation_data->>'completed_at')::timestamptz AS completed_at "
                "FROM public.questions WHERE quiz_id = :quiz_id AND question_kind = 'GENERATION' "
                "ORDER BY question_id"
            ),
            {"quiz_id": quiz_id},
        )
        return [dict(row) for row in result.mappings().all()]

    @staticmethod
    async def get_generation(
        quiz_id: int,
        generation_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = QuizService._require_database(session)
        await QuizService._require_quiz_teacher(
            session, quiz_id, user, require_active=False
        )
        generation = await session.execute(
            text(
                "SELECT question_id AS generation_id, quiz_id, "
                "(generation_data->>'topic_id')::int AS topic_id, generation_data->>'topic' AS topic, "
                "(generation_data->>'question_count')::int AS question_count, "
                "generation_data->>'difficulty' AS difficulty, "
                "generation_data->>'instructions' AS instructions, "
                "generation_data->>'status' AS status, "
                "generation_data->>'failure_reason' AS failure_reason, "
                "(generation_data->>'created_at')::timestamptz AS created_at, "
                "(generation_data->>'completed_at')::timestamptz AS completed_at "
                "FROM public.questions WHERE quiz_id = :quiz_id "
                "AND question_id = :generation_id AND question_kind = 'GENERATION'"
            ),
            {"quiz_id": quiz_id, "generation_id": generation_id},
        )
        row = generation.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Generation not found")
        candidates = await session.execute(
            text(
                "SELECT question_id AS generation_question_id, generation_id, question_text, option_a, "
                "option_b, option_c, option_d, correct_option, marks, explanation, "
                "question_fingerprint, is_selected FROM public.questions "
                "WHERE quiz_id = :quiz_id AND generation_id = :generation_id "
                "AND question_kind IN ('CANDIDATE', 'FINALIZED') ORDER BY question_id"
            ),
            {"quiz_id": quiz_id, "generation_id": generation_id},
        )
        return {**dict(row), "questions": [dict(candidate) for candidate in candidates.mappings().all()]}

    @staticmethod
    async def get_selected_questions(
        quiz_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        session = QuizService._require_database(session)
        await QuizService._require_quiz_teacher(
            session, quiz_id, user, require_active=False
        )
        result = await session.execute(
            text(
                "SELECT candidate.question_id AS generation_question_id, candidate.generation_id, candidate.question_text, "
                "candidate.option_a, candidate.option_b, candidate.option_c, candidate.option_d, "
                "candidate.correct_option, candidate.marks, candidate.explanation "
                "FROM public.questions candidate "
                "JOIN public.questions generation "
                "ON generation.question_id = candidate.generation_id "
                "AND generation.question_kind = 'GENERATION' "
                "WHERE candidate.quiz_id = :quiz_id AND candidate.question_kind = 'CANDIDATE' "
                "AND candidate.is_selected AND generation.generation_data->>'status' = 'COMPLETED' "
                "ORDER BY candidate.question_id"
            ),
            {"quiz_id": quiz_id},
        )
        return [dict(row) for row in result.mappings().all()]

    @staticmethod
    async def select_questions(
        quiz_id: int,
        payload: QuizQuestionSelection,
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        session = QuizService._require_database(session)
        quiz = await QuizService._require_quiz_teacher(session, quiz_id, user, lock=True)
        QuizService._require_draft(quiz)
        await QuizService._ensure_not_finalized(session, quiz_id)
        await QuizService._add_question_selections(
            session,
            quiz_id,
            int(quiz["question_count"]),
            payload.generation_question_ids,
        )
        result = await session.execute(
            text(
                "SELECT question_id AS generation_question_id, generation_id, question_text, option_a, "
                "option_b, option_c, option_d, correct_option, marks, explanation "
                "FROM public.questions WHERE quiz_id = :quiz_id "
                "AND question_kind = 'CANDIDATE' AND is_selected ORDER BY question_id"
            ),
            {"quiz_id": quiz_id},
        )
        selected = [dict(row) for row in result.mappings().all()]
        await session.commit()
        return selected

    @staticmethod
    async def deselect_question(
        quiz_id: int,
        generation_question_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        session = QuizService._require_database(session)
        quiz = await QuizService._require_quiz_teacher(session, quiz_id, user, lock=True)
        QuizService._require_draft(quiz)
        await QuizService._ensure_not_finalized(session, quiz_id)
        result = await session.execute(
            text(
                "UPDATE public.questions SET is_selected = FALSE "
                "WHERE quiz_id = :quiz_id AND question_id = :question_id "
                "AND question_kind = 'CANDIDATE' AND is_selected RETURNING question_id"
            ),
            {"quiz_id": quiz_id, "question_id": generation_question_id},
        )
        if result.scalar_one_or_none() is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected candidate question not found")
        selected = await session.execute(
            text(
                "SELECT question_id AS generation_question_id, generation_id, question_text, option_a, "
                "option_b, option_c, option_d, correct_option, marks, explanation "
                "FROM public.questions WHERE quiz_id = :quiz_id "
                "AND question_kind = 'CANDIDATE' AND is_selected ORDER BY question_id"
            ),
            {"quiz_id": quiz_id},
        )
        remaining = [dict(row) for row in selected.mappings().all()]
        await session.commit()
        return remaining

    @staticmethod
    async def finalize_questions(
        quiz_id: int,
        payload: QuizFinalize | None,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = QuizService._require_database(session)
        quiz = await QuizService._require_quiz_teacher(session, quiz_id, user, lock=True)
        QuizService._require_draft(quiz)
        await QuizService._ensure_not_finalized(session, quiz_id)
        if payload and payload.generation_question_ids:
            await QuizService._add_question_selections(
                session,
                quiz_id,
                int(quiz["question_count"]),
                payload.generation_question_ids,
            )
        candidates = await session.execute(
            text(
                "SELECT candidate.question_id AS generation_question_id, candidate.question_text, candidate.option_a, "
                "candidate.option_b, candidate.option_c, candidate.option_d, candidate.correct_option, "
                "candidate.explanation, candidate.question_fingerprint "
                "FROM public.questions candidate "
                "JOIN public.questions generation "
                "ON generation.question_id = candidate.generation_id "
                "AND generation.question_kind = 'GENERATION' "
                "WHERE candidate.quiz_id = :quiz_id AND candidate.question_kind = 'CANDIDATE' "
                "AND candidate.is_selected AND generation.generation_data->>'status' = 'COMPLETED' "
                "ORDER BY candidate.question_id"
            ),
            {"quiz_id": quiz_id},
        )
        rows = [dict(row) for row in candidates.mappings().all()]
        if len(rows) != int(quiz["question_count"]):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Select exactly {quiz['question_count']} questions before finalizing",
            )
        fingerprints = [str(row["question_fingerprint"]).strip() for row in rows]
        if len(fingerprints) != len(set(fingerprints)):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Selected questions must be unique")

        total_cents = int(Decimal(str(quiz["total_marks"])) * 100)
        base_cents, extra_cents = divmod(total_cents, len(rows))
        question_ids = []
        try:
            for index, row in enumerate(rows):
                mark_cents = base_cents + (1 if index < extra_cents else 0)
                result = await session.execute(
                    text(
                        "UPDATE public.questions SET question_kind = 'FINALIZED', marks = :marks, "
                        "is_selected = FALSE WHERE quiz_id = :quiz_id "
                        "AND question_id = :question_id AND question_kind = 'CANDIDATE' "
                        "AND is_selected RETURNING question_id"
                    ),
                    {
                        "quiz_id": quiz_id,
                        "question_id": row["generation_question_id"],
                        "marks": Decimal(mark_cents) / 100,
                    },
                )
                question_id = result.scalar_one_or_none()
                if question_id is None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="A selected candidate changed during finalization",
                    )
                question_ids.append(int(question_id))
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Quiz questions could not be finalized; one or more may already be in use",
            ) from exc
        return {"quiz_id": quiz_id, "finalized": True, "question_ids": question_ids}

    @staticmethod
    async def _ensure_not_finalized(session: AsyncSession, quiz_id: int) -> None:
        current = await session.execute(
            text(
                "SELECT COUNT(*) FROM public.questions "
                "WHERE quiz_id = :quiz_id AND question_kind = 'FINALIZED'"
            ),
            {"quiz_id": quiz_id},
        )
        if int(current.scalar_one()) != 0:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quiz questions were already finalized")

    @staticmethod
    async def _add_question_selections(
        session: AsyncSession,
        quiz_id: int,
        required_count: int,
        candidate_ids: list[int],
    ) -> None:
        candidates = await session.execute(
            text(
                "SELECT candidate.question_id "
                "FROM public.questions candidate "
                "JOIN public.questions generation "
                "ON generation.question_id = candidate.generation_id "
                "AND generation.question_kind = 'GENERATION' "
                "WHERE candidate.quiz_id = :quiz_id AND candidate.question_kind = 'CANDIDATE' "
                "AND candidate.question_id = ANY(:candidate_ids) "
                "AND generation.generation_data->>'status' = 'COMPLETED'"
            ),
            {"quiz_id": quiz_id, "candidate_ids": candidate_ids},
        )
        valid_ids = {int(row[0]) for row in candidates.all()}
        if valid_ids != set(candidate_ids):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Every selected question must belong to a completed generation for this quiz",
            )
        existing = await session.execute(
            text(
                "SELECT question_id FROM public.questions "
                "WHERE quiz_id = :quiz_id AND question_kind = 'CANDIDATE' AND is_selected"
            ),
            {"quiz_id": quiz_id},
        )
        selected_ids = {int(row[0]) for row in existing.all()}
        selected_ids.update(candidate_ids)
        if len(selected_ids) > required_count:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A maximum of {required_count} questions can be selected",
            )
        await session.execute(
            text(
                "UPDATE public.questions SET is_selected = TRUE "
                "WHERE quiz_id = :quiz_id AND question_kind = 'CANDIDATE' "
                "AND question_id = ANY(:candidate_ids)"
            ),
            {"quiz_id": quiz_id, "candidate_ids": candidate_ids},
        )

    @staticmethod
    async def publish_quiz(
        quiz_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = QuizService._require_database(session)
        quiz = await QuizService._require_quiz_teacher(session, quiz_id, user, lock=True)
        QuizService._require_draft(quiz)
        await session.execute(
            text(
                "UPDATE public.questions SET generation_data = generation_data || "
                "jsonb_build_object('status', 'FAILED', 'failure_reason', "
                "'Generation request timed out', 'completed_at', clock_timestamp()) "
                "WHERE quiz_id = :quiz_id AND question_kind = 'GENERATION' "
                "AND generation_data->>'status' = 'PENDING' "
                "AND (generation_data->>'created_at')::timestamptz "
                "< clock_timestamp() - INTERVAL '5 minutes'"
            ),
            {"quiz_id": quiz_id},
        )
        pending_generation = await session.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM public.questions "
                "WHERE quiz_id = :quiz_id AND question_kind = 'GENERATION' "
                "AND generation_data->>'status' = 'PENDING')"
            ),
            {"quiz_id": quiz_id},
        )
        if pending_generation.scalar_one():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Wait for question generation to finish before publishing")
        aggregate = await session.execute(
            text(
                "SELECT COUNT(*) AS question_count, COALESCE(SUM(marks), 0) AS total_marks, "
                "BOOL_AND(char_length(trim(explanation)) > 0) AS has_explanations "
                "FROM public.questions WHERE quiz_id = :quiz_id AND question_kind = 'FINALIZED'"
            ),
            {"quiz_id": quiz_id},
        )
        question_set = aggregate.mappings().one()
        if int(question_set["question_count"]) != int(quiz["question_count"]):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quiz does not have the required finalized questions")
        if Decimal(str(question_set["total_marks"])) != Decimal(str(quiz["total_marks"])):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Question marks must equal quiz total_marks")
        if not question_set["has_explanations"]:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Every question needs an explanation")
        if not quiz["duration_minutes"] or int(quiz["duration_minutes"]) <= 0:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quiz duration must be positive")
        if quiz["start_time"] and quiz["end_time"] and quiz["end_time"] <= quiz["start_time"]:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quiz timing window is invalid")
        if quiz["end_time"]:
            now_result = await session.execute(text("SELECT clock_timestamp()"))
            if quiz["end_time"] <= now_result.scalar_one():
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quiz end_time must be in the future")

        result = await session.execute(
            text(
                "UPDATE public.quizzes SET status = 'PUBLISHED', created_at = clock_timestamp() "
                "WHERE quiz_id = :quiz_id AND status = 'DRAFT' "
                "RETURNING quiz_id, status, created_at"
            ),
            {"quiz_id": quiz_id},
        )
        published = result.mappings().one_or_none()
        if published is None:
            await session.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quiz is no longer a draft")

        # Fetch strictly student-safe MCQ fields (no correct_option or explanation) for streaming.
        mcq_result = await session.execute(
            text(
                "SELECT question_id, question_text, option_a, option_b, option_c, option_d, marks "
                "FROM public.questions "
                "WHERE quiz_id = :quiz_id AND question_kind = 'FINALIZED' "
                "ORDER BY question_id"
            ),
            {"quiz_id": quiz_id},
        )
        mcq_questions = [dict(row) for row in mcq_result.mappings().all()]
        await session.commit()

        spawn_background(
            QuizService._stream_published_quiz_background(
                dict(quiz),
                mcq_questions,
                dict(user),
            )
        )
        return dict(published)

    @staticmethod
    def format_quiz_mcq_stream_content(quiz: dict, questions: list[dict]) -> str:
        """Build student-facing MCQ classwork text with answers and explanations strictly removed."""
        blocks: list[str] = []
        for index, question in enumerate(questions, start=1):
            question_text = str(question.get("question_text") or "").strip()
            option_a = str(question.get("option_a") or "").strip()
            option_b = str(question.get("option_b") or "").strip()
            option_c = str(question.get("option_c") or "").strip()
            option_d = str(question.get("option_d") or "").strip()
            blocks.append(
                f"Q{index}. {question_text}\n"
                f"A) {option_a}\n"
                f"B) {option_b}\n"
                f"C) {option_c}\n"
                f"D) {option_d}"
            )
        if not blocks:
            return "A new MCQ quiz has been published to Classwork."
        return "\n\n".join(blocks) + "\n\nOpen ClassOverFlow Classwork to submit your attempt."

    @staticmethod
    async def _stream_published_quiz_background(
        quiz: dict,
        questions: list[dict],
        author: dict,
    ) -> None:
        try:
            async with AsyncSessionLocal() as bg_session:
                user_id = author.get("user_id")
                role = author.get("role")
                if isinstance(user_id, int) and role:
                    await bg_session.execute(
                        text(
                            "SELECT set_config('app.current_user_id', :uid, true), "
                            "set_config('app.current_user_role', :role, true)"
                        ),
                        {"uid": str(user_id), "role": str(role).upper()},
                    )
                await QuizService._stream_published_quiz(quiz, questions, author, bg_session)
        except Exception as exc:
            logger.warning(
                "Background streaming failed for quiz %s: %s",
                quiz.get("quiz_id"),
                exc,
            )

    @staticmethod
    async def _stream_published_quiz(
        quiz: dict,
        questions: list[dict],
        author: dict,
        session: AsyncSession,
    ) -> None:
        try:
            from app.repositories.streaming_repository import StreamingRepository
            from app.services.streaming.payload_factory import StreamingEvent
            from app.services.streaming.service import StreamingService

            course_id = int(quiz["course_id"])
            course = await StreamingRepository(session).get_course_summary(course_id)
            course_code = (course or {}).get("course_code") or f"COURSE-{course_id}"
            course_name = (course or {}).get("course_name") or course_code
            content = QuizService.format_quiz_mcq_stream_content(quiz, questions)
            event = StreamingEvent(
                course_id=course_id,
                course_code=course_code,
                course_name=course_name,
                event_type="QUIZ_PUBLISHED",
                reference_id=quiz.get("quiz_id"),
                title=quiz["title"],
                content=content,
                author_name=author.get("email", "Instructor"),
                triggered_by_user=author.get("user_id"),
                deadline=quiz.get("end_time"),
                total_marks=str(quiz["total_marks"]) if quiz.get("total_marks") is not None else None,
                duration_minutes=int(quiz["duration_minutes"]) if quiz.get("duration_minutes") is not None else None,
                question_count=len(questions) or (int(quiz["question_count"]) if quiz.get("question_count") is not None else None),
            )
            await StreamingService.stream_course_event(event, author=author, session=session)
        except Exception as exc:
            logger.warning("Failed to stream quiz %s: %s", quiz.get("quiz_id"), exc)

    @staticmethod
    async def close_quiz(
        quiz_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = QuizService._require_database(session)
        quiz = await QuizService._require_quiz_teacher(session, quiz_id, user, lock=True)
        if quiz["status"] == "CLOSED":
            return {"quiz_id": quiz_id, "status": "CLOSED"}
        if quiz["status"] != "PUBLISHED":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only published quizzes can be closed",
            )

        active_attempts = await session.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM public.quiz_attempts "
                "WHERE quiz_id = :quiz_id AND submitted_at IS NULL "
                "AND (expires_at IS NULL OR expires_at > clock_timestamp()))"
            ),
            {"quiz_id": quiz_id},
        )
        if active_attempts.scalar_one():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Wait for active attempts to finish or expire before closing the quiz",
            )

        result = await session.execute(
            text(
                "UPDATE public.quizzes SET status = 'CLOSED' "
                "WHERE quiz_id = :quiz_id AND status = 'PUBLISHED' "
                "RETURNING quiz_id, status"
            ),
            {"quiz_id": quiz_id},
        )
        closed = result.mappings().one_or_none()
        if closed is None:
            await session.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quiz is no longer published")
        await session.commit()
        return dict(closed)

    async def start_attempt(
        self,
        quiz_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = QuizService._require_database(session)
        if user.get("role") != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
        quiz = await QuizService._fetch_quiz(session, quiz_id, lock=True)
        await QuizService._require_enrollment(session, quiz["course_id"], user)
        existing_attempt = await session.execute(
            text(
                "SELECT attempt_id FROM public.quiz_attempts "
                "WHERE quiz_id = :quiz_id AND student_id = :student_id"
            ),
            {"quiz_id": quiz_id, "student_id": user["user_id"]},
        )
        existing_attempt_id = existing_attempt.scalar_one_or_none()
        if existing_attempt_id is not None:
            existing = await self.get_attempt(int(existing_attempt_id), user, session)
            return {**existing, "existing_attempt": True}
        CourseService.require_course_active(quiz)
        if quiz["status"] != "PUBLISHED":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quiz is not published")
        if quiz["duration_minutes"] is None or int(quiz["duration_minutes"]) <= 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Quiz duration must be positive before an attempt can start",
            )
        try:
            result = await session.execute(
                text(
                    "INSERT INTO public.quiz_attempts "
                    "(quiz_id, student_id, answers, attempt_status) "
                    "SELECT :quiz_id, :student_id, '{}'::jsonb, 'IN_PROGRESS' "
                    "FROM (SELECT clock_timestamp() AS server_now) server_clock "
                    "WHERE server_clock.server_now >= COALESCE(:start_time, '-infinity'::timestamptz) "
                    "AND server_clock.server_now < COALESCE(:end_time, 'infinity'::timestamptz) "
                    "RETURNING attempt_id, quiz_id, started_at, expires_at, attempt_status, score, submitted_at"
                ),
                {
                    "quiz_id": quiz_id,
                    "student_id": user["user_id"],
                    "start_time": quiz["start_time"],
                    "end_time": quiz["end_time"],
                },
            )
            attempt = result.mappings().one_or_none()
            if attempt is None:
                await session.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Quiz is outside its available time window",
                )
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            await QuizService._restore_user_context(session, user)
            existing_attempt = await session.execute(
                text(
                    "SELECT attempt_id FROM public.quiz_attempts "
                    "WHERE quiz_id = :quiz_id AND student_id = :student_id"
                ),
                {"quiz_id": quiz_id, "student_id": user["user_id"]},
            )
            existing_attempt_id = existing_attempt.scalar_one_or_none()
            if existing_attempt_id is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An attempt already exists for this quiz",
                ) from exc
            existing = await self.get_attempt(int(existing_attempt_id), user, session)
            return {**existing, "existing_attempt": True}
        await QuizService._restore_user_context(session, user)
        return await self._attempt_response(session, dict(attempt), quiz, user)

    async def get_attempt(
        self,
        attempt_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = QuizService._require_database(session)
        attempt, quiz = await QuizService._get_attempt_for_user(session, attempt_id, user, lock=True)
        now_result = await session.execute(text("SELECT clock_timestamp()"))
        now = now_result.scalar_one()
        timed_out = attempt["submitted_at"] is None and attempt["expires_at"] is not None and now >= attempt["expires_at"]
        if timed_out and quiz["is_active"]:
            await session.execute(text("SELECT public.finalize_expired_quiz_attempts()"))
            await session.commit()
            await self._restore_user_context(session, user)
            attempt, quiz = await QuizService._get_attempt_for_user(session, attempt_id, user)
        return await self._attempt_response(session, attempt, quiz, user)

    async def finalize_saved_attempt(
        self,
        attempt_id: int,
        user: dict,
        session: AsyncSession | None,
        payload: QuizSubmit | None = None,
    ) -> dict:
        session = QuizService._require_database(session)
        attempt, quiz = await QuizService._get_attempt_for_user(
            session, attempt_id, user, lock=True
        )
        if attempt["submitted_at"] is not None:
            return await self._attempt_response(session, attempt, quiz, user)

        CourseService.require_course_active(quiz)
        now_result = await session.execute(text("SELECT clock_timestamp()"))
        timed_out = (
            attempt["expires_at"] is not None
            and now_result.scalar_one() >= attempt["expires_at"]
        )
        questions = await QuizService._questions_for_grading(session, quiz["quiz_id"])
        if timed_out or payload is None:
            selected_answers = QuizService._stored_answers(attempt)
        else:
            valid_question_ids = {int(question["question_id"]) for question in questions}
            selected_answers = {
                answer.question_id: answer.selected_option
                for answer in payload.answers
            }
            if not set(selected_answers).issubset(valid_question_ids):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="An answer refers to a question outside this quiz",
                )
        graded = await self._grade_attempt(
            session,
            attempt,
            quiz,
            selected_answers,
            timed_out=timed_out,
            questions=questions,
        )
        if not graded:
            await session.rollback()
            await QuizService._restore_user_context(session, user)
            attempt, quiz = await QuizService._get_attempt_for_user(
                session, attempt_id, user, lock=True
            )
            if attempt["submitted_at"] is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Attempt could not be finalized",
                )
            return await self._attempt_response(session, attempt, quiz, user)

        await session.commit()
        await QuizService._restore_user_context(session, user)
        completed_attempt, completed_quiz = await QuizService._get_attempt_for_user(
            session, attempt_id, user
        )
        return await self._attempt_response(
            session, completed_attempt, completed_quiz, user
        )

    async def submit_attempt(
        self,
        attempt_id: int,
        payload: QuizSubmit,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = QuizService._require_database(session)
        attempt, quiz = await QuizService._get_attempt_for_user(
            session, attempt_id, user, lock=True, for_write=True
        )
        if attempt["submitted_at"] is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Attempt is already complete")
        now_result = await session.execute(text("SELECT clock_timestamp()"))
        now = now_result.scalar_one()
        if attempt["expires_at"] is not None and now >= attempt["expires_at"]:
            await session.execute(text("SELECT public.finalize_expired_quiz_attempts()"))
            await session.commit()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Attempt expired and was submitted automatically")

        questions = await QuizService._questions_for_grading(session, quiz["quiz_id"])
        valid_question_ids = {int(question["question_id"]) for question in questions}
        selected = {
            answer.question_id: answer.selected_option
            for answer in payload.answers
        }
        if not set(selected).issubset(valid_question_ids):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="An answer refers to a question outside this quiz")
        graded = await self._grade_attempt(
            session,
            attempt,
            quiz,
            selected,
            timed_out=False,
            questions=questions,
        )
        if not graded:
            await session.rollback()
            await QuizService._restore_user_context(session, user)
            attempt, quiz = await QuizService._get_attempt_for_user(
                session, attempt_id, user, lock=True, for_write=True
            )
            now_result = await session.execute(text("SELECT clock_timestamp()"))
            now = now_result.scalar_one()
            if attempt["expires_at"] is not None and now >= attempt["expires_at"]:
                await session.execute(text("SELECT public.finalize_expired_quiz_attempts()"))
                await session.commit()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Attempt expired and was submitted automatically",
                )
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Attempt could not be submitted")
        await session.commit()
        await self._restore_user_context(session, user)
        completed_attempt, completed_quiz = await QuizService._get_attempt_for_user(session, attempt_id, user)
        return await self._attempt_response(session, completed_attempt, completed_quiz, user)

    async def save_attempt_answers(
        self,
        attempt_id: int,
        payload: QuizSubmit,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = QuizService._require_database(session)
        attempt, quiz = await QuizService._get_attempt_for_user(
            session, attempt_id, user, lock=True, for_write=True
        )
        if attempt["submitted_at"] is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Attempt is already complete")

        now_result = await session.execute(text("SELECT clock_timestamp()"))
        now = now_result.scalar_one()
        if attempt["expires_at"] is not None and now >= attempt["expires_at"]:
            await session.execute(text("SELECT public.finalize_expired_quiz_attempts()"))
            await session.commit()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Attempt expired and was submitted automatically")

        questions = await QuizService._questions_for_grading(session, quiz["quiz_id"])
        valid_question_ids = {int(question["question_id"]) for question in questions}
        selected = {answer.question_id: answer.selected_option for answer in payload.answers}
        if not set(selected).issubset(valid_question_ids):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="An answer refers to a question outside this quiz",
            )
        saved = await session.execute(
            text(
                "UPDATE public.quiz_attempts SET answers = CAST(:answers AS jsonb) "
                "WHERE attempt_id = :attempt_id AND student_id = :student_id "
                "AND submitted_at IS NULL "
                "AND expires_at > clock_timestamp() "
                "RETURNING attempt_id"
            ),
            {
                "answers": json.dumps({str(key): value for key, value in selected.items()}),
                "attempt_id": attempt_id,
                "student_id": user["user_id"],
            },
        )
        if saved.scalar_one_or_none() is None:
            await session.execute(text("SELECT public.finalize_expired_quiz_attempts()"))
            await session.commit()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Attempt expired and was submitted automatically")
        await session.commit()
        return {"saved": True}

    @staticmethod
    async def list_results(
        quiz_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        session = QuizService._require_database(session)
        quiz = await QuizService._require_quiz_teacher(
            session, quiz_id, user, require_active=False
        )
        result = await session.execute(
            text(
                "SELECT a.attempt_id, a.student_id, s.full_name AS student_name, a.score, "
                "a.attempt_status, a.started_at, a.submitted_at, a.expires_at "
                "FROM public.quiz_attempts a "
                "JOIN public.students s ON s.student_id = a.student_id "
                "WHERE a.quiz_id = :quiz_id AND EXISTS ("
                "SELECT 1 FROM public.quizzes q JOIN public.courses c ON c.course_id = q.course_id "
                "WHERE q.quiz_id = a.quiz_id AND c.course_id = :course_id "
                "AND c.teacher_id = :teacher_id) ORDER BY a.started_at"
            ),
            {
                "quiz_id": quiz_id,
                "course_id": quiz["course_id"],
                "teacher_id": user["user_id"],
            },
        )
        return [dict(row) for row in result.mappings().all()]

    @staticmethod
    async def _require_course_teacher(
        session: AsyncSession,
        course_id: int,
        user: dict,
        *,
        require_active: bool = True,
    ) -> dict:
        if user.get("role") != "teacher":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher access required")
        result = await session.execute(
            text(
                "SELECT course_id, teacher_id, is_active FROM public.courses "
                "WHERE course_id = :course_id AND teacher_id = :teacher_id FOR SHARE"
            ),
            {"course_id": course_id, "teacher_id": user["user_id"]},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course owner access required")
        if require_active:
            CourseService.require_course_active(dict(row))
        return dict(row)

    @staticmethod
    async def _fetch_quiz(
        session: AsyncSession,
        quiz_id: int,
        *,
        lock: bool = False,
    ) -> dict:
        lock_clause = " FOR UPDATE OF q, c" if lock else ""
        result = await session.execute(
            text(
                "SELECT q.quiz_id, q.course_id, q.created_by, q.title, q.topic_id, q.question_count, "
                "q.total_marks, q.duration_minutes, q.start_time, q.end_time, q.status, q.created_at, "
                "c.is_active "
                "FROM public.quizzes q JOIN public.courses c ON c.course_id = q.course_id "
                "WHERE q.quiz_id = :quiz_id" + lock_clause
            ),
            {"quiz_id": quiz_id},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quiz not found")
        return dict(row)

    @staticmethod
    async def _require_quiz_teacher(
        session: AsyncSession,
        quiz_id: int,
        user: dict,
        *,
        lock: bool = False,
        require_active: bool = True,
    ) -> dict:
        quiz = await QuizService._fetch_quiz(session, quiz_id, lock=lock)
        await QuizService._require_course_teacher(
            session,
            quiz["course_id"],
            user,
            require_active=require_active,
        )
        return quiz

    @staticmethod
    def _require_draft(quiz: dict) -> None:
        if quiz["status"] != "DRAFT":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only draft quizzes can be changed")

    @staticmethod
    async def _restore_user_context(session: AsyncSession, user: dict) -> None:
        user_id = int(user["user_id"])
        role = str(user["role"]).upper()
        await session.execute(
            text(
                "SELECT set_config('app.current_user_id', :uid, true), "
                "set_config('app.current_user_role', :role, true)"
            ),
            {"uid": str(user_id), "role": role},
        )
        if hasattr(session, "info"):
            session.info["rls_context_set"] = (user_id, role)

    @staticmethod
    async def _require_enrollment(session: AsyncSession, course_id: int, user: dict) -> None:
        if user.get("role") != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
        result = await session.execute(
            text(
                "SELECT 1 FROM public.enrollments "
                "WHERE course_id = :course_id AND student_id = :student_id"
            ),
            {"course_id": course_id, "student_id": user["user_id"]},
        )
        if result.scalar_one_or_none() is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course enrollment required")

    @staticmethod
    async def _quiz_with_questions(session: AsyncSession, quiz: dict, *, teacher: bool) -> dict:
        result = dict(quiz)
        if teacher:
            questions = await session.execute(
                text(
                    "SELECT question_id, question_text, option_a, option_b, option_c, option_d, "
                    "correct_option, marks, explanation FROM public.questions "
                    "WHERE quiz_id = :quiz_id AND question_kind = 'FINALIZED' ORDER BY question_id"
                ),
                {"quiz_id": quiz["quiz_id"]},
            )
            result["questions"] = [dict(row) for row in questions.mappings().all()]
            return result
        questions = await session.execute(
            text(
                "SELECT question_id, question_text, option_a, option_b, option_c, option_d, marks "
                "FROM public.questions WHERE quiz_id = :quiz_id "
                "AND question_kind = 'FINALIZED' ORDER BY question_id"
            ),
            {"quiz_id": quiz["quiz_id"]},
        )
        result["questions"] = [dict(row) for row in questions.mappings().all()]
        return result

    @staticmethod
    async def _get_attempt_for_user(
        session: AsyncSession,
        attempt_id: int,
        user: dict,
        *,
        lock: bool = False,
        for_write: bool = False,
    ) -> tuple[dict, dict]:
        if user.get("role") == "student":
            condition = "a.student_id = :user_id"
        elif user.get("role") == "teacher":
            condition = (
                "EXISTS (SELECT 1 FROM public.quizzes q JOIN public.courses c "
                "ON c.course_id = q.course_id WHERE q.quiz_id = a.quiz_id "
                "AND c.teacher_id = :user_id)"
            )
        else:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Quiz attempt access required")
        lock_clause = (
            " FOR UPDATE OF a, c"
            if lock and for_write
            else " FOR UPDATE OF a"
            if lock
            else ""
        )
        result = await session.execute(
            text(
                "SELECT a.attempt_id, a.quiz_id, a.student_id, a.score, a.answers, a.started_at, "
                "a.submitted_at, a.expires_at, a.attempt_status, q.course_id, q.title, q.question_count, "
                "q.total_marks, q.duration_minutes, q.start_time, q.end_time, q.status AS quiz_status, "
                "c.is_active "
                "FROM public.quiz_attempts a JOIN public.quizzes q ON q.quiz_id = a.quiz_id "
                "JOIN public.courses c ON c.course_id = q.course_id "
                "WHERE a.attempt_id = :attempt_id AND " + condition + lock_clause
            ),
            {"attempt_id": attempt_id, "user_id": user["user_id"]},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quiz attempt not found")
        data = dict(row)
        if for_write:
            CourseService.require_course_active(data)
        if user.get("role") == "student":
            await QuizService._require_enrollment(session, data["course_id"], user)
        attempt = {key: data[key] for key in (
            "attempt_id", "quiz_id", "student_id", "score", "answers", "started_at",
            "submitted_at", "expires_at", "attempt_status",
        )}
        quiz = {key: data[key] for key in (
            "quiz_id", "course_id", "title", "question_count", "total_marks",
            "duration_minutes", "start_time", "end_time", "quiz_status",
            "is_active",
        )}
        return attempt, quiz

    @staticmethod
    async def _questions_for_grading(session: AsyncSession, quiz_id: int) -> list[dict]:
        result = await session.execute(
            text(
                "SELECT question_id, quiz_id, question_text, option_a, option_b, option_c, option_d, "
                "correct_option, marks, explanation FROM public.questions "
                "WHERE quiz_id = :quiz_id AND question_kind = 'FINALIZED' ORDER BY question_id"
            ),
            {"quiz_id": quiz_id},
        )
        return [dict(row) for row in result.mappings().all()]

    async def _grade_attempt(
        self,
        session: AsyncSession,
        attempt: dict,
        quiz: dict,
        selected_answers: dict[int, str | None],
        *,
        timed_out: bool,
        questions: list[dict] | None = None,
    ) -> bool:
        questions = questions or await QuizService._questions_for_grading(session, int(quiz["quiz_id"]))
        graded = self.grading_strategy.grade(questions, selected_answers)
        await session.execute(text("SELECT set_config('app.quiz_server_grading', 'true', TRUE)"))
        score = sum((answer["earned_marks"] for answer in graded), Decimal("0"))
        result = await session.execute(
            text(
                "UPDATE public.quiz_attempts SET score = :score, answers = CAST(:answers AS jsonb), "
                "submitted_at = clock_timestamp(), attempt_status = :attempt_status "
                "WHERE attempt_id = :attempt_id AND student_id = :student_id AND submitted_at IS NULL "
                "AND (:timed_out OR expires_at > clock_timestamp()) "
                "RETURNING attempt_id"
            ),
            {
                "score": score,
                "answers": json.dumps({str(key): value for key, value in selected_answers.items()}),
                "attempt_status": "TIMED_OUT" if timed_out else "SUBMITTED",
                "timed_out": timed_out,
                "attempt_id": attempt["attempt_id"],
                "student_id": attempt["student_id"],
            },
        )
        await session.execute(text("SELECT set_config('app.quiz_server_grading', 'false', TRUE)"))
        return result.scalar_one_or_none() is not None

    @staticmethod
    def _stored_answers(attempt: dict) -> dict[int, str | None]:
        answers = attempt.get("answers") or {}
        if not isinstance(answers, dict):
            return {}
        return {
            int(question_id): selected_option
            for question_id, selected_option in answers.items()
            if str(question_id).isdigit()
            and (selected_option is None or selected_option in ("A", "B", "C", "D"))
        }

    async def _attempt_response(
        self,
        session: AsyncSession,
        attempt: dict,
        quiz: dict,
        user: dict,
    ) -> dict:
        result = {
            "attempt_id": attempt["attempt_id"],
            "quiz_id": attempt["quiz_id"],
            "started_at": attempt["started_at"],
            "expires_at": attempt["expires_at"],
            "submitted_at": attempt["submitted_at"],
            "status": attempt["attempt_status"],
            "score": attempt["score"],
            "total_marks": quiz["total_marks"],
        }
        if attempt["submitted_at"] is None:
            questions = await session.execute(
                text(
                    "SELECT question_id, question_text, option_a, option_b, option_c, option_d, marks "
                    "FROM public.questions WHERE quiz_id = :quiz_id "
                    "AND question_kind = 'FINALIZED' ORDER BY question_id"
                ),
                {"quiz_id": attempt["quiz_id"]},
            )
            result["questions"] = [dict(row) for row in questions.mappings().all()]
            if user.get("role") == "student":
                result["selected_answers"] = QuizService._stored_answers(attempt)
            return result

        # Answer scripts and explanations remain teacher-only permanently.
        if user.get("role") == "student":
            result["review_available"] = False
            return result

        questions = await QuizService._questions_for_grading(session, int(attempt["quiz_id"]))
        graded = {
            answer["question_id"]: answer
            for answer in self.grading_strategy.grade(
                questions,
                QuizService._stored_answers(attempt),
            )
        }
        result["answers"] = [
            {
                **question,
                "selected_option": graded[int(question["question_id"])]["selected_option"],
                "is_correct": graded[int(question["question_id"])]["is_correct"],
                "earned_marks": graded[int(question["question_id"])]["earned_marks"],
            }
            for question in questions
        ]
        return result

