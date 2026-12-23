from __future__ import annotations

import asyncio
import hmac
import json
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_background
from app.config import settings
from app.db.connection import AsyncSessionLocal
from app.repositories.announcement_repository import AnnouncementRepository
from app.repositories.in_memory_store import InMemoryStore
from app.repositories.streaming_repository import StreamingRepository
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
from app.services.course_service import CourseService
from app.services.streaming.adapters import NotificationAdapter, build_default_adapters
from app.services.streaming.circuit_breaker import CircuitBreaker
from app.services.streaming.payload_factory import StreamingEvent, get_payload_factory
from app.services.streaming.security import (
    create_telegram_link_challenge,
    decrypt_destination,
    encrypt_destination,
    mask_destination,
    split_discord_destination,
    validate_platform_destination,
    verify_telegram_link_token,
)
from app.services.streaming.whatsapp_webhook import find_number_for_code

logger = logging.getLogger(__name__)

PLATFORM_CATALOG: list[dict] = [
    {"platform_name": "DISCORD", "label": "Discord", "supported": True},
    {"platform_name": "TELEGRAM", "label": "Telegram", "supported": True},
    {"platform_name": "EMAIL", "label": "Email", "supported": True},
    # Hidden until every WhatsApp credential is set in .env.
    {
        "platform_name": "WHATSAPP",
        "label": "WhatsApp",
        "supported": settings.whatsapp_configured,
    },
]
_PLATFORM_META = {item["platform_name"]: item for item in PLATFORM_CATALOG}
# Assignments, quizzes and polls stay off email to save the daily email allowance.
_EMAIL_EVENT_TYPES = {"ANNOUNCEMENT", "DEADLINE_ALERT", "SCHEDULE_UPDATE"}

# In-memory fallback stores when STORAGE_BACKEND=memory
_MEMORY_USER_PLATFORMS: dict[tuple[int, str], dict] = {}
_MEMORY_COURSE_PREFS: dict[tuple[int, int, str], bool] = {}


@dataclass(frozen=True)
class DispatchTarget:
    notification_id: int | None
    platform_name: str
    destination_url: str


