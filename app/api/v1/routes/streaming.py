from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.db.database import get_db_with_user_context
from app.schemas.streaming import (
    CourseStreamingPreferenceItem,
    CourseStreamingPreferenceUpdate,
    CRBroadcastRequest,
    CRBroadcastResponse,
    PlatformStatusResponse,
    PlatformTestResponse,
    PlatformUpsertRequest,
    TelegramLinkResponse,
    TelegramVerifyRequest,
)
from app.services.request_rate_limiter import RequestRateLimiter
from app.services.streaming.service import (
    NotificationDispatcher,
    StreamingService,
    get_notification_dispatcher,
)

streaming_router = APIRouter(prefix="/api/v1/streaming", tags=["External Streaming"])
course_streaming_router = APIRouter(prefix="/api/v1/courses", tags=["External Streaming"])


@streaming_router.get("/platforms", response_model=dict[str, list[PlatformStatusResponse]])
async def list_platforms(
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await StreamingService.list_platforms(user, session)}


@streaming_router.post("/platforms/TELEGRAM/link", response_model=dict[str, TelegramLinkResponse])
async def create_telegram_link(
    user: dict = Depends(get_current_user),
    dispatcher: NotificationDispatcher = Depends(get_notification_dispatcher),
):
    return {"data": await StreamingService.create_telegram_link(user, dispatcher)}


@streaming_router.post("/platforms/TELEGRAM/verify", response_model=dict[str, PlatformStatusResponse])
async def verify_telegram_link(
    payload: TelegramVerifyRequest,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
    dispatcher: NotificationDispatcher = Depends(get_notification_dispatcher),
):
    return {"data": await StreamingService.verify_telegram_link(payload, user, dispatcher, session)}


@streaming_router.put("/platforms/{platform_name}", response_model=dict[str, PlatformStatusResponse])
async def upsert_platform(
    platform_name: str,
    payload: PlatformUpsertRequest,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await StreamingService.upsert_platform(platform_name, payload, user, session)}


@streaming_router.delete("/platforms/{platform_name}", status_code=204)
async def delete_platform(
    platform_name: str,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await StreamingService.delete_platform(platform_name, user, session)
    return None


@streaming_router.post("/platforms/{platform_name}/test", response_model=dict[str, PlatformTestResponse])
async def test_platform(
    platform_name: str,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
    dispatcher: NotificationDispatcher = Depends(get_notification_dispatcher),
):
    await RequestRateLimiter.enforce_user("platform_test", user, max_requests=10)
    return {"data": await StreamingService.test_platform(platform_name, user, dispatcher, session)}


@course_streaming_router.get(
    "/{course_id}/streaming-preferences",
    response_model=dict[str, list[CourseStreamingPreferenceItem]],
)
async def list_course_streaming_preferences(
    course_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await StreamingService.list_course_preferences(course_id, user, session)}


@course_streaming_router.put(
    "/{course_id}/streaming-preferences",
    response_model=dict[str, CourseStreamingPreferenceItem],
)
async def update_course_streaming_preference(
    course_id: int,
    payload: CourseStreamingPreferenceUpdate,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await StreamingService.update_course_preference(course_id, payload, user, session)}


@course_streaming_router.post(
    "/{course_id}/cr-broadcast",
    response_model=dict[str, CRBroadcastResponse],
)
async def broadcast_cr_notice(
    course_id: int,
    payload: CRBroadcastRequest,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
    dispatcher: NotificationDispatcher = Depends(get_notification_dispatcher),
):
    return {
        "data": await StreamingService.broadcast_cr_notice(
            course_id,
            payload,
            user,
            session,
            dispatcher,
        )
    }
