from __future__ import annotations

import logging
import uuid
import hashlib
import io
import json
import re
import threading
import unicodedata
import asyncio
from pathlib import Path
from typing import Sequence
from urllib.parse import quote

from fastapi import HTTPException, UploadFile, status
from fastapi.responses import Response
import httpx
from pypdf import PdfReader
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.security import restore_user_context
from app.repositories.class_material_repository import ClassMaterialRepository
from app.repositories.topic_repository import TopicRepository
from app.services.assignment_service import AssignmentService
from app.services.course_service import CourseService
from app.services.quiz_ai import MCQGenerationProxy
from app.schemas.lecture_summary import LectureSummary
from app.core.text_sanitizer import sanitize_academic_text
from app.services.supabase_storage import ASSIGNMENT_STORAGE_BUCKET, SupabaseStorage
from app.services.storage import StorageService

logger = logging.getLogger(__name__)

_LOCAL_OCR_LOCK = threading.Lock()
_LOCAL_OCR_ENGINE = None


class LocalOcrError(RuntimeError):
    pass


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
        if user["role"] not in ("teacher", "student"):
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
    def _public_files(files: list[dict]) -> list[dict]:
        """File details for the browser, without where the object is stored."""
        return [
            {key: value for key, value in file.items() if key not in ("storage_bucket", "storage_url")}
            for file in files
        ]

    @staticmethod
    def _announcement_content(material: dict) -> str:
        title = material["title"]
        return f"{title} was added to Classwork. Open it to view the material."

    @staticmethod
    def _require_material_visibility(material: dict, user: dict) -> None:
        if user["role"] == "student":
            if material["status"] != "PUBLISHED":
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
            return
        if user["role"] == "teacher":
            if material["status"] == "DRAFT" and material["posted_by"] != user["user_id"]:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
            return
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course access required")

    @staticmethod
    def _require_draft_owner(material: dict, user: dict) -> None:
        if material["status"] == "DRAFT" and material["posted_by"] != user["user_id"]:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")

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
        visible_materials = []
        for material in materials:
            try:
                ClassMaterialService._require_material_visibility(material, user)
            except HTTPException as exc:
                if exc.status_code == status.HTTP_404_NOT_FOUND:
                    continue
                raise
            visible_materials.append(material)
        files = await repository.list_files_by_material(
            [material["material_id"] for material in visible_materials]
        )
        for material in visible_materials:
            material["files"] = ClassMaterialService._public_files(
                files.get(material["material_id"], [])
            )
        return visible_materials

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
        ClassMaterialService._require_material_visibility(material, user)
        material["files"] = ClassMaterialService._public_files(await repository.list_files(material_id))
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
        ClassMaterialService._require_draft_owner(material, user)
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
            updated["files"] = ClassMaterialService._public_files(updated.get("files", []))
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
        ClassMaterialService._require_draft_owner(material, user)
        if material["status"] == "PUBLISHED":
            material["files"] = ClassMaterialService._public_files(
                await repository.list_files(material_id)
            )
            return material
        published, created = await repository.publish(
            material_id,
            title=f"New material: {material['title']}",
            content=ClassMaterialService._announcement_content(material),
        )
        if published is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        published["files"] = ClassMaterialService._public_files(published.get("files", []))
        await session.commit()
        if created:
            await restore_user_context(session, user)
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
        ClassMaterialService._require_draft_owner(material, user)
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
                await StorageService.delete_object(
                    file["storage_bucket"] or ASSIGNMENT_STORAGE_BUCKET,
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
        ClassMaterialService._require_draft_owner(material, user)
        existing = await repository.list_files(material_id)
        if len(existing) + len(files) > settings.assignment_max_upload_files:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"A material accepts up to {settings.assignment_max_upload_files} files",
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
                    detail=(
                        f"A material accepts up to {settings.assignment_max_upload_files} files "
                        f"and {settings.assignment_max_total_file_size_bytes // (1024 * 1024)} MB in total"
                    ),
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
        uploaded: list[dict] = []
        try:
            await AssignmentService.upload_staged_objects(staged, uploaded)
            inserted = []
            for item in staged:
                inserted.append(
                    await repository.insert_file(
                        material_id=material_id,
                        course_id=material["course_id"],
                        teacher_id=user["user_id"],
                        file_name=item["file_name"],
                        storage_bucket=item["storage_bucket"],
                        object_key=item["object_key"],
                        mime_type=item["mime_type"],
                        file_size=item["file_size"],
                    )
                )
            await session.commit()
            return inserted
        except Exception:
            await session.rollback()
            for object in uploaded:
                try:
                    await StorageService.delete_object(object["bucket"], object["object_key"])
                except Exception:
                    logger.exception("Could not clean up uncommitted material object %s", object["object_key"])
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
        ClassMaterialService._require_draft_owner(material, user)
        file_row = await repository.get_file(material_id, file_id, for_update=True)
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material file not found")
        await repository.delete_file(file_id)
        await session.commit()
        try:
            await StorageService.delete_object(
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
    def _normalize_pdf_text(pages: list[str]) -> str:
        cleaned_pages = []
        for page in pages:
            text = unicodedata.normalize("NFKC", page or "")
            text = re.sub(r"[ \t]+", " ", text)
            text = re.sub(r"\n{3,}", "\n\n", text)
            cleaned_pages.append(text.strip())

        repeated_lines: set[str] = set()
        line_counts: dict[str, int] = {}
        for page in cleaned_pages:
            lines = [line.strip() for line in page.splitlines() if line.strip()]
            candidates = lines[:3] + lines[-3:]
            for key in {line.casefold() for line in candidates}:
                line_counts[key] = line_counts.get(key, 0) + 1
        for line, count in line_counts.items():
            if count >= 2:
                repeated_lines.add(line)

        result_lines: list[str] = []
        seen: set[str] = set()
        for page in cleaned_pages:
            for line in page.splitlines():
                line = re.sub(r"\s+", " ", line).strip()
                if not line or line.casefold() in repeated_lines:
                    continue
                key = line.casefold()
                if key not in seen:
                    seen.add(key)
                    result_lines.append(line)
        return "\n".join(result_lines).strip()

    @staticmethod
    def _sanitize_academic_text(text: str) -> str:
        return sanitize_academic_text(text, 30000)

    @staticmethod
    def _extract_pdf_page_texts(content: bytes) -> list[str]:
        try:
            reader = PdfReader(io.BytesIO(content), strict=False)
            pages_in_pdf = reader.pages
            page_count = len(pages_in_pdf)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The PDF is corrupted or unreadable",
            ) from exc
        if page_count < 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="PDF must contain at least one page",
            )
        pages = []
        for page in pages_in_pdf:
            try:
                pages.append(page.extract_text() or "")
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="The PDF text could not be read",
                ) from exc
        return pages

    @staticmethod
    def _extract_pdf_text(content: bytes) -> str:
        return ClassMaterialService._normalize_pdf_text(
            ClassMaterialService._extract_pdf_page_texts(content)
        )

    @staticmethod
    def _ocr_pdf_pages(
        content: bytes,
        page_indexes: Sequence[int] | None = None,
    ) -> dict[int, str]:
        global _LOCAL_OCR_ENGINE

        try:
            import pypdfium2 as pdfium
            from rapidocr import RapidOCR
        except ImportError as exc:
            raise LocalOcrError("Local OCR dependencies are unavailable") from exc

        with _LOCAL_OCR_LOCK:
            if _LOCAL_OCR_ENGINE is None:
                try:
                    _LOCAL_OCR_ENGINE = RapidOCR()
                except Exception as exc:
                    raise LocalOcrError("The local OCR engine could not be initialized") from exc

            try:
                document = pdfium.PdfDocument(content)
            except pdfium.PdfiumError:
                return {}

            try:
                indexes = range(len(document)) if page_indexes is None else page_indexes
                recognized_pages: dict[int, str] = {}
                for page_index in indexes:
                    if page_index < 0 or page_index >= len(document):
                        continue
                    page = document[page_index]
                    try:
                        width, height = page.get_size()
                        longest_side = max(width, height)
                        if longest_side <= 0:
                            continue
                        scale = min(2.0, 2400 / longest_side)
                        bitmap = page.render(scale=scale)
                    except pdfium.PdfiumError:
                        continue

                    try:
                        try:
                            result = _LOCAL_OCR_ENGINE(bitmap.to_numpy())
                        except Exception as exc:
                            raise LocalOcrError("Local OCR could not process a PDF page") from exc
                        lines = getattr(result, "txts", None) or ()
                        recognized_pages[page_index] = "\n".join(
                            line.strip() for line in lines if isinstance(line, str) and line.strip()
                        )
                    finally:
                        bitmap.close()
                return recognized_pages
            finally:
                document.close()

    @staticmethod
    async def _ocr_pdf_pages_async(
        content: bytes,
        page_indexes: Sequence[int] | None = None,
    ) -> dict[int, str]:
        try:
            return await asyncio.to_thread(
                ClassMaterialService._ocr_pdf_pages,
                content,
                page_indexes,
            )
        except LocalOcrError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Local OCR is temporarily unavailable; please retry later",
            ) from exc

    @staticmethod
    async def get_lecture_summary(
        material_id: int,
        file_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        ClassMaterialService._require_database(session)
        if user["role"] != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
        repository = ClassMaterialRepository(session)
        material = await repository.get_by_id(material_id)
        if material is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        await CourseService.require_course_access(material["course_id"], user, session)
        if material["status"] != "PUBLISHED":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        file_row = await repository.get_file(material_id, file_id)
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material file not found")
        note = await repository.get_lecture_note(
            source_file_id=file_id,
            student_id=user["user_id"],
        )
        if note is None:
            return {"data": None, "ai_generated": True, "cached": False}
        try:
            summary = LectureSummary.model_validate_json(note["summary_text"])
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The stored lecture summary is invalid",
            ) from exc
        return {"data": summary.model_dump(), "ai_generated": True, "cached": True}

    @staticmethod
    async def generate_lecture_summary(
        material_id: int,
        file_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        ClassMaterialService._require_database(session)
        if user["role"] != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
        repository = ClassMaterialRepository(session)
        material = await repository.get_by_id(material_id)
        if material is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        await CourseService.require_course_access(material["course_id"], user, session, for_write=True)
        if material["status"] != "PUBLISHED":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found")
        file_row = await repository.get_file(material_id, file_id)
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material file not found")

        existing = await repository.get_lecture_note(
            source_file_id=file_id,
            student_id=user["user_id"],
        )
        if existing is not None:
            try:
                summary = LectureSummary.model_validate_json(existing["summary_text"])
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="The stored lecture summary is invalid",
                ) from exc
            return {"data": summary.model_dump(), "ai_generated": True, "cached": True}

        if file_row["mime_type"] != "application/pdf":
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Lecture summarization requires a PDF",
            )
        # Download, OCR and AI can take most of a minute. End the transaction first so this request
        # does not hold a database connection the whole time; the insert ignores a duplicate summary.
        await session.commit()
        content = await StorageService.download_object(
            file_row["storage_bucket"] or ASSIGNMENT_STORAGE_BUCKET,
            file_row["storage_url"],
            max_bytes=int(file_row["file_size"]),
        )
        if len(content) != int(file_row["file_size"]):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Stored file size does not match its database metadata",
            )
        if not content.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="The stored lecture file is not a valid PDF",
            )
        try:
            page_texts = await asyncio.to_thread(
                ClassMaterialService._extract_pdf_page_texts,
                content,
            )
            raw_text = ClassMaterialService._normalize_pdf_text(page_texts)
        except HTTPException:
            page_texts = None
            raw_text = ""

        sanitized = ClassMaterialService._sanitize_academic_text(raw_text)
        if page_texts is not None:
            ocr_page_indexes = [
                page_index
                for page_index, page_text in enumerate(page_texts)
                if len(
                    ClassMaterialService._sanitize_academic_text(
                        ClassMaterialService._normalize_pdf_text([page_text])
                    )
                ) < 40
            ]
            if len(sanitized) < 40 and not ocr_page_indexes:
                ocr_page_indexes = list(range(len(page_texts)))
            if ocr_page_indexes:
                ocr_pages = await ClassMaterialService._ocr_pdf_pages_async(
                    content,
                    ocr_page_indexes,
                )
                for page_index, ocr_text in ocr_pages.items():
                    if ocr_text.strip():
                        page_texts[page_index] = "\n".join(
                            part for part in (page_texts[page_index], ocr_text) if part.strip()
                        )
                raw_text = ClassMaterialService._normalize_pdf_text(page_texts)
        elif len(sanitized) < 40:
            ocr_pages = await ClassMaterialService._ocr_pdf_pages_async(content)
            raw_text = ClassMaterialService._normalize_pdf_text(
                [ocr_pages[index] for index in sorted(ocr_pages)]
            )

        sanitized = ClassMaterialService._sanitize_academic_text(raw_text)
        if len(sanitized) < 40:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The PDF is empty or image-only; no readable lecture text was found",
            )

        proxy = MCQGenerationProxy()
        try:
            summary_data = await proxy.generate_lecture_summary(
                sanitized_lecture_text=sanitized,
            )
            summary = LectureSummary.model_validate(summary_data)
        except httpx.TimeoutException:
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="AI summary generation timed out; please retry later",
            )
        except RuntimeError as exc:
            message = str(exc)
            if "timeout" in message.casefold():
                raise HTTPException(
                    status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                    detail="AI summary generation timed out; please retry later",
                ) from exc
            if "429" in message or "quota" in message.casefold():
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="AI summary generation is temporarily unavailable; please retry later",
                ) from exc
            if "temporarily" in message.casefold() or "HTTP 5" in message:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="AI summary generation is temporarily unavailable; please retry later",
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="AI summary generation could not be completed; please retry later",
            ) from exc
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="The AI returned an invalid summary; please retry later",
            ) from exc

        await restore_user_context(session, user)
        note = await repository.insert_lecture_note(
            course_id=material["course_id"],
            topic_id=material["topic_id"],
            source_file_id=file_id,
            student_id=user["user_id"],
            summary_text=summary.model_dump_json(),
        )
        await session.commit()
        if note is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The AI summary could not be stored; please retry later",
            )
        try:
            stored = LectureSummary.model_validate_json(note["summary_text"])
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="The AI summary could not be validated",
            ) from exc
        return {"data": stored.model_dump(), "ai_generated": True, "cached": False}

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
        ClassMaterialService._require_material_visibility(material, user)
        file_row = await repository.get_file(material_id, file_id)
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material file not found")
        signed_url = await StorageService.create_signed_url(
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
        ClassMaterialService._require_material_visibility(material, user)
        file_row = await repository.get_file(material_id, file_id)
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material file not found")

        content = await StorageService.download_object(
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
