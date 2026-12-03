from __future__ import annotations

from datetime import datetime
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession


class StreamingRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_user_platforms(self, student_id: int) -> list[dict]:
        result = await self.session.execute(
            text(
                "SELECT platform_id, student_id, platform_name, destination_id, is_enabled, created_at "
                "FROM public.user_platforms "
                "WHERE student_id = :student_id "
                "ORDER BY platform_id ASC"
            ),
            {"student_id": student_id},
        )
        return [dict(row) for row in result.mappings().all()]

    async def get_user_platform(self, student_id: int, platform_name: str) -> dict | None:
        result = await self.session.execute(
            text(
                "SELECT platform_id, student_id, platform_name, destination_id, is_enabled, created_at "
                "FROM public.user_platforms "
                "WHERE student_id = :student_id AND platform_name = :platform_name"
            ),
            {"student_id": student_id, "platform_name": platform_name.upper()},
        )
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    async def upsert_user_platform(
        self,
        *,
        student_id: int,
        platform_name: str,
        destination_id: str,
        is_enabled: bool,
    ) -> dict:
        result = await self.session.execute(
            text(
                "INSERT INTO public.user_platforms (student_id, platform_name, destination_id, is_enabled) "
                "VALUES (:student_id, :platform_name, :destination_id, :is_enabled) "
                "ON CONFLICT (student_id, platform_name) DO UPDATE SET "
                "destination_id = EXCLUDED.destination_id, "
                "is_enabled = EXCLUDED.is_enabled "
                "RETURNING platform_id, student_id, platform_name, destination_id, is_enabled, created_at"
            ),
            {
                "student_id": student_id,
                "platform_name": platform_name.upper(),
                "destination_id": destination_id,
                "is_enabled": is_enabled,
            },
        )
        return dict(result.mappings().one())

    async def delete_user_platform(self, student_id: int, platform_name: str) -> bool:
        result = await self.session.execute(
            text(
                "DELETE FROM public.user_platforms "
                "WHERE student_id = :student_id AND platform_name = :platform_name "
                "RETURNING platform_id"
            ),
            {"student_id": student_id, "platform_name": platform_name.upper()},
        )
        return result.scalar_one_or_none() is not None

    async def list_course_preferences(self, course_id: int, student_id: int) -> list[dict]:
        result = await self.session.execute(
            text(
                "SELECT preference_id, course_id, student_id, platform_name, is_enabled, updated_at "
                "FROM public.course_streaming_preferences "
                "WHERE course_id = :course_id AND student_id = :student_id"
            ),
            {"course_id": course_id, "student_id": student_id},
        )
        return [dict(row) for row in result.mappings().all()]

    async def upsert_course_preference(
        self,
        *,
        course_id: int,
        student_id: int,
        platform_name: str,
        is_enabled: bool,
    ) -> dict:
        result = await self.session.execute(
            text(
                "INSERT INTO public.course_streaming_preferences "
                "(course_id, student_id, platform_name, is_enabled) "
                "VALUES (:course_id, :student_id, :platform_name, :is_enabled) "
                "ON CONFLICT (course_id, student_id, platform_name) DO UPDATE SET "
                "is_enabled = EXCLUDED.is_enabled, "
                "updated_at = NOW() "
                "RETURNING preference_id, course_id, student_id, platform_name, is_enabled, updated_at"
            ),
            {
                "course_id": course_id,
                "student_id": student_id,
                "platform_name": platform_name.upper(),
                "is_enabled": is_enabled,
            },
        )
        return dict(result.mappings().one())

    async def list_course_streaming_targets(self, course_id: int) -> list[dict]:
        """Return enrolled students with an active platform and course preference enabled."""
        try:
            async with self.session.begin_nested():
                result = await self.session.execute(
                    text(
                        "SELECT student_id, platform_name, destination_id "
                        "FROM public.app_list_course_streaming_targets(:course_id)"
                    ),
                    {"course_id": course_id},
                )
                return [dict(row) for row in result.mappings().all()]
        except ProgrammingError:
            pass

        result = await self.session.execute(
            text(
                "SELECT up.student_id, up.platform_name, up.destination_id "
                "FROM public.enrollments e "
                "JOIN public.user_platforms up ON up.student_id = e.student_id "
                "JOIN public.course_streaming_preferences csp "
                "  ON csp.course_id = e.course_id "
                " AND csp.student_id = e.student_id "
                " AND csp.platform_name = up.platform_name "
                "WHERE e.course_id = :course_id "
                "  AND up.is_enabled = TRUE "
                "  AND csp.is_enabled = TRUE"
            ),
            {"course_id": course_id},
        )
        return [dict(row) for row in result.mappings().all()]

    async def is_student_cr(self, student_id: int) -> bool:
        result = await self.session.execute(
            text("SELECT COALESCE(cr_status, FALSE) FROM public.students WHERE student_id = :student_id"),
            {"student_id": student_id},
        )
        return bool(result.scalar_one_or_none())

    async def get_course_summary(self, course_id: int) -> dict | None:
        result = await self.session.execute(
            text(
                "SELECT course_id, course_code, course_name "
                "FROM public.courses WHERE course_id = :course_id"
            ),
            {"course_id": course_id},
        )
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    async def enqueue_notification(
        self,
        *,
        course_id: int,
        triggered_by_user: int | None,
        event_type: str,
        reference_id: int | None,
        message_payload: str,
        target_platform: str,
        destination_id: str,
    ) -> int | None:
        result = await self.session.execute(
            text(
                "INSERT INTO public.notification_queue "
                "(course_id, triggered_by_user, event_type, reference_id, message_payload, "
                "target_platform, destination_id, status) "
                "VALUES (:course_id, :triggered_by_user, :event_type, :reference_id, :message_payload, "
                ":target_platform, :destination_id, 'PENDING') "
                "ON CONFLICT (event_type, reference_id, destination_id) DO NOTHING "
                "RETURNING notification_id"
            ),
            {
                "course_id": course_id,
                "triggered_by_user": triggered_by_user,
                "event_type": event_type,
                "reference_id": reference_id,
                "message_payload": message_payload,
                "target_platform": target_platform.upper(),
                "destination_id": destination_id,
            },
        )
        return result.scalar_one_or_none()

    async def update_notification_status(
        self,
        *,
        notification_id: int,
        status: str,
        retry_count: int,
        next_retry_at: datetime | None,
    ) -> None:
        await self.session.execute(
            text(
                "UPDATE public.notification_queue "
                "SET status = :status, retry_count = :retry_count, next_retry_at = :next_retry_at "
                "WHERE notification_id = :notification_id"
            ),
            {
                "notification_id": notification_id,
                "status": status,
                "retry_count": retry_count,
                "next_retry_at": next_retry_at,
            },
        )
