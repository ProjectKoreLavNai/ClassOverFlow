from __future__ import annotations

import asyncio
import logging

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_background
from app.db.connection import AsyncSessionLocal
from app.repositories.announcement_comment_repository import AnnouncementCommentRepository
from app.repositories.announcement_repository import AnnouncementRepository
from app.repositories.in_memory_store import InMemoryStore
from app.repositories.streaming_repository import StreamingRepository
from app.schemas.announcement import AnnouncementCreate, AnnouncementUpdate
from app.services.course_service import CourseService
from app.services.streaming.payload_factory import StreamingEvent
from app.services.streaming.service import StreamingService

logger = logging.getLogger(__name__)


class AnnouncementService:
    @staticmethod
    async def create_announcement(
        course_id: int,
        payload: AnnouncementCreate,
        author: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        await CourseService.require_course_announcement_author(course_id, author, session)
        if session is not None:
            announcement = await AnnouncementRepository(session).create(
                course_id=course_id,
                author_id=author["user_id"],
                title=payload.title,
                content=payload.content,
            )
            await session.commit()
            spawn_background(
                AnnouncementService._stream_announcement_background(
                    dict(announcement),
                    dict(author),
                )
            )
            return announcement

        announcement_id = max(InMemoryStore.announcements.keys(), default=0) + 1
        author_role = "CR" if author.get("role") == "student" else "TEACHER"
        announcement = {
            "announcement_id": announcement_id,
            "course_id": course_id,
            "title": payload.title,
            "content": payload.content,
            "author_email": author["email"],
            "author_name": author.get("full_name") or author["email"],
            "author_role": author_role,
        }
        InMemoryStore.announcements[announcement_id] = announcement
        await AnnouncementService._stream_announcement(announcement, author, None)
        return announcement

    @staticmethod
    async def _stream_announcement_background(announcement: dict, author: dict) -> None:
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
                await AnnouncementService._stream_announcement(announcement, author, bg_session)
        except Exception as exc:
            logger.warning(
                "Background streaming failed for announcement %s: %s",
                announcement.get("announcement_id"),
                exc,
            )

    @staticmethod
    async def _stream_announcement(
        announcement: dict,
        author: dict,
        session: AsyncSession | None,
    ) -> None:
        try:
            course_id = announcement["course_id"]
            if session is not None:
                course = await StreamingRepository(session).get_course_summary(course_id)
            else:
                course = InMemoryStore.courses.get(course_id)
            course_code = (course or {}).get("course_code") or f"COURSE-{course_id}"
            course_name = (course or {}).get("course_name") or course_code
            event = StreamingEvent(
                course_id=course_id,
                course_code=course_code,
                course_name=course_name,
                event_type="ANNOUNCEMENT",
                reference_id=announcement.get("announcement_id"),
                title=announcement["title"],
                content=announcement["content"],
                author_name=announcement.get("author_name") or author.get("email", "Instructor"),
                triggered_by_user=author.get("user_id"),
            )
            await StreamingService.stream_course_event(event, author=author, session=session)
        except Exception as exc:
            logger.warning("Failed to stream announcement %s: %s", announcement.get("announcement_id"), exc)

    @staticmethod
    async def list_announcements(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
        *,
        limit: int | None = None,
        offset: int = 0,
        include_comments: bool = False,
    ) -> list[dict]:
        items, _ = await AnnouncementService.list_announcements_page(
            course_id,
            user,
            session,
            limit=limit,
            offset=offset,
            include_comments=include_comments,
        )
        return items

    @staticmethod
    async def list_announcements_page(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
        *,
        limit: int | None = None,
        offset: int = 0,
        include_comments: bool = False,
    ) -> tuple[list[dict], bool]:
        AnnouncementService._require_non_admin_access(user)
        await CourseService.require_course_access(course_id, user, session)
        if session is not None:
            fetch_limit = (limit + 1) if limit is not None else None
            rows = await AnnouncementRepository(session).list_for_course(
                course_id,
                limit=fetch_limit,
                offset=offset,
            )
            has_more = False
            if limit is not None and len(rows) > limit:
                has_more = True
                rows = rows[:limit]
            if include_comments and rows:
                ids = [int(item["announcement_id"]) for item in rows]
                comments_map = await AnnouncementCommentRepository(session).list_for_announcements(ids)
                for item in rows:
                    item["comments"] = comments_map.get(int(item["announcement_id"]), [])
            elif include_comments:
                for item in rows:
                    item["comments"] = []
            return rows, has_more

        entries = [
            dict(entry)
            for entry in InMemoryStore.announcements.values()
            if entry["course_id"] == course_id
        ]
        entries.sort(key=lambda item: item["announcement_id"], reverse=True)
        has_more = False
        if limit is not None:
            sliced = entries[offset : offset + limit + 1]
            has_more = len(sliced) > limit
            entries = sliced[:limit]
        elif offset:
            entries = entries[offset:]
        if include_comments:
            for item in entries:
                aid = item["announcement_id"]
                item["comments"] = [
                    {
                        **comment,
                        "author_name": InMemoryStore.users.get(comment["user_email"], {}).get(
                            "full_name",
                            comment["user_email"].split("@")[0],
                        ),
                        "author_email": comment["user_email"],
                        "author_role": InMemoryStore.users.get(comment["user_email"], {}).get(
                            "role",
                            "student",
                        ),
                    }
                    for comment in InMemoryStore.announcement_comments.values()
                    if comment["announcement_id"] == aid
                ]
        return entries, has_more

    @staticmethod
    async def get_announcement(
        announcement_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        AnnouncementService._require_non_admin_access(user)
        if session is not None:
            announcement = await AnnouncementRepository(session).get_by_id(announcement_id)
            if announcement is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found")
            await CourseService.require_course_access(announcement["course_id"], user, session)
            return announcement
        announcement = AnnouncementService._get_announcement(announcement_id)
        await CourseService.require_course_access(announcement["course_id"], user)
        return announcement

    @staticmethod
    def _require_non_admin_access(user: dict) -> None:
        if user["role"] == "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admins cannot access announcements",
            )

    @staticmethod
    async def update_announcement(
        announcement_id: int,
        payload: AnnouncementUpdate,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        updated = payload.model_dump(exclude_unset=True)
        if session is not None:
            announcement = await AnnouncementRepository(session).get_by_id(announcement_id)
            if announcement is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found")
            await CourseService.require_course_owner(announcement["course_id"], user, session)
            result = await AnnouncementRepository(session).update(announcement_id, updated)
            if result is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found")
            await session.commit()
            return result

        announcement = AnnouncementService._get_announcement(announcement_id)
        await CourseService.require_course_owner(announcement["course_id"], user)
        announcement.update(updated)
        return announcement

    @staticmethod
    async def delete_announcement(
        announcement_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> None:
        if session is not None:
            announcement = await AnnouncementRepository(session).get_by_id(announcement_id)
            if announcement is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found")
            await CourseService.require_course_owner(announcement["course_id"], user, session)
            await AnnouncementRepository(session).delete(announcement_id)
            await session.commit()
            return
        announcement = AnnouncementService._get_announcement(announcement_id)
        await CourseService.require_course_owner(announcement["course_id"], user)
        del InMemoryStore.announcements[announcement_id]

    @staticmethod
    def _get_announcement(announcement_id: int) -> dict:
        announcement = InMemoryStore.announcements.get(announcement_id)
        if announcement is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found")
        return announcement
