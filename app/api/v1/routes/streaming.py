import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.db.database import get_db_with_user_context
from app.schemas.streaming import (
    CourseStreamingPreferenceItem,
    CourseStreamingPreferenceUpdate,
    CRBroadcastRequest,
    CRBroadcastResponse,
    DiscordInviteResponse,
    DiscordLinkRequest,
    DiscordLinkResponse,
    DiscordVerifyRequest,
    PlatformStatusResponse,
    PlatformTestResponse,
    PlatformUpsertRequest,
    TelegramLinkResponse,
    TelegramVerifyRequest,
    WhatsAppLinkResponse,
    WhatsAppVerifyRequest,
)
from app.services.request_rate_limiter import RequestRateLimiter
from app.services.streaming.service import (
    NotificationDispatcher,
    StreamingService,
    get_notification_dispatcher,
)
from app.services.streaming.whatsapp_webhook import (
    is_valid_signature,
    is_valid_subscription,
    record_link_codes,
)

streaming_router = APIRouter(prefix="/api/v1/streaming", tags=["External Streaming"])
course_streaming_router = APIRouter(prefix="/api/v1/courses", tags=["External Streaming"])


@streaming_router.get("/platforms", response_model=dict[str, list[PlatformStatusResponse]])
async def list_platforms(
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await StreamingService.list_platforms(user, session)}


@streaming_router.get("/platforms/DISCORD/invite", response_model=dict[str, DiscordInviteResponse])
async def get_discord_invite(
    user: dict = Depends(get_current_user),
    dispatcher: NotificationDispatcher = Depends(get_notification_dispatcher),
):
    return {"data": await StreamingService.get_discord_invite(user, dispatcher)}


@streaming_router.post("/platforms/DISCORD/link", response_model=dict[str, DiscordLinkResponse])
async def create_discord_link(
    payload: DiscordLinkRequest,
    user: dict = Depends(get_current_user),
    dispatcher: NotificationDispatcher = Depends(get_notification_dispatcher),
):
    await RequestRateLimiter.enforce_user("discord_link", user, max_requests=3)
    # The code goes to whichever account or channel was typed in, so nobody can be flooded with them.
    await RequestRateLimiter.enforce(
        action="discord_link_target",
        principal=payload.user_id or payload.channel,
        max_requests=3,
        window_seconds=600,
    )
    return {"data": await StreamingService.create_discord_link(payload, user, dispatcher)}


@streaming_router.post("/platforms/DISCORD/verify", response_model=dict[str, PlatformStatusResponse])
async def verify_discord_link(
    payload: DiscordVerifyRequest,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await RequestRateLimiter.enforce_user("discord_verify", user, max_requests=10)
    return {"data": await StreamingService.verify_discord_link(payload, user, session)}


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


@streaming_router.post("/platforms/WHATSAPP/link", response_model=dict[str, WhatsAppLinkResponse])
async def create_whatsapp_link(
    user: dict = Depends(get_current_user),
    dispatcher: NotificationDispatcher = Depends(get_notification_dispatcher),
):
    return {"data": await StreamingService.create_whatsapp_link(user, dispatcher)}


@streaming_router.post("/platforms/WHATSAPP/verify", response_model=dict[str, PlatformStatusResponse])
async def verify_whatsapp_link(
    payload: WhatsAppVerifyRequest,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await StreamingService.verify_whatsapp_link(payload, user, session)}


# Meta calls these two directly, so they check Meta's secrets instead of a user login.
@streaming_router.get("/webhooks/whatsapp", response_class=PlainTextResponse)
async def subscribe_whatsapp_webhook(
    mode: str = Query("", alias="hub.mode"),
    verify_token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge"),
):
    if not is_valid_subscription(mode, verify_token):
        raise HTTPException(status_code=403, detail="Webhook verification failed")
    return challenge


@streaming_router.post("/webhooks/whatsapp")
async def receive_whatsapp_webhook(request: Request):
    body = await request.body()
    if not is_valid_signature(body, request.headers.get("X-Hub-Signature-256", "")):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")
    record_link_codes(json.loads(body))
    return {"status": "ok"}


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
