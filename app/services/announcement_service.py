from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import uuid
from pathlib import Path
from typing import Sequence

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_background
from app.db.connection import AsyncSessionLocal
from app.repositories.announcement_comment_repository import AnnouncementCommentRepository
from app.repositories.announcement_repository import AnnouncementRepository
from app.repositories.in_memory_store import InMemoryStore
from app.repositories.streaming_repository import StreamingRepository
from app.schemas.announcement import AnnouncementCreate, AnnouncementUpdate
from app.services.assignment_service import AssignmentService
from app.services.course_service import CourseService
from app.services.storage import StorageService
from app.services.supabase_storage import ASSIGNMENT_STORAGE_BUCKET
from app.services.streaming.payload_factory import StreamingEvent
from app.services.streaming.service import StreamingService

logger = logging.getLogger(__name__)


class AnnouncementService:
    @staticmethod
    def _require_database(session: AsyncSession | None) -> None:
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Announcement attachments require PostgreSQL storage",
            )

    @staticmethod
    async def _require_attachment_manager(announcement: dict, user: dict, session: AsyncSession) -> None:
        if user["role"] != "teacher":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher access required")
        await CourseService.require_course_owner(announcement["course_id"], user, session)
        if announcement["posted_by"] != user["user_id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the announcement author can manage its attachments",
            )
        if announcement.get("material_id") is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Published material announcements use their material attachments",
            )

    @staticmethod
    async def upload_attachments(
        announcement_id: int,
        files: Sequence[UploadFile],
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        AnnouncementService._require_database(session)
        if not files:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Select at least one file")

        repository = AnnouncementRepository(session)
        staged_files: list[dict] = []
        uploaded_objects: list[dict] = []
        try:
            announcement = await repository.get_by_id(announcement_id, for_update=True)
            if announcement is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found")
            await AnnouncementService._require_attachment_manager(announcement, user, session)
            existing = await repository.list_attachments(announcement_id)
            validated_files = await AssignmentService.validate_assignment_uploads(
                files,
                existing_count=len(existing),
                existing_size=sum(int(item["file_size"]) for item in existing),
            )
            for item in validated_files:
                extension = Path(item["file_name"]).suffix.lower()
                item["object_key"] = (
                    f"announcements/{announcement['course_id']}/{announcement_id}/"
                    f"{uuid.uuid4().hex}{extension}"
                )
                staged_files.append(item)

            await AssignmentService.upload_staged_objects(staged_files, uploaded_objects)
            for item in staged_files:
                inserted = await repository.insert_attachment(
                    announcement_id=announcement_id,
                    course_id=announcement["course_id"],
                    teacher_id=user["user_id"],
                    file_name=item["file_name"],
                    storage_bucket=item.get("storage_bucket") or ASSIGNMENT_STORAGE_BUCKET,
                    object_key=item["object_key"],
                    mime_type=item["mime_type"],
                    file_size=item["file_size"],
                    sha256_hash=item["sha256_hash"],
                )
                item.update(inserted)
            await session.commit()
        except Exception:
            await session.rollback()
            for stored in uploaded_objects:
                try:
                    await StorageService.delete_object(stored["bucket"], stored["object_key"])
                except Exception:
                    logger.exception("Could not clean up uncommitted announcement object %s", stored["object_key"])
            raise

        return [AssignmentService.public_file_metadata(item) for item in staged_files]

    @staticmethod
    async def delete_attachment(
        announcement_id: int,
        file_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        AnnouncementService._require_database(session)
        repository = AnnouncementRepository(session)
        announcement = await repository.get_by_id(announcement_id, for_update=True)
        if announcement is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found")
        await AnnouncementService._require_attachment_manager(announcement, user, session)
        file_row = await repository.get_attachment(
            announcement_id,
            file_id,
            announcement["course_id"],
            for_update=True,
        )
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement attachment not found")
        if file_row["uploaded_by_teacher"] != user["user_id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only remove attachments you manage",
            )
        has_references = await repository.has_other_storage_references(
            file_row["storage_bucket"] or ASSIGNMENT_STORAGE_BUCKET,
            file_row["storage_url"],
            file_id=file_id,
        )
        if not has_references:
            try:
                await StorageService.delete_object(
                    file_row["storage_bucket"] or ASSIGNMENT_STORAGE_BUCKET,
                    file_row["storage_url"],
                )
            except HTTPException as exc:
                await session.rollback()
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="The attachment record was retained, but its storage object could not be deleted.",
                ) from exc
        await repository.delete_attachment(announcement_id, file_id)
        await session.commit()
        return {"deleted": True, "file_id": file_id}

    @staticmethod
    async def get_attachment_url(
        announcement_id: int,
        file_id: int,
        user: dict,
        session: AsyncSession | None,
        *,
        download: bool = False,
    ) -> dict:
        AnnouncementService._require_database(session)
        AnnouncementService._require_non_admin_access(user)
        repository = AnnouncementRepository(session)
        announcement = await repository.get_by_id(announcement_id)
        if announcement is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found")
        await CourseService.require_course_access(announcement["course_id"], user, session)
        file_row = await repository.get_attachment(
            announcement_id,
            file_id,
            announcement["course_id"],
        )
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement attachment not found")

        content = await AssignmentService.read_private_file(file_row)
        expected_hash = str(file_row.get("sha256_hash") or "").strip().lower()
        if expected_hash and not hmac.compare_digest(hashlib.sha256(content).hexdigest(), expected_hash):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Announcement attachment failed integrity verification",
            )
        signed_url = await StorageService.create_signed_url(
            file_row["storage_bucket"] or ASSIGNMENT_STORAGE_BUCKET,
            file_row["storage_url"],
            expires_in=300,
            download_name=file_row["file_name"] if download else None,
        )
        return {"url": signed_url, "expires_in": 300}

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
                title=announcement.get("title") or "New announcement",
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
            repository = AnnouncementRepository(session)
            stored_files = await repository.list_attachments_for_cleanup(announcement_id)
            cleanup_objects: dict[tuple[str, str], None] = {}
            for file in stored_files:
                bucket = file["storage_bucket"] or ASSIGNMENT_STORAGE_BUCKET
                object_key = file["storage_url"]
                if await repository.has_other_storage_references(
                    bucket,
                    object_key,
                    announcement_id=announcement_id,
                ):
                    continue
                cleanup_objects[(bucket, object_key)] = None
            await repository.delete(announcement_id)
            await session.commit()
            for bucket, object_key in cleanup_objects:
                try:
                    await StorageService.delete_object(bucket, object_key)
                except HTTPException as exc:
                    logger.exception(
                        "Could not remove announcement object %s after deleting announcement %s",
                        object_key,
                        announcement_id,
                    )
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail="The announcement was deleted, but one or more attachment objects could not be removed.",
                    ) from exc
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