class NotificationDispatcher:
    """Handles async delivery with Circuit Breaker and 3-second retry queue."""

    def __init__(
        self,
        adapters: dict[str, NotificationAdapter] | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        retry_delay_seconds: float | None = None,
        max_retries: int | None = None,
    ):
        self.adapters = adapters or build_default_adapters()
        self.circuit_breaker = circuit_breaker or CircuitBreaker(
            failure_threshold=settings.streaming_circuit_failure_threshold,
            cooldown_seconds=settings.streaming_circuit_cooldown_seconds,
        )
        self.retry_delay_seconds = (
            settings.streaming_retry_delay_seconds
            if retry_delay_seconds is None
            else retry_delay_seconds
        )
        self.max_retries = settings.streaming_max_retries if max_retries is None else max_retries

    async def dispatch_single(
        self,
        target: DispatchTarget,
        payload: dict,
        *,
        rls_user_id: int | None = None,
        rls_user_role: str | None = None,
        final_statuses: list[dict] | None = None,
    ) -> bool:
        async def finish(new_status: str, retry_count: int) -> None:
            # Inside dispatch_many, final statuses are collected and written in one batch.
            if final_statuses is not None:
                if target.notification_id is not None:
                    final_statuses.append(
                        {
                            "notification_id": target.notification_id,
                            "status": new_status,
                            "retry_count": retry_count,
                        }
                    )
                return
            await self._persist_status(
                target.notification_id, new_status, retry_count, None, rls_user_id, rls_user_role
            )

        adapter = self.adapters.get(target.platform_name.upper())
        if adapter is None:
            await finish("FAILED", 0)
            return False

        for attempt in range(self.max_retries + 1):
            if not self.circuit_breaker.allow_request(target.platform_name):
                logger.warning("Circuit OPEN for %s; queuing retry", target.platform_name)
                if attempt < self.max_retries:
                    next_retry = datetime.now(timezone.utc) + timedelta(seconds=self.retry_delay_seconds)
                    await self._persist_status(
                        target.notification_id, "RETRYING", attempt + 1, next_retry, rls_user_id, rls_user_role
                    )
                    await asyncio.sleep(self.retry_delay_seconds)
                    continue
                await finish("FAILED", attempt)
                return False

            result = await adapter.send(target.destination_url, payload)
            if result.success:
                self.circuit_breaker.record_success(target.platform_name)
                await finish("SENT", attempt)
                return True

            # A refused recipient (blocked bot, deleted channel) is not an outage, so it must not
            # stop delivery to the rest of the class.
            if result.retryable:
                self.circuit_breaker.record_failure(target.platform_name)
            if not result.retryable or attempt >= self.max_retries:
                logger.warning(
                    "Notification %s to %s failed permanently: %s",
                    target.notification_id,
                    target.platform_name,
                    result.error,
                )
                await finish("FAILED", attempt)
                return False

            next_retry = datetime.now(timezone.utc) + timedelta(seconds=self.retry_delay_seconds)
            await self._persist_status(
                target.notification_id, "RETRYING", attempt + 1, next_retry, rls_user_id, rls_user_role
            )
            await asyncio.sleep(self.retry_delay_seconds)

        return False

    async def dispatch_many(
        self,
        targets: list[DispatchTarget],
        payloads_by_platform: dict[str, dict],
        *,
        rls_user_id: int | None = None,
        rls_user_role: str | None = None,
    ) -> None:
        final_statuses: list[dict] = []
        # Sent on behalf of several queue rows: (row, every destination that must succeed).
        shared: list[tuple[DispatchTarget, list[str]]] = []
        emails = [target for target in targets if target.platform_name == "EMAIL"]
        discord = [target for target in targets if target.platform_name == "DISCORD"]
        targets = [target for target in targets if target.platform_name not in {"EMAIL", "DISCORD"}]
        if discord:
            shared += [(t, list(split_discord_destination(t.destination_url).values())) for t in discord]
            # A server channel linked by several students still gets each alert once.
            chats = dict.fromkeys(chat for _, row_chats in shared for chat in row_chats)
            targets += [DispatchTarget(None, "DISCORD", chat) for chat in chats]
        if emails:
            # One request for the whole class keeps clear of the email provider's rate limit.
            addresses = ",".join(target.destination_url for target in emails)
            shared += [(target, [addresses]) for target in emails]
            targets.append(DispatchTarget(None, "EMAIL", addresses))
        targets = [target for target in targets if target.platform_name in payloads_by_platform]
        tasks = [
            self.dispatch_single(
                target,
                payloads_by_platform[target.platform_name],
                rls_user_id=rls_user_id,
                rls_user_role=rls_user_role,
                final_statuses=final_statuses,
            )
            for target in targets
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        sent = {
            (target.platform_name, target.destination_url)
            for target, result in zip(targets, results)
            if result is True
        }
        final_statuses.extend(
            {
                "notification_id": row.notification_id,
                "status": (
                    "SENT"
                    if destinations and all((row.platform_name, item) in sent for item in destinations)
                    else "FAILED"
                ),
                "retry_count": 0,
            }
            for row, destinations in shared
            if row.notification_id is not None
        )
        # Previously every recipient opened its own database session to record "SENT", so a
        # course with 60 subscribers grabbed up to 60 pooled connections at once (pool max is
        # 20) and other users' requests queued behind them. Now: one session, one statement.
        await self._persist_statuses_bulk(final_statuses, rls_user_id, rls_user_role)

    @staticmethod
    async def _persist_statuses_bulk(
        updates: list[dict],
        rls_user_id: int | None,
        rls_user_role: str | None,
    ) -> None:
        if not updates or settings.storage_backend != "database":
            return
        try:
            async with AsyncSessionLocal() as bg_session:
                if rls_user_id is not None and rls_user_role:
                    await bg_session.execute(
                        text(
                            "SELECT set_config('app.current_user_id', :uid, true), "
                            "set_config('app.current_user_role', :role, true)"
                        ),
                        {"uid": str(rls_user_id), "role": rls_user_role.upper()},
                    )
                await StreamingRepository(bg_session).update_notification_statuses_bulk(updates)
                await bg_session.commit()
        except Exception as exc:
            logger.warning("Failed to update %s notification_queue statuses: %s", len(updates), exc)

    @staticmethod
    async def _persist_status(
        notification_id: int | None,
        new_status: str,
        retry_count: int,
        next_retry_at: datetime | None,
        rls_user_id: int | None,
        rls_user_role: str | None,
    ) -> None:
        if notification_id is None or settings.storage_backend != "database":
            return
        try:
            async with AsyncSessionLocal() as bg_session:
                if rls_user_id is not None and rls_user_role:
                    await bg_session.execute(
                        text(
                            "SELECT set_config('app.current_user_id', :uid, true), "
                            "set_config('app.current_user_role', :role, true)"
                        ),
                        {"uid": str(rls_user_id), "role": rls_user_role.upper()},
                    )
                await StreamingRepository(bg_session).update_notification_status(
                    notification_id=notification_id,
                    status=new_status,
                    retry_count=retry_count,
                    next_retry_at=next_retry_at,
                )
                await bg_session.commit()
        except Exception as exc:
            logger.warning("Failed to update notification_queue status for %s: %s", notification_id, exc)


_default_dispatcher = NotificationDispatcher()


def get_notification_dispatcher() -> NotificationDispatcher:
    """Dependency Injection provider for NotificationDispatcher."""
    return _default_dispatcher


class StreamingService:
    @staticmethod
    def _require_student_or_cr(user: dict) -> int:
        if user.get("role") != "student":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only students and CRs can configure personal streaming platforms",
            )
        user_id = user.get("user_id")
        if not isinstance(user_id, int) or user_id < 1:
            user_id = 1
        return user_id

    @staticmethod
    def _validate_platform_name(
        platform_name: str, *, require_active: bool = False, allow_email: bool = False
    ) -> str:
        """Email uses the account's own address, so it is not a platform students connect."""
        upper = platform_name.strip().upper()
        meta = _PLATFORM_META.get(upper)
        if meta is None or (upper == "EMAIL" and not allow_email):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Unknown platform '{platform_name}'",
            )
        if require_active and not meta["supported"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{meta['label']} streaming is not available on this server.",
            )
        return upper

    @staticmethod
    async def list_platforms(user: dict, session: AsyncSession | None = None) -> list[PlatformStatusResponse]:
        student_id = StreamingService._require_student_or_cr(user)
        if session is not None:
            rows = await StreamingRepository(session).list_user_platforms(student_id)
        else:
            rows = [
                row
                for (sid, _), row in _MEMORY_USER_PLATFORMS.items()
                if sid == student_id
            ]
        by_name = {row["platform_name"].upper(): row for row in rows}

        results: list[PlatformStatusResponse] = []
        for meta in PLATFORM_CATALOG:
            if meta["platform_name"] == "EMAIL":
                continue
            row = by_name.get(meta["platform_name"])
            results.append(
                PlatformStatusResponse(
                    platform_name=meta["platform_name"],
                    label=meta["label"],
                    supported=meta["supported"],
                    is_configured=row is not None,
                    is_enabled=bool(row["is_enabled"]) if row else False,
                    masked_destination=(
                        mask_destination(meta["platform_name"], row["destination_id"])
                        if row is not None
                        else None
                    ),
                    updated_at=row.get("created_at") if row else None,
                )
            )
        return results

    @staticmethod
    async def upsert_platform(
        platform_name: str,
        payload: PlatformUpsertRequest,
        user: dict,
        session: AsyncSession | None = None,
        *,
        ownership_verified: bool = False,
    ) -> PlatformStatusResponse:
        student_id = StreamingService._require_student_or_cr(user)
        upper = StreamingService._validate_platform_name(platform_name, require_active=True)
        if (
            upper in {"WHATSAPP", "DISCORD"}
            and payload.destination_id is not None
            and not ownership_verified
        ):
            # Otherwise a student could sign someone else up for alerts.
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Use Connect WhatsApp to link your number."
                    if upper == "WHATSAPP"
                    else "Connect Discord with the code the bot sends."
                ),
            )

        existing = (
            await StreamingRepository(session).get_user_platform(student_id, upper)
            if session is not None
            else _MEMORY_USER_PLATFORMS.get((student_id, upper))
        )

        if payload.destination_id is not None:
            validated = validate_platform_destination(upper, payload.destination_id)
            encrypted = encrypt_destination(validated)
        elif existing is not None:
            encrypted = existing["destination_id"]
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="destination_id is required when connecting a platform for the first time",
            )

        if session is not None:
            saved = await StreamingRepository(session).upsert_user_platform(
                student_id=student_id,
                platform_name=upper,
                destination_id=encrypted,
                is_enabled=payload.is_enabled,
            )
            await session.commit()
        else:
            saved = {
                "platform_id": 1,
                "student_id": student_id,
                "platform_name": upper,
                "destination_id": encrypted,
                "is_enabled": payload.is_enabled,
                "created_at": datetime.now(timezone.utc),
            }
            _MEMORY_USER_PLATFORMS[(student_id, upper)] = saved

        meta = _PLATFORM_META[upper]
        return PlatformStatusResponse(
            platform_name=upper,
            label=meta["label"],
            supported=meta["supported"],
            is_configured=True,
            is_enabled=bool(saved["is_enabled"]),
            masked_destination=mask_destination(upper, saved["destination_id"]),
            updated_at=saved.get("created_at"),
        )

    @staticmethod
    async def delete_platform(
        platform_name: str,
        user: dict,
        session: AsyncSession | None = None,
    ) -> None:
        student_id = StreamingService._require_student_or_cr(user)
        upper = StreamingService._validate_platform_name(platform_name, require_active=True)
        if session is not None:
            deleted = await StreamingRepository(session).delete_user_platform(student_id, upper)
            if not deleted:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Platform connection not found")
            await session.commit()
            return
        if _MEMORY_USER_PLATFORMS.pop((student_id, upper), None) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Platform connection not found")

    @staticmethod
    async def get_discord_invite(
        user: dict,
        dispatcher: NotificationDispatcher,
    ) -> DiscordInviteResponse:
        StreamingService._require_student_or_cr(user)
        try:
            return DiscordInviteResponse(invite_url=await dispatcher.adapters["DISCORD"].get_invite_url())
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    @staticmethod
    async def create_discord_link(
        payload: DiscordLinkRequest,
        user: dict,
        dispatcher: NotificationDispatcher,
    ) -> DiscordLinkResponse:
        """Send a code to the inbox or server channel; typing it back proves the student can read it."""
        student_id = StreamingService._require_student_or_cr(user)
        adapter = dispatcher.adapters["DISCORD"]
        try:
            chat_id = payload.channel or await adapter.open_direct_message(payload.user_id)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        code = secrets.token_hex(4)
        result = await adapter.send(
            chat_id,
            {
                "content": (
                    f"ClassOverFlow code: **{code}**. Enter it on your profile page to get "
                    "class alerts here. If you did not ask for this, ignore this message."
                )
            },
        )
        if not result.success:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=result.error or "Could not send the Discord message",
            )
        _, verification_token = create_telegram_link_challenge(
            student_id, f"{'server' if payload.channel else 'inbox'}:{chat_id}:{code}"
        )
        return DiscordLinkResponse(
            verification_token=verification_token,
            expires_in_seconds=max(60, settings.telegram_link_ttl_seconds),
            detail=(
                "The bot posted a code in that channel. Enter it below."
                if payload.channel
                else "We sent a code to your Discord messages. Enter it below."
            ),
        )

    @staticmethod
    async def verify_discord_link(
        payload: DiscordVerifyRequest,
        user: dict,
        session: AsyncSession | None = None,
    ) -> PlatformStatusResponse:
        student_id = StreamingService._require_student_or_cr(user)
        expected = verify_telegram_link_token(student_id, payload.verification_token, "Discord")
        target, _, rest = expected.partition(":")
        chat_id, _, code = rest.partition(":")
        if not code or not hmac.compare_digest(payload.code.strip().lower().encode(), code.encode()):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="That code is not right. Copy it from the bot's message.",
            )
        row = (
            await StreamingRepository(session).get_user_platform(student_id, "DISCORD")
            if session is not None
            else _MEMORY_USER_PLATFORMS.get((student_id, "DISCORD"))
        )
        try:
            chats = split_discord_destination(decrypt_destination(row["destination_id"])) if row else {}
        except ValueError:
            chats = {}
        # Linking one side keeps the other, so a student can have both.
        chats[target] = chat_id
        destination = chats.get("inbox", "") + (f",{chats['server']}" if "server" in chats else "")
        return await StreamingService.upsert_platform(
            "DISCORD",
            PlatformUpsertRequest(destination_id=destination, is_enabled=True),
            user,
            session,
            ownership_verified=True,
        )

    @staticmethod
    async def create_telegram_link(
        user: dict,
        dispatcher: NotificationDispatcher,
    ) -> TelegramLinkResponse:
        student_id = StreamingService._require_student_or_cr(user)
        adapter = dispatcher.adapters.get("TELEGRAM")
        if adapter is None or not hasattr(adapter, "get_bot_username"):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Telegram bot adapter is unavailable.",
            )
        try:
            bot_username = await adapter.get_bot_username()
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

        link_code, verification_token = create_telegram_link_challenge(student_id)
        deep_link_url = f"https://t.me/{bot_username}?start={link_code}"
        return TelegramLinkResponse(
            bot_username=bot_username,
            deep_link_url=deep_link_url,
            link_code=link_code,
            verification_token=verification_token,
            expires_in_seconds=max(60, settings.telegram_link_ttl_seconds),
            detail=f"Open @{bot_username} in Telegram, press Start, then click Verify connection.",
        )

    @staticmethod
    async def verify_telegram_link(
        payload: TelegramVerifyRequest,
        user: dict,
        dispatcher: NotificationDispatcher,
        session: AsyncSession | None = None,
    ) -> PlatformStatusResponse:
        student_id = StreamingService._require_student_or_cr(user)
        link_code = verify_telegram_link_token(student_id, payload.verification_token)
        adapter = dispatcher.adapters.get("TELEGRAM")
        if adapter is None or not hasattr(adapter, "find_chat_id_for_start_code"):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Telegram bot adapter is unavailable.",
            )
        try:
            chat_id = await adapter.find_chat_id_for_start_code(link_code)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

        if not chat_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    "We didn't see your /start message yet. Open the Telegram bot link, "
                    "tap Start, and click Verify connection again."
                ),
            )

        status_resp = await StreamingService.upsert_platform(
            "TELEGRAM",
            PlatformUpsertRequest(destination_id=chat_id, is_enabled=True),
            user,
            session,
        )

        welcome_event = StreamingEvent(
            course_id=0,
            course_code="LINKED",
            course_name="Telegram Streaming",
            event_type="TEST_PING",
            reference_id=None,
            title="ClassOverFlow Telegram Streaming Connected!",
            content="You will now receive course announcements, published assignments, and MCQ quizzes here.",
            author_name=user.get("email", "Student"),
        )
        welcome_payload = get_payload_factory("TELEGRAM").build_payload(welcome_event)
        await adapter.send(chat_id, welcome_payload)
        return status_resp

    @staticmethod
    async def create_whatsapp_link(
        user: dict,
        dispatcher: NotificationDispatcher,
    ) -> WhatsAppLinkResponse:
        student_id = StreamingService._require_student_or_cr(user)
        StreamingService._validate_platform_name("WHATSAPP", require_active=True)
        try:
            number = await dispatcher.adapters["WHATSAPP"].get_business_number()
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
        link_code, verification_token = create_telegram_link_challenge(student_id)
        message = quote(f"Link my ClassOverFlow account: {link_code}")
        return WhatsAppLinkResponse(
            deep_link_url=f"https://wa.me/{number}?text={message}",
            verification_token=verification_token,
            expires_in_seconds=max(60, settings.telegram_link_ttl_seconds),
            detail="Open WhatsApp, send the prepared message, then click Verify connection.",
        )

    @staticmethod
    async def verify_whatsapp_link(
        payload: WhatsAppVerifyRequest,
        user: dict,
        session: AsyncSession | None = None,
    ) -> PlatformStatusResponse:
        student_id = StreamingService._require_student_or_cr(user)
        link_code = verify_telegram_link_token(student_id, payload.verification_token, "WhatsApp")
        number = find_number_for_code(link_code)
        if number is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    "We haven't received your WhatsApp message yet. Send the prepared message, "
                    "wait a few seconds, and click Verify connection again."
                ),
            )
        return await StreamingService.upsert_platform(
            "WHATSAPP",
            PlatformUpsertRequest(destination_id=number, is_enabled=True),
            user,
            session,
            ownership_verified=True,
        )

    @staticmethod
    async def test_platform(
        platform_name: str,
        user: dict,
        dispatcher: NotificationDispatcher,
        session: AsyncSession | None = None,
    ) -> PlatformTestResponse:
        student_id = StreamingService._require_student_or_cr(user)
        upper = StreamingService._validate_platform_name(platform_name, require_active=True)

        row = (
            await StreamingRepository(session).get_user_platform(student_id, upper)
            if session is not None
            else _MEMORY_USER_PLATFORMS.get((student_id, upper))
        )
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"{upper} is not connected yet. Connect it first.",
            )

        meta = _PLATFORM_META[upper]
        plaintext_url = decrypt_destination(row["destination_id"])
        event = StreamingEvent(
            course_id=0,
            course_code="TEST",
            course_name="Connection Verification",
            event_type="TEST_PING",
            reference_id=None,
            title=f"ClassOverFlow {meta['label']} Streaming Connected!",
            content="You will now receive course announcements, published assignments, and MCQ quizzes here.",
            author_name=user.get("email", "Student"),
        )
        payload = get_payload_factory(upper).build_payload(event)
        adapter = dispatcher.adapters.get(upper)
        if adapter is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported platform")
        destinations = (
            list(split_discord_destination(plaintext_url).values()) if upper == "DISCORD" else [plaintext_url]
        )
        if not destinations:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Discord webhooks are no longer used. Connect Discord again.",
            )
        for destination in destinations:
            result = await adapter.send(destination, payload)
            if not result.success:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=result.error or "Failed to deliver test message",
                )
        return PlatformTestResponse(
            platform_name=upper,
            delivered=True,
            detail=f"Test notification delivered to your {meta['label']}.",
        )

    @staticmethod
    async def list_course_preferences(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> list[CourseStreamingPreferenceItem]:
        student_id = StreamingService._require_student_or_cr(user)
        await CourseService.require_course_access(course_id, user, session)

        if session is not None:
            repo = StreamingRepository(session)
            platforms = await repo.list_user_platforms(student_id)
            prefs = await repo.list_course_preferences(course_id, student_id)
        else:
            platforms = [row for (sid, _), row in _MEMORY_USER_PLATFORMS.items() if sid == student_id]
            prefs = [
                {"platform_name": pname, "is_enabled": enabled}
                for (cid, sid, pname), enabled in _MEMORY_COURSE_PREFS.items()
                if cid == course_id and sid == student_id
            ]

        connected_map = {p["platform_name"].upper(): bool(p["is_enabled"]) for p in platforms}
        pref_map = {p["platform_name"].upper(): bool(p["is_enabled"]) for p in prefs}

        return [
            CourseStreamingPreferenceItem(
                platform_name=meta["platform_name"],
                label=meta["label"],
                supported=meta["supported"],
                is_connected=meta["platform_name"] == "EMAIL"
                or connected_map.get(meta["platform_name"], False),
                is_enabled=pref_map.get(meta["platform_name"], False),
            )
            for meta in PLATFORM_CATALOG
        ]

    @staticmethod
    async def update_course_preference(
        course_id: int,
        payload: CourseStreamingPreferenceUpdate,
        user: dict,
        session: AsyncSession | None = None,
    ) -> CourseStreamingPreferenceItem:
        student_id = StreamingService._require_student_or_cr(user)
        await CourseService.require_course_access(
            course_id, user, session, for_write=True
        )
        upper = StreamingService._validate_platform_name(
            payload.platform_name, require_active=True, allow_email=True
        )

        if session is not None:
            repo = StreamingRepository(session)
            if upper == "EMAIL" and payload.is_enabled:
                await repo.upsert_user_platform(
                    student_id=student_id,
                    platform_name=upper,
                    destination_id=user["email"],
                    is_enabled=True,
                )
            platform_row = await repo.get_user_platform(student_id, upper)
            if payload.is_enabled and (platform_row is None or not platform_row["is_enabled"]):
                label = _PLATFORM_META[upper]["label"]
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Connect and enable {label} in your Profile before enabling it for a course.",
                )
            await repo.upsert_course_preference(
                course_id=course_id,
                student_id=student_id,
                platform_name=upper,
                is_enabled=payload.is_enabled,
            )
            await session.commit()
            is_connected = platform_row is not None and bool(platform_row["is_enabled"])
        else:
            if upper == "EMAIL" and payload.is_enabled:
                _MEMORY_USER_PLATFORMS[(student_id, upper)] = {
                    "platform_name": upper,
                    "destination_id": user["email"],
                    "is_enabled": True,
                }
            platform_row = _MEMORY_USER_PLATFORMS.get((student_id, upper))
            if payload.is_enabled and (platform_row is None or not platform_row["is_enabled"]):
                label = _PLATFORM_META[upper]["label"]
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Connect and enable {label} in your Profile before enabling it for a course.",
                )
            _MEMORY_COURSE_PREFS[(course_id, student_id, upper)] = payload.is_enabled
            is_connected = platform_row is not None and bool(platform_row["is_enabled"])

        meta = _PLATFORM_META[upper]
        return CourseStreamingPreferenceItem(
            platform_name=upper,
            label=meta["label"],
            supported=meta["supported"],
            is_connected=upper == "EMAIL" or is_connected,
            is_enabled=payload.is_enabled,
        )

    @staticmethod
    async def broadcast_cr_notice(
        course_id: int,
        payload: CRBroadcastRequest,
        user: dict,
        session: AsyncSession | None = None,
        dispatcher: NotificationDispatcher | None = None,
    ) -> CRBroadcastResponse:
        course = await CourseService.require_course_access(
            course_id, user, session, for_write=True
        )
        if session is not None:
            is_cr = await StreamingRepository(session).is_course_cr(course_id, int(user["user_id"]))
            if not is_cr:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You must be appointed CR for this course to broadcast notices",
                )
        elif InMemoryStore.course_representatives.get(course_id) != user.get("email"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You must be appointed CR for this course to broadcast notices")

        course_code = course.get("course_code") or f"COURSE-{course_id}"
        course_name = course.get("course_name") or course_code
        author_label = user.get("full_name") or user.get("email") or "Class Representative"

        announcement_id: int | None = None
        if session is not None:
            announcement = await AnnouncementRepository(session).create(
                course_id=course_id,
                author_id=int(user["user_id"]),
                title=payload.title,
                content=payload.message,
            )
            announcement_id = announcement.get("announcement_id")
            await session.commit()
            user_id = user.get("user_id")
            role = user.get("role")
            if isinstance(user_id, int) and role:
                await session.execute(
                    text(
                        "SELECT set_config('app.current_user_id', :uid, true), "
                        "set_config('app.current_user_role', :role, true)"
                    ),
                    {"uid": str(user_id), "role": str(role).upper()},
                )
        else:
            announcement_id = max(InMemoryStore.announcements.keys(), default=0) + 1
            InMemoryStore.announcements[announcement_id] = {
                "announcement_id": announcement_id,
                "course_id": course_id,
                "title": payload.title,
                "content": payload.message,
                "author_email": user.get("email"),
                "author_name": author_label,
                "author_role": "CR",
            }

        event = StreamingEvent(
            course_id=course_id,
            course_code=course_code,
            course_name=course_name,
            event_type=payload.notice_type,
            reference_id=announcement_id,
            title=payload.title,
            content=payload.message,
            author_name=f"{author_label} (CR)",
            triggered_by_user=user.get("user_id"),
        )
        streaming_failed = False
        try:
            queued_targets, platforms = await StreamingService._stream_course_event_with_summary(
                event,
                author=user,
                session=session,
                dispatcher=dispatcher,
            )
        except Exception as exc:
            logger.warning("Failed to broadcast CR notice for course %s: %s", course_id, exc)
            queued_targets, platforms = 0, []
            streaming_failed = True

        if streaming_failed:
            detail = (
                f"Posted to the {course_code} Stream. "
                "External streaming is currently unavailable; "
                f"no notifications were queued for {course_code}."
            )
        elif queued_targets > 0:
            labels = [_PLATFORM_META.get(p, {}).get("label", p.title()) for p in platforms]
            channel_text = " and ".join(labels) if len(labels) <= 2 else ", ".join(labels)
            target_word = "stream" if queued_targets == 1 else "streams"
            detail = (
                f"Posted to the {course_code} Stream and queued for "
                f"{queued_targets} student {target_word} via {channel_text}."
            )
        else:
            detail = (
                f"Posted to the {course_code} Stream. "
                "No enrolled students currently have stream alerts enabled "
                f"for {course_code}."
            )

        return CRBroadcastResponse(
            course_id=course_id,
            course_code=course_code,
            notice_type=payload.notice_type,
            announcement_id=announcement_id,
            queued_targets=queued_targets,
            platforms=platforms,
            detail=detail,
        )

    @staticmethod
    async def stream_course_event(
        event: StreamingEvent,
        *,
        author: dict,
        session: AsyncSession | None = None,
        dispatcher: NotificationDispatcher | None = None,
        student_ids: set[int] | None = None,
    ) -> int:
        """Enqueue and asynchronously dispatch an announcement, assignment, quiz, or CR notice event.

        ``student_ids`` limits delivery to those students; None reaches the whole course.
        """
        count, _ = await StreamingService._stream_course_event_with_summary(
            event,
            author=author,
            session=session,
            dispatcher=dispatcher,
            student_ids=student_ids,
        )
        return count

    @staticmethod
    async def _stream_course_event_with_summary(
        event: StreamingEvent,
        *,
        author: dict,
        session: AsyncSession | None = None,
        dispatcher: NotificationDispatcher | None = None,
        student_ids: set[int] | None = None,
    ) -> tuple[int, list[str]]:
        active_dispatcher = dispatcher or get_notification_dispatcher()
        targets: list[DispatchTarget] = []
        payloads_by_platform: dict[str, dict] = {}
        active_platforms: list[str] = []

        if session is not None:
            repo = StreamingRepository(session)
            raw_targets = await repo.list_course_streaming_targets(event.course_id)
            pending: list[tuple[str, str, str]] = []  # (platform, encrypted destination, plaintext)
            for row in raw_targets:
                if student_ids is not None and row["student_id"] not in student_ids:
                    continue
                pname = row["platform_name"].upper()
                if not _PLATFORM_META.get(pname, {}).get("supported"):
                    continue
                if pname == "EMAIL" and event.event_type not in _EMAIL_EVENT_TYPES:
                    continue
                try:
                    plaintext_url = decrypt_destination(row["destination_id"])
                except ValueError:
                    continue

                if pname not in payloads_by_platform:
                    payloads_by_platform[pname] = get_payload_factory(pname).build_payload(event)
                if pname not in active_platforms:
                    active_platforms.append(pname)
                pending.append((pname, row["destination_id"], plaintext_url))

            # One multi-row INSERT for every recipient (was a SAVEPOINT + INSERT per student,
            # i.e. ~3 database round trips per recipient while the CR waited).
            notification_ids: dict[str, int] = {}
            if pending:
                serialized = {pname: json.dumps(payload) for pname, payload in payloads_by_platform.items()}
                try:
                    async with session.begin_nested():
                        notification_ids = await repo.enqueue_notifications_bulk(
                            course_id=event.course_id,
                            triggered_by_user=event.triggered_by_user,
                            event_type=event.event_type,
                            reference_id=event.reference_id,
                            rows=[
                                {
                                    "message_payload": serialized[pname],
                                    "target_platform": pname,
                                    "destination_id": encrypted,
                                }
                                for pname, encrypted, _ in pending
                            ],
                        )
                except IntegrityError as exc:
                    logger.warning(
                        "Could not record %s in notification_queue (apply migration 015_quiz_streaming.sql if needed); dispatching directly: %s",
                        event.event_type,
                        exc,
                    )
            for pname, encrypted, plaintext_url in pending:
                targets.append(
                    DispatchTarget(
                        notification_id=notification_ids.get(encrypted),
                        platform_name=pname,
                        destination_url=plaintext_url,
                    )
                )
            if targets:
                await session.commit()
        else:
            enrolled_ids = {
                InMemoryStore.users[email]["user_id"]
                for course_id, email in InMemoryStore.memberships
                if course_id == event.course_id and email in InMemoryStore.users
            }
            for (cid, sid, pname), pref_enabled in _MEMORY_COURSE_PREFS.items():
                if cid != event.course_id or not pref_enabled or sid not in enrolled_ids:
                    continue
                if not _PLATFORM_META.get(pname, {}).get("supported"):
                    continue
                if student_ids is not None and sid not in student_ids:
                    continue
                if pname == "EMAIL" and event.event_type not in _EMAIL_EVENT_TYPES:
                    continue
                platform_row = _MEMORY_USER_PLATFORMS.get((sid, pname))
                if not platform_row or not platform_row.get("is_enabled"):
                    continue
                if pname not in payloads_by_platform:
                    payloads_by_platform[pname] = get_payload_factory(pname).build_payload(event)
                if pname not in active_platforms:
                    active_platforms.append(pname)
                targets.append(
                    DispatchTarget(
                        notification_id=None,
                        platform_name=pname,
                        destination_url=decrypt_destination(platform_row["destination_id"]),
                    )
                )

        if targets:
            spawn_background(
                active_dispatcher.dispatch_many(
                    targets,
                    payloads_by_platform,
                    rls_user_id=author.get("user_id"),
                    rls_user_role=author.get("role"),
                )
            )
        return len(targets), active_platforms
