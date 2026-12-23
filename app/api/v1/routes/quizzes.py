from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_roles
from app.db.database import get_db_with_user_context
from app.schemas.quiz import (
    QuizCreate,
    QuizFinalize,
    QuizGenerationRequest,
    QuizQuestionSelection,
    QuizSubmit,
    QuizTimingUpdate,
)
from app.services.quiz_service import QuizService
from app.services.request_rate_limiter import RequestRateLimiter

course_quiz_router = APIRouter(prefix="/api/v1/courses", tags=["Quizzes"])
quiz_router = APIRouter(prefix="/api/v1/quizzes", tags=["Quizzes"])

_service = QuizService()


@course_quiz_router.post("/{course_id}/quizzes", status_code=status.HTTP_201_CREATED)
async def create_quiz(
    course_id: int,
    payload: QuizCreate,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.create_quiz(course_id, payload, user, session)}


@course_quiz_router.get("/{course_id}/quizzes")
async def list_course_quizzes(
    course_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.list_course_quizzes(course_id, user, session)}


@course_quiz_router.get("/{course_id}/quizzes/{quiz_id}/results")
async def list_quiz_results(
    course_id: int,
    quiz_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    session = _service._require_database(session)
    quiz = await _service._require_quiz_teacher(
        session, quiz_id, user, require_active=False
    )
    if quiz["course_id"] != course_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quiz not found")
    return {"data": await _service.list_results(quiz_id, user, session)}


@quiz_router.get("/{quiz_id}")
async def get_quiz(
    quiz_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.get_quiz(quiz_id, user, session)}


@quiz_router.delete("/{quiz_id}")
async def delete_draft_quiz(
    quiz_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.delete_draft_quiz(quiz_id, user, session)}


@quiz_router.put("/{quiz_id}/timing")
async def update_quiz_timing(
    quiz_id: int,
    payload: QuizTimingUpdate,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await _service.update_quiz_timing(
            quiz_id, payload, user, session
        )
    }


@quiz_router.post("/{quiz_id}/generations", status_code=status.HTTP_201_CREATED)
async def generate_quiz_questions(
    quiz_id: int,
    payload: QuizGenerationRequest,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await RequestRateLimiter.enforce_user("quiz_generation", user, max_requests=10)
    return {"data": await _service.generate_questions(quiz_id, payload, user, session)}


@quiz_router.get("/{quiz_id}/generations")
async def list_quiz_generations(
    quiz_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.list_generations(quiz_id, user, session)}


@quiz_router.get("/{quiz_id}/generations/{generation_id}")
async def get_quiz_generation(
    quiz_id: int,
    generation_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.get_generation(quiz_id, generation_id, user, session)}


@quiz_router.get("/{quiz_id}/selections")
async def get_selected_quiz_questions(
    quiz_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.get_selected_questions(quiz_id, user, session)}


@quiz_router.post("/{quiz_id}/selections")
async def select_quiz_questions(
    quiz_id: int,
    payload: QuizQuestionSelection,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.select_questions(quiz_id, payload, user, session)}


@quiz_router.delete("/{quiz_id}/selections/{generation_question_id}")
async def deselect_quiz_question(
    quiz_id: int,
    generation_question_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await _service.deselect_question(
            quiz_id,
            generation_question_id,
            user,
            session,
        )
    }


@quiz_router.post("/{quiz_id}/finalize")
async def finalize_quiz_questions(
    quiz_id: int,
    user: dict = Depends(require_roles("teacher")),
    payload: QuizFinalize | None = None,
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.finalize_questions(quiz_id, payload, user, session)}


@quiz_router.post("/{quiz_id}/publish")
async def publish_quiz(
    quiz_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.publish_quiz(quiz_id, user, session)}


@quiz_router.post("/{quiz_id}/close")
async def close_quiz(
    quiz_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.close_quiz(quiz_id, user, session)}


@quiz_router.post("/{quiz_id}/attempts", status_code=status.HTTP_201_CREATED)
async def start_quiz_attempt(
    quiz_id: int,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.start_attempt(quiz_id, user, session)}


@quiz_router.get("/attempts/{attempt_id}")
async def get_quiz_attempt(
    attempt_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.get_attempt(attempt_id, user, session)}


@quiz_router.post("/attempts/{attempt_id}/finalize")
async def finalize_quiz_attempt(
    attempt_id: int,
    user: dict = Depends(require_roles("student")),
    payload: QuizSubmit | None = None,
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await _service.finalize_saved_attempt(
            attempt_id, user, session, payload
        )
    }


@quiz_router.post("/attempts/{attempt_id}/submit")
async def submit_quiz_attempt(
    attempt_id: int,
    payload: QuizSubmit,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.submit_attempt(attempt_id, payload, user, session)}


@quiz_router.put("/attempts/{attempt_id}/answers")
async def save_quiz_attempt_answers(
    attempt_id: int,
    payload: QuizSubmit,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await _service.save_attempt_answers(attempt_id, payload, user, session)}


@quiz_router.get("/attempts/{attempt_id}/results")
async def get_quiz_attempt_results(
    attempt_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    result = await _service.get_attempt(attempt_id, user, session)
    if result["submitted_at"] is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quiz attempt is not complete")
    return {"data": result}
