from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_roles
from app.db.database import get_db_with_user_context
from app.schemas.poll import PollCreate, PollResponse, PollResultsEmailRequest, PollVoteRequest
from app.services.poll_service import PollService
from app.services.request_rate_limiter import RequestRateLimiter
from app.services.streaming.service import (
    NotificationDispatcher,
    get_notification_dispatcher,
)

course_poll_router = APIRouter(prefix="/api/v1/courses", tags=["Polls"])
poll_router = APIRouter(prefix="/api/v1/polls", tags=["Polls"])


@course_poll_router.post(
    "/{course_id}/polls",
    status_code=status.HTTP_201_CREATED,
    response_model=dict[str, PollResponse],
)
async def create_course_poll(
    course_id: int,
    payload: PollCreate,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
    dispatcher: NotificationDispatcher = Depends(get_notification_dispatcher),
):
    return {
        "data": await PollService.create_poll(
            course_id,
            payload,
            user,
            session,
            dispatcher=dispatcher,
        )
    }


@course_poll_router.get(
    "/{course_id}/polls",
    response_model=dict[str, list[PollResponse]],
)
async def list_course_polls(
    course_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await PollService.list_course_polls(course_id, user, session)}


@poll_router.get(
    "/my",
    response_model=dict[str, list[PollResponse]],
)
async def list_my_polls(
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await PollService.list_my_polls(user, session)}


@poll_router.post(
    "/{poll_id}/vote",
    response_model=dict[str, PollResponse],
)
async def vote_in_poll(
    poll_id: int,
    payload: PollVoteRequest,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await PollService.cast_vote(poll_id, payload, user, session)}


@poll_router.post(
    "/{poll_id}/close",
    response_model=dict[str, PollResponse],
)
async def close_poll(
    poll_id: int,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await PollService.close_poll(poll_id, user, session)}


@poll_router.post("/{poll_id}/send-results")
async def send_poll_results(
    poll_id: int,
    payload: PollResultsEmailRequest,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await RequestRateLimiter.enforce_user("result_email", user, max_requests=10)
    return {
        "data": await PollService.send_results_email(
            poll_id,
            payload,
            user,
            session,
        )
    }
