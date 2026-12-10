from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Sequence
from urllib.parse import quote

from fastapi import HTTPException, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.class_material_repository import ClassMaterialRepository
from app.repositories.topic_repository import TopicRepository
from app.services.assignment_service import AssignmentService
from app.services.course_service import CourseService
from app.services.supabase_storage import ASSIGNMENT_STORAGE_BUCKET, SupabaseStorage

logger = logging.getLogger(__name__)


class ClassMaterialService:
    @staticmethod
    def _require_database(session: AsyncSession | None) -> None:
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Classwork material operations require PostgreSQL storage",
            )

    @staticmethod
    def _require_supported_role(user: dict) -> None:
        if user["role"] not in ("teacher", "student", "cr"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course access required")

    @staticmethod
    async def _require_course_teacher(
        course_id: int,
        user: dict,
        session: AsyncSession,
        *,
        require_active: bool = True,
    ) -> dict:
        if user["role"] != "teacher":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher access required")
        course = await CourseService.require_course_access(course_id, user, session)
        if course["teacher_id"] != user["user_id"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course owner access required")
        if require_active:
            CourseService.require_course_active(course)
        return course

    @staticmethod
    async def _require_topic(course_id: int, topic_id: int | None, session: AsyncSession) -> None:
        if topic_id is None:
            return
        topic = await TopicRepository(session).get_by_id(course_id, topic_id)
        if topic is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="topic_id must belong to the course",
            )

    @staticmethod
    def _announcement_content(material: dict) -> str:
        title = material["title"]
        return f"{title} was added to Classwork. Open it to view the material."

    @staticmethod
    async def list_materials(
        course_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        ClassMaterialService._require_database(session)
        ClassMaterialService._require_supported_role(user)
        await CourseService.require_course_access(course_id, user, session)
        repository = ClassMaterialRepository(session)
        materials = await repository.list_for_course(course_id)
        for material in materials:
            material["files"] = await repository.list_files(material["material_id"])
        return materials

    @staticmethod
    async def create_material(
        course_id: int,
        payload,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        ClassMaterialService._require_database(session)
        await ClassMaterialService._require_course_teacher(course_id, user, session)
        await ClassMaterialService._require_topic(course_id, payload.topic_id, session)
        repository = ClassMaterialRepository(session)
        try:
            material = await repository.create(
                course_id=course_id,
                topic_id=payload.topic_id,
                posted_by=user["user_id"],
                title=payload.title,
                description=payload.description,
                material_type=payload.material_type,
                external_url=payload.external_url,
            )
            await session.commit()
            return material
        except IntegrityError as exc:
            await session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Material data violates a database constraint",
            ) from exc

    @staticmethod
    async def get_material(
        material_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        ClassMaterialService._require_database(session)
        ClassMaterialService._require_supported_role(user)
        repository = ClassMaterialRepository(session)
        material = await repository.get_by_id(material_id)
        if material is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        await CourseService.require_course_access(material["course_id"], user, session)
        material["files"] = await repository.list_files(material_id)
        return material

    @staticmethod
    async def update_material(
        material_id: int,
        payload,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        ClassMaterialService._require_database(session)
        repository = ClassMaterialRepository(session)
        material = await repository.get_by_id(material_id, for_update=True)
        if material is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        await ClassMaterialService._require_course_teacher(material["course_id"], user, session)
        values = payload.model_dump(exclude_unset=True)
        if "topic_id" in values:
            await ClassMaterialService._require_topic(
                material["course_id"],
                values["topic_id"],
                session,
            )

        material_type = values.get("material_type", material["material_type"])
        external_url = values.get("external_url", material["external_url"])
        if material_type != "RESOURCES" and "material_type" in values:
            external_url = None
            values["external_url"] = None

        if "external_url" in values and material_type != "RESOURCES":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="external_url is only allowed for resources",
            )

        try:
            updated = await repository.update(material_id, values)
            if updated is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
            if material["status"] == "PUBLISHED":
                await repository.update_published_announcement(
                    material_id,
                    title=f"New material: {updated['title']}",
                    content=ClassMaterialService._announcement_content(updated),
                )
            await session.commit()
            return updated
        except IntegrityError as exc:
            await session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Material data violates a database constraint",
            ) from exc

    @staticmethod
    async def publish_material(
        material_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        ClassMaterialService._require_database(session)
        repository = ClassMaterialRepository(session)
        material = await repository.get_by_id(material_id, for_update=True)
        if material is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        await ClassMaterialService._require_course_teacher(material["course_id"], user, session)
        if material["status"] == "PUBLISHED":
            material["files"] = await repository.list_files(material_id)
            return material
        published, created = await repository.publish(
            material_id,
            title=f"New material: {material['title']}",
            content=ClassMaterialService._announcement_content(material),
        )
        if published is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        await session.commit()
        if created:
            from app.services.announcement_service import AnnouncementService

            announcement = await repository.session.execute(
                text(
                    "SELECT announcement_id, course_id, posted_by, title, content, created_at "
                    "FROM public.announcements WHERE material_id = :material_id"
                ),
                {"material_id": material_id},
            )
            row = announcement.mappings().one()
            from app.core.background import spawn_background

            spawn_background(
                AnnouncementService._stream_announcement_background(dict(row), dict(user))
            )
        return published

    @staticmethod
    async def discard_draft(
        material_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> None:
        ClassMaterialService._require_database(session)
        repository = ClassMaterialRepository(session)
        material = await repository.get_by_id(material_id, for_update=True)
        if material is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        await ClassMaterialService._require_course_teacher(material["course_id"], user, session)
        if material["status"] != "DRAFT":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Published materials cannot be discarded",
            )
        files = await repository.list_files(material_id)
        deleted = await repository.delete_draft(material_id)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        await session.commit()
        for file in files:
            try:
                await SupabaseStorage.delete_object(
                    ASSIGNMENT_STORAGE_BUCKET,
                    file["storage_url"],
                )
            except HTTPException:
                logger.exception("Could not remove discarded material file %s", file["file_id"])

    @staticmethod
    async def upload_files(
        material_id: int,
        files: Sequence[UploadFile],
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        ClassMaterialService._require_database(session)
        if not files:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Select at least one file")
        repository = ClassMaterialRepository(session)
        material = await repository.get_by_id(material_id, for_update=True)
        if material is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        await ClassMaterialService._require_course_teacher(material["course_id"], user, session)
        existing = await repository.list_files(material_id)
        if len(existing) + len(files) > 5:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="A material accepts up to 5 files",
            )
        existing_size = sum(int(item["file_size"]) for item in existing)
        try:
            validated = await AssignmentService.validate_assignment_uploads(
                files,
                existing_count=len(existing),
                existing_size=existing_size,
            )
        except HTTPException as exc:
            if exc.status_code == status.HTTP_413_CONTENT_TOO_LARGE:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="A material accepts up to 5 files and 10 MB in total",
                ) from exc
            raise

        staged = [
            {
                **item,
                "object_key": (
                    f"materials/{material['course_id']}/{material_id}/"
                    f"{uuid.uuid4().hex}{Path(item['file_name']).suffix.lower()}"
                ),
            }
            for item in validated
        ]
        uploaded: list[str] = []
        try:
            for item in staged:
                await SupabaseStorage.upload_object(
                    ASSIGNMENT_STORAGE_BUCKET,
                    item["object_key"],
                    item["content"],
                    item["mime_type"],
                )
                uploaded.append(item["object_key"])
            inserted = []
            for item in staged:
                inserted.append(
                    await repository.insert_file(
                        material_id=material_id,
                        course_id=material["course_id"],
                        teacher_id=user["user_id"],
                        file_name=item["file_name"],
                        object_key=item["object_key"],
                        mime_type=item["mime_type"],
                        file_size=item["file_size"],
                    )
                )
            await session.commit()
            return inserted
        except Exception:
            await session.rollback()
            for object_key in uploaded:
                try:
                    await SupabaseStorage.delete_object(ASSIGNMENT_STORAGE_BUCKET, object_key)
                except Exception:
                    logger.exception("Could not clean up uncommitted material object %s", object_key)
            raise

    @staticmethod
    async def delete_file(
        material_id: int,
        file_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        ClassMaterialService._require_database(session)
        repository = ClassMaterialRepository(session)
        material = await repository.get_by_id(material_id, for_update=True)
        if material is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        await ClassMaterialService._require_course_teacher(material["course_id"], user, session)
        file_row = await repository.get_file(material_id, file_id, for_update=True)
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material file not found")
        await repository.delete_file(file_id)
        await session.commit()
        try:
            await SupabaseStorage.delete_object(
                file_row["storage_bucket"] or ASSIGNMENT_STORAGE_BUCKET,
                file_row["storage_url"],
            )
        except HTTPException as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="The file record was removed, but its storage object could not be deleted.",
            ) from exc
        return {"deleted": True, "file_id": file_id}

    @staticmethod
    async def get_file_url(
        material_id: int,
        file_id: int,
        user: dict,
        session: AsyncSession | None,
        *,
        download: bool = False,
    ) -> dict:
        ClassMaterialService._require_database(session)
        repository = ClassMaterialRepository(session)
        material = await repository.get_by_id(material_id)
        if material is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        await CourseService.require_course_access(material["course_id"], user, session)
        file_row = await repository.get_file(material_id, file_id)
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material file not found")
        signed_url = await SupabaseStorage.create_signed_url(
            file_row["storage_bucket"] or ASSIGNMENT_STORAGE_BUCKET,
            file_row["storage_url"],
            expires_in=300,
            download_name=file_row["file_name"] if download else None,
        )
        return {"url": signed_url, "expires_in": 300}

    @staticmethod
    async def download_file(
        material_id: int,
        file_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> Response:
        ClassMaterialService._require_database(session)
        repository = ClassMaterialRepository(session)
        material = await repository.get_by_id(material_id)
        if material is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        await CourseService.require_course_access(material["course_id"], user, session)
        file_row = await repository.get_file(material_id, file_id)
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material file not found")

        content = await SupabaseStorage.download_object(
            file_row["storage_bucket"] or ASSIGNMENT_STORAGE_BUCKET,
            file_row["storage_url"],
            max_bytes=int(file_row["file_size"]),
        )
        if len(content) != int(file_row["file_size"]):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Stored file size does not match its database metadata.",
            )
        return Response(
            content=content,
            media_type=file_row["mime_type"],
            headers={
                "Content-Disposition": (
                    f"inline; filename*=UTF-8''"
                    f"{quote(file_row['file_name'], safe='')}"
                )
            },
        )
