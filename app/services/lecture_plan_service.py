from __future__ import annotations

import io
import json
import re
import unicodedata

import httpx
from fastapi import HTTPException, status
from pypdf import PdfReader
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import restore_user_context
from app.repositories.course_repository import CourseRepository
from app.repositories.lecture_plan_repository import LecturePlanRepository
from app.repositories.topic_repository import TopicRepository
from app.schemas.lecture_plan import (
    LecturePlanDraft,
    LecturePlanGenerateRequest,
    LecturePlanSaveRequest,
    LecturePlanUpdateRequest,
)
from app.services.course_service import CourseService
from app.services.quiz_ai import MCQGenerationProxy
from app.services.supabase_storage import ASSIGNMENT_STORAGE_BUCKET, SupabaseStorage
from app.services.storage import StorageService


class LecturePlanService:
    @staticmethod
    def _require_database(session: AsyncSession | None) -> AsyncSession:
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Lecture-plan drafts require PostgreSQL storage",
            )
        return session

    @staticmethod
    def _sanitize_academic_text(text: str, limit: int = 12000) -> str:
        text = unicodedata.normalize("NFKC", text or "")
        text = re.sub(
            r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
            "[REDACTED]",
            text,
            flags=re.IGNORECASE,
        )
        text = re.sub(r"(?:\+?\d[\d\-\s().]{7,}\d)", "[REDACTED]", text)
        text = re.sub(
            r"(?i)\b(?:student|teacher|instructor|author|creator|created\s+by|"
            r"submitted\s+by|name|registration(?:\s+number)?|student\s*id|roll(?:\s+)?no\.?)"
            r"\s*(?:[:\-]|\s)\s*[^\n,;]+",
            "[REDACTED]",
            text,
        )
        text = re.sub(r"\b(?:ID|ROLL|REG(?:ISTRATION)?)[-:\s]*[A-Z0-9/-]{3,}\b", "[REDACTED]", text, flags=re.IGNORECASE)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()[:limit]

    @staticmethod
    def _extract_pdf_text(content: bytes) -> str:
        if not content.startswith(b"%PDF-"):
            raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="A valid PDF is required")
        try:
            reader = PdfReader(io.BytesIO(content), strict=True)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The course-outline PDF is corrupted or unreadable",
            ) from exc
        if len(reader.pages) < 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The course-outline PDF must contain at least one page",
            )
        pages = []
        for page in reader.pages:
            try:
                extracted = page.extract_text() or ""
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="The course-outline PDF text could not be extracted",
                ) from exc
            pages.append(extracted)
        text = "\n\n".join(pages)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = text.strip()
        if len(text) < 40:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The PDF is empty or image-only; no readable course-outline text was found",
            )
        return text

    @staticmethod
    def _select_outline_context(
        outline_text: str,
        topic_name: str,
        topic_description: str | None,
    ) -> str:
        topic_terms = [
            term.casefold()
            for term in re.findall(r"[A-Za-z0-9][A-Za-z0-9+.#/-]{2,}", f"{topic_name} {topic_description or ''}")
            if len(term) >= 3
        ]
        paragraphs = [
            paragraph.strip()
            for paragraph in re.split(r"\n\s*\n", outline_text)
            if paragraph.strip()
        ]
        if not paragraphs:
            return LecturePlanService._sanitize_academic_text(outline_text)

        ranked = []
        for index, paragraph in enumerate(paragraphs):
            normalized = paragraph.casefold()
            score = sum(2 for term in topic_terms if term in normalized)
            if index < 3:
                score += 1
            ranked.append((score, index, paragraph))
        ranked.sort(key=lambda item: (-item[0], item[1]))
        selected = [paragraph for _, _, paragraph in ranked[:12]]
        selected.sort(key=lambda paragraph: outline_text.find(paragraph))
        return LecturePlanService._sanitize_academic_text("\n\n".join(selected), 12000)

    @staticmethod
    async def _require_owner(
        course_id: int,
        user: dict,
        session: AsyncSession,
    ) -> dict:
        if user["role"] != "teacher":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only course teachers can access lecture-plan drafts")
        return await CourseService.require_course_owner(course_id, user, session)

    @staticmethod
    async def list_outline_files(
        course_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        session = LecturePlanService._require_database(session)
        await LecturePlanService._require_owner(course_id, user, session)
        return await LecturePlanRepository(session).list_outline_files(course_id)

    @staticmethod
    async def generate(
        course_id: int,
        payload: LecturePlanGenerateRequest,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = LecturePlanService._require_database(session)
        course = await LecturePlanService._require_owner(course_id, user, session)

        topic = None
        if payload.topic_id is not None:
            topic = await TopicRepository(session).get_by_id(course_id, payload.topic_id)
            if topic is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
        topic_name = payload.topic_name or (topic["topic_name"] if topic else "Course lecture")
        topic_description = topic["description"] if topic else None

        outline_context = ""
        if payload.outline_file_id is not None:
            repository = LecturePlanRepository(session)
            outline_file = await repository.get_outline_file(course_id, payload.outline_file_id)
            if outline_file is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course-outline PDF not found")
            # Nothing below needs the database, so do not hold a connection during the slow work.
            await session.commit()
            content = await StorageService.download_object(
                outline_file["storage_bucket"] or ASSIGNMENT_STORAGE_BUCKET,
                outline_file["storage_url"],
                max_bytes=int(outline_file["file_size"]),
            )
            if len(content) != int(outline_file["file_size"]):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Stored outline size does not match its database metadata",
                )
            outline_text = await LecturePlanService._extract_pdf_text_async(content)
            outline_context = LecturePlanService._select_outline_context(
                outline_text,
                topic_name,
                topic_description,
            )
        elif course.get("syllabus"):
            outline_context = LecturePlanService._sanitize_academic_text(
                str(course["syllabus"]),
                12000,
            )
        else:
            outline_context = LecturePlanService._sanitize_academic_text(
                topic_description or "",
                12000,
            )

        safe_topic_name = LecturePlanService._sanitize_academic_text(topic_name, 200)
        safe_instructions = LecturePlanService._sanitize_academic_text(payload.instructions, 2000)

        await session.commit()
        try:
            draft = await MCQGenerationProxy().generate_lecture_plan(
                topic_name=safe_topic_name,
                topic_context=LecturePlanService._sanitize_academic_text(topic_description or "", 2000),
                outline_context=outline_context,
                duration_minutes=payload.duration_minutes,
                instructions=safe_instructions,
            )
        except httpx.TimeoutException:
            raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="AI lecture-plan generation timed out; please retry later")
        except RuntimeError as exc:
            message = str(exc)
            if "429" in message or "quota" in message.casefold() or "temporarily" in message.casefold() or "HTTP 5" in message:
                raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI lecture-plan generation is temporarily unavailable; please retry later") from exc
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="AI lecture-plan generation could not be completed; please retry later") from exc
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="The AI returned an invalid lecture plan; please retry later") from exc

        return {
            "data": draft,
            "ai_generated": True,
            "published": False,
            "duration_minutes": payload.duration_minutes,
        }

    @staticmethod
    async def _extract_pdf_text_async(content: bytes) -> str:
        import asyncio
        return await asyncio.to_thread(LecturePlanService._extract_pdf_text, content)

    @staticmethod
    async def save(
        course_id: int,
        payload: LecturePlanSaveRequest,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = LecturePlanService._require_database(session)
        await LecturePlanService._require_owner(course_id, user, session)
        if payload.topic_id is not None:
            topic = await TopicRepository(session).get_by_id(course_id, payload.topic_id)
            if topic is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")

        draft = payload.draft
        draft_json = draft.model_dump()
        draft_json["_metadata"] = {
            "duration_minutes": payload.duration_minutes,
            "instructions": LecturePlanService._sanitize_academic_text(payload.instructions, 2000),
        }
        repository = LecturePlanRepository(session)
        row = await repository.create(
            course_id=course_id,
            topic_id=payload.topic_id,
            teacher_id=user["user_id"],
            learning_objectives="\n".join(draft.learning_objectives),
            subtopics="\n".join(draft.key_concepts),
            activities="\n".join(draft.activities),
            draft_json=draft_json,
        )
        await session.commit()
        return LecturePlanService._serialize_row(row)

    @staticmethod
    def _serialize_row(row: dict) -> dict:
        draft_json = row.get("draft_json")
        if isinstance(draft_json, str):
            try:
                draft_json = json.loads(draft_json)
            except json.JSONDecodeError:
                draft_json = {}
        if not isinstance(draft_json, dict):
            draft_json = {}
        else:
            draft_json = dict(draft_json)
        metadata = draft_json.pop("_metadata", {})
        try:
            draft = LecturePlanDraft.model_validate(draft_json)
        except Exception:
            draft = LecturePlanDraft(
                lecture_title="Untitled lecture plan",
                learning_objectives=[],
                key_concepts=[],
                sequence=[],
            )
        return {
            "plan_id": row["plan_id"],
            "course_id": row["course_id"],
            "topic_id": row["topic_id"],
            "plan_status": row["plan_status"],
            "created_at": row["created_at"],
            "draft": draft.model_dump(),
            "duration_minutes": metadata.get("duration_minutes", 60),
            "ai_generated": True,
            "published": False,
        }

    @staticmethod
    async def list_drafts(
        course_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        session = LecturePlanService._require_database(session)
        await LecturePlanService._require_owner(course_id, user, session)
        rows = await LecturePlanRepository(session).list_for_course(course_id, user["user_id"])
        return [LecturePlanService._serialize_row(row) for row in rows]

    @staticmethod
    async def get_draft(
        course_id: int,
        plan_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = LecturePlanService._require_database(session)
        await LecturePlanService._require_owner(course_id, user, session)
        row = await LecturePlanRepository(session).get_for_course(
            course_id,
            plan_id,
            user["user_id"],
        )
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture-plan draft not found")
        return LecturePlanService._serialize_row(row)

    @staticmethod
    async def update(
        course_id: int,
        plan_id: int,
        payload: LecturePlanUpdateRequest,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = LecturePlanService._require_database(session)
        await LecturePlanService._require_owner(course_id, user, session)
        repository = LecturePlanRepository(session)
        existing = await repository.get_for_course(course_id, plan_id, user["user_id"], for_update=True)
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture-plan draft not found")
        draft_json = payload.draft.model_dump()
        existing_json = existing["draft_json"]
        if isinstance(existing_json, str):
            try:
                existing_json = json.loads(existing_json)
            except json.JSONDecodeError:
                existing_json = {}
        if isinstance(existing_json, dict) and "_metadata" in existing_json:
            draft_json["_metadata"] = existing_json["_metadata"]
        draft = payload.draft
        row = await repository.update(
            course_id=course_id,
            plan_id=plan_id,
            teacher_id=user["user_id"],
            learning_objectives="\n".join(draft.learning_objectives),
            subtopics="\n".join(draft.key_concepts),
            activities="\n".join(draft.activities),
            draft_json=draft_json,
        )
        await session.commit()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture-plan draft not found")
        return LecturePlanService._serialize_row(row)

    @staticmethod
    async def regenerate_section(
        course_id: int,
        plan_id: int,
        section: str,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        session = LecturePlanService._require_database(session)
        await LecturePlanService._require_owner(course_id, user, session)
        repository = LecturePlanRepository(session)

        async def load_draft(*, for_update: bool) -> tuple[LecturePlanDraft, dict]:
            existing = await repository.get_for_course(
                course_id, plan_id, user["user_id"], for_update=for_update
            )
            if existing is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture-plan draft not found")
            existing_json = existing["draft_json"]
            if isinstance(existing_json, str):
                try:
                    existing_json = json.loads(existing_json)
                except json.JSONDecodeError:
                    existing_json = {}
            existing_json = dict(existing_json) if isinstance(existing_json, dict) else {}
            metadata = existing_json.pop("_metadata", {})
            try:
                return LecturePlanDraft.model_validate(existing_json), metadata
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="The stored lecture-plan draft is invalid",
                ) from exc

        current, metadata = await load_draft(for_update=False)
        duration = int(metadata.get("duration_minutes", 60))
        instructions = LecturePlanService._sanitize_academic_text(
            str(metadata.get("instructions", "")),
            2000,
        )
        # Do not hold a connection or lock the draft while the AI works. It is read again below, so
        # edits saved in the meantime are kept.
        await session.commit()
        try:
            regenerated = await MCQGenerationProxy().generate_lecture_plan(
                topic_name=current.topic_context or current.lecture_title,
                topic_context=current.topic_context,
                outline_context=current.course_context,
                duration_minutes=duration,
                instructions=instructions,
                section=section,
            )
        except httpx.TimeoutException:
            raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="AI lecture-plan section timed out; please retry later")
        except RuntimeError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI lecture-plan generation is temporarily unavailable; please retry later") from exc
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="The AI returned an invalid lecture-plan section; please retry later") from exc

        await restore_user_context(session, user)
        current, metadata = await load_draft(for_update=True)
        current_data = current.model_dump()
        if section in current_data:
            current_data[section] = regenerated.get(section, current_data[section])
        updated = LecturePlanDraft.model_validate(current_data)
        draft_json = updated.model_dump()
        draft_json["_metadata"] = metadata
        row = await repository.update(
            course_id=course_id,
            plan_id=plan_id,
            teacher_id=user["user_id"],
            learning_objectives="\n".join(updated.learning_objectives),
            subtopics="\n".join(updated.key_concepts),
            activities="\n".join(updated.activities),
            draft_json=draft_json,
        )
        await session.commit()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture-plan draft not found")
        return LecturePlanService._serialize_row(row)
