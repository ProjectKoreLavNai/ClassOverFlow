from __future__ import annotations

import asyncio
import os
import secrets
import time
import uuid
import hashlib
import hmac
import io
import json
import logging
import zipfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Sequence
from urllib.parse import quote

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import bindparam, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from pypdf import PdfReader

from app.core.background import spawn_background
from app.config import settings
from app.db.connection import AsyncSessionLocal
from app.services.assignment_audience import AssignmentAudience, assigned_to
from app.services.course_service import CourseService
from app.services.supabase_storage import ASSIGNMENT_STORAGE_BUCKET, SupabaseStorage
from app.services.storage import StorageService

logger = logging.getLogger(__name__)

ASSIGNMENT_FILE_TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".zip": "application/zip",
}

class ActiveSubmissionState:
    name = "UNSUBMITTED"

    @staticmethod
    def require_before_deadline(
        deadline: datetime | None,
        current_time: datetime | None = None,
    ) -> datetime:
        now = current_time or datetime.now(timezone.utc)
        if deadline is None:
            return now
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        if now > deadline:
            raise ValueError("Assignment deadline has passed")
        return now

    def upload(self, deadline: datetime | None, current_time: datetime | None = None) -> None:
        self.require_before_deadline(deadline, current_time)

    def submit(self, deadline: datetime | None, current_time: datetime | None = None) -> None:
        self.require_before_deadline(deadline, current_time)

    def unsubmit(self, deadline: datetime | None, current_time: datetime | None = None) -> None:
        raise ValueError("Submission is already unsubmitted")

    def grade(self) -> None:
        raise ValueError("An active submission cannot be graded")


class TurnedInWithWaxSealState:
    name = "SUBMITTED"

    def upload(self, deadline: datetime | None, current_time: datetime | None = None) -> None:
        raise ValueError("A turned-in submission cannot be replaced")

    def submit(self, deadline: datetime | None, current_time: datetime | None = None) -> None:
        raise ValueError("Submission has already been turned in")

    def unsubmit(self, deadline: datetime | None, current_time: datetime | None = None) -> None:
        ActiveSubmissionState.require_before_deadline(deadline, current_time)

    def grade(self) -> None:
        return None


class GradedSubmissionState:
    name = "GRADED"

    def upload(self, deadline: datetime | None, current_time: datetime | None = None) -> None:
        raise ValueError("A graded submission cannot be modified")

    def submit(self, deadline: datetime | None, current_time: datetime | None = None) -> None:
        raise ValueError("A graded submission cannot be submitted again")

    def unsubmit(self, deadline: datetime | None, current_time: datetime | None = None) -> None:
        raise ValueError("A graded submission cannot be returned")

    def grade(self) -> None:
        # A teacher may correct a grade; every grade stays in the submission history.
        return None


ASSIGNMENT_SUBMISSION_STATES = {
    "UNSUBMITTED": ActiveSubmissionState(),
    "SUBMITTED": TurnedInWithWaxSealState(),
    "GRADED": GradedSubmissionState(),
}


def get_submission_state(name: str):
    try:
        return ASSIGNMENT_SUBMISSION_STATES[name]
    except KeyError as exc:
        raise ValueError("Unknown submission state") from exc


def sha256_hex(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class BaseSubmissionProcessor:
    async def process(self, content: bytes, filename: str) -> dict:
        return {
            "filename": filename,
            "content": content,
            "sha256_hash": hashlib.sha256(content).hexdigest(),
            "processed": False,
        }


class SubmissionProcessorDecorator:
    def __init__(self, wrapped: BaseSubmissionProcessor):
        self.wrapped = wrapped

    async def process(self, content: bytes, filename: str) -> dict:
        return await self.wrapped.process(content, filename)


class WaxSealVerificationDecorator(SubmissionProcessorDecorator):
    async def process(
        self,
        content: bytes,
        filename: str,
        *,
        submission_id: int,
        submitted_at: datetime,
    ) -> dict:
        result = await super().process(content, filename)
        nonce = secrets.token_urlsafe(16)
        timestamp = submitted_at.astimezone(timezone.utc).isoformat(timespec="microseconds")
        payload = f"v1:{submission_id}:{result['sha256_hash']}:{timestamp}:{nonce}".encode("utf-8")
        key = hmac.new(
            settings.jwt_secret_key.encode("utf-8"),
            b"classoverflow:submission-wax-seal:v1",
            hashlib.sha256,
        ).digest()
        signature = hmac.new(key, payload, hashlib.sha256).hexdigest()
        return {
            **result,
            "wax_seal_token": f"SEAL-CRIMSON-{nonce}.{signature}",
        }


def verify_wax_seal(
    token: str,
    submission_id: int,
    sha256_hash: str,
    submitted_at: datetime,
) -> bool:
    prefix = "SEAL-CRIMSON-"
    if not token.startswith(prefix) or "." not in token:
        return False
    nonce, signature = token[len(prefix):].rsplit(".", 1)
    if not nonce or len(signature) != 64:
        return False
    timestamp = submitted_at.astimezone(timezone.utc).isoformat(timespec="microseconds")
    payload = f"v1:{submission_id}:{sha256_hash}:{timestamp}:{nonce}".encode("utf-8")
    key = hmac.new(
        settings.jwt_secret_key.encode("utf-8"),
        b"classoverflow:submission-wax-seal:v1",
        hashlib.sha256,
    ).digest()
    expected = hmac.new(key, payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


class CourseMetadataFlyweight:
    def __init__(self, department: str, credit_value: int):
        self.grading_scale = ((90, "A"), (80, "B"), (70, "C"), (60, "D"), (0, "F"))
        self.department_accreditation = f"{department.strip()} accreditation"
        self.credit_value = credit_value


class CourseMetadataFlyweightFactory:
    _instances: dict[tuple[str, int], CourseMetadataFlyweight] = {}

    @classmethod
    def get(cls, department: str, credit_value: int) -> CourseMetadataFlyweight:
        key = (department.casefold(), credit_value)
        if key not in cls._instances:
            cls._instances[key] = CourseMetadataFlyweight(department, credit_value)
        return cls._instances[key]


class AssignmentService:
    @staticmethod
    def _require_database(session: AsyncSession | None) -> None:
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Assignment operations require PostgreSQL storage",
            )

    @staticmethod
    async def require_course_teacher(
        course_id: int,
        user: dict,
        session: AsyncSession,
        *,
        require_active: bool = True,
    ) -> dict:
        if user["role"] != "teacher":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher access required")
        result = await session.execute(
            text(
                "SELECT course_id, teacher_id, is_active FROM public.courses "
                "WHERE course_id = :course_id FOR SHARE"
            ),
            {"course_id": course_id},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
        if row["teacher_id"] != user["user_id"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course owner access required")
        if require_active:
            CourseService.require_course_active(dict(row))
        return dict(row)

    @staticmethod
    async def require_course_access(
        course_id: int,
        user: dict,
        session: AsyncSession,
        *,
        for_write: bool = False,
    ) -> dict:
        if user["role"] == "student":
            result = await session.execute(
                text(
                    "SELECT c.course_id, c.teacher_id, c.is_active, "
                    "EXISTS ("
                    "  SELECT 1 FROM public.enrollments e "
                    "  WHERE e.course_id = c.course_id AND e.student_id = :student_id"
                    ") AS is_enrolled "
                    "FROM public.courses c WHERE c.course_id = :course_id"
                ),
                {"course_id": course_id, "student_id": user["user_id"]},
            )
            row = result.mappings().one_or_none()
            if row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            if not row["is_enrolled"]:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course access required")
            if for_write:
                CourseService.require_course_active(dict(row))
            return {"course_id": row["course_id"], "teacher_id": row["teacher_id"]}

        result = await session.execute(
            text(
                "SELECT course_id, teacher_id, is_active FROM public.courses WHERE course_id = :course_id"
            ),
            {"course_id": course_id},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
        if user["role"] == "teacher":
            allowed = row["teacher_id"] == user["user_id"]
        else:
            allowed = user["role"] == "admin"
        if not allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course access required")
        if for_write:
            CourseService.require_course_active(dict(row))
        return dict(row)

    @staticmethod
    async def create_assignment(
        course_id: int,
        payload,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        AssignmentService._require_database(session)
        await AssignmentService.require_course_teacher(course_id, user, session)
        deadline = payload.deadline
        if deadline is not None:
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=timezone.utc)
            if deadline.astimezone(timezone.utc) <= utc_now():
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Deadline must be in the future")
        try:
            result = await session.execute(
                text(
                    "INSERT INTO public.assignments "
                    "(course_id, title, description, deadline, total_marks, status, created_by) "
                    "VALUES (:course_id, :title, :description, :deadline, :total_marks, :status, :created_by) "
                    "RETURNING assignment_id, course_id, title, description, deadline, total_marks, "
                    "status, created_at, edited_at, audience, weight"
                ),
                {
                    "course_id": course_id,
                    "title": payload.title,
                    "description": payload.description,
                    "deadline": deadline,
                    "total_marks": Decimal(str(payload.total_marks)),
                    "status": payload.status,
                    "created_by": user["user_id"],
                },
            )
            row = dict(result.mappings().one())
            recipients = None
            if payload.student_ids is not None:
                recipients = set(payload.student_ids)
                await AssignmentAudience.replace(
                    session, row["assignment_id"], course_id, recipients
                )
                row["audience"] = "SELECTED"
            serialized = AssignmentService.serialize_assignment(row, None)
            await AssignmentAudience.attach([serialized], session)
            await session.commit()
            if row["status"] == "PUBLISHED":
                spawn_background(
                    AssignmentService._stream_published_assignment_background(
                        row, dict(user), recipients
                    )
                )
            return serialized
        except IntegrityError as exc:
            await session.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment could not be created") from exc

    @staticmethod
    async def update_assignment(
        assignment_id: int,
        payload,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        AssignmentService._require_database(session)
        result = await session.execute(
            text(
                "SELECT * FROM public.assignments "
                "WHERE assignment_id = :assignment_id FOR UPDATE"
            ),
            {"assignment_id": assignment_id},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
        await AssignmentService.require_course_teacher(row["course_id"], user, session)
        values = payload.model_dump(exclude_unset=True)
        change_recipients = "student_ids" in values
        student_ids = values.pop("student_ids", None)
        created_at_update = ""
        if values.get("status") == "PUBLISHED" and row["status"] != "PUBLISHED":
            created_at_update = ", created_at = clock_timestamp()"
        if "deadline" in values and values["deadline"] is not None:
            deadline = values["deadline"]
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=timezone.utc)
            unchanged_deadline = row["deadline"] is not None and (
                deadline.astimezone(timezone.utc)
                == row["deadline"].astimezone(timezone.utc)
            )
            if not unchanged_deadline and deadline.astimezone(timezone.utc) <= utc_now():
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Deadline must be in the future")
            values["deadline"] = deadline
        if "total_marks" in values:
            total_marks = Decimal(str(values["total_marks"]))
            existing_marks = await session.execute(
                text(
                    "SELECT marks_obtained FROM public.submissions "
                    "WHERE assignment_id = :assignment_id FOR UPDATE"
                ),
                {"assignment_id": assignment_id},
            )
            if any(
                mark is not None and Decimal(str(mark)) > total_marks
                for mark in existing_marks.scalars().all()
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Total marks cannot be lower than a grade already awarded",
                )
            values["total_marks"] = total_marks
        added_students: set[int] = set()
        if change_recipients:
            added_students = await AssignmentAudience.replace(
                session, assignment_id, row["course_id"], student_ids
            )
        elif not values:
            serialized = AssignmentService.serialize_assignment(dict(row))
            await AssignmentAudience.attach([serialized], session)
            return serialized
        assignments = "".join(f"{key} = :{key}, " for key in values)
        updated = await session.execute(
            text(
                f"UPDATE public.assignments SET {assignments}edited_at = NOW(){created_at_update} "
                "WHERE assignment_id = :assignment_id "
                "RETURNING *"
            ),
            {**values, "assignment_id": assignment_id},
        )
        saved = updated.mappings().one()
        serialized = AssignmentService.serialize_assignment(dict(saved))
        await AssignmentAudience.attach([serialized], session)
        already_announced = True
        if row["status"] != "PUBLISHED" and saved["status"] == "PUBLISHED":
            announced = await session.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM public.notification_queue "
                    "WHERE event_type = 'ASSIGNMENT_PUBLISHED' AND reference_id = :assignment_id)"
                ),
                {"assignment_id": assignment_id},
            )
            already_announced = announced.scalar_one()
        await session.commit()
        if saved["status"] == "PUBLISHED":
            # The first announcement reaches every recipient; reopening is not a new
            # assignment, so after that only students who were just added hear about it.
            recipients = added_students
            if not already_announced:
                recipients = (
                    None if serialized["student_ids"] is None else set(serialized["student_ids"])
                )
            if recipients is None or recipients:
                spawn_background(
                    AssignmentService._stream_published_assignment_background(
                        dict(saved), dict(user), recipients
                    )
                )
        return serialized

    @staticmethod
    async def delete_assignment(
        assignment_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> None:
        AssignmentService._require_database(session)
        if user["role"] != "teacher":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher access required")

        result = await session.execute(
            text(
                "SELECT course_id FROM public.assignments "
                "WHERE assignment_id = :assignment_id FOR UPDATE"
            ),
            {"assignment_id": assignment_id},
        )
        assignment = result.mappings().one_or_none()
        if assignment is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
        await AssignmentService.require_course_teacher(assignment["course_id"], user, session)

        files_result = await session.execute(
            text(
                "SELECT f.storage_bucket, f.storage_url FROM public.files f "
                "WHERE f.assignment_id = :assignment_id "
                "OR f.submission_id IN ("
                "SELECT s.submission_id FROM public.submissions s "
                "WHERE s.assignment_id = :assignment_id"
                ") FOR UPDATE OF f"
            ),
            {"assignment_id": assignment_id},
        )
        files = [dict(row) for row in files_result.mappings().all()]
        deleted = await session.execute(
            text(
                "DELETE FROM public.assignments "
                "WHERE assignment_id = :assignment_id RETURNING assignment_id"
            ),
            {"assignment_id": assignment_id},
        )
        if deleted.scalar_one_or_none() is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
        await session.commit()

        for file in files:
            try:
                await StorageService.delete_object(
                    file["storage_bucket"] or ASSIGNMENT_STORAGE_BUCKET,
                    file["storage_url"],
                )
            except HTTPException as exc:
                logger.exception(
                    "Could not remove file %s while deleting assignment %s",
                    file["storage_url"],
                    assignment_id,
                )
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="The assignment and student work were deleted, but a stored file could not be removed.",
                ) from exc

    @staticmethod
    async def _stream_published_assignment_background(
        assignment: dict,
        author: dict,
        student_ids: set[int] | None = None,
    ) -> None:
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
                await AssignmentService._stream_published_assignment(
                    assignment, author, bg_session, student_ids
                )
        except Exception as exc:
            logger.warning(
                "Background streaming failed for assignment %s: %s",
                assignment.get("assignment_id"),
                exc,
            )

    @staticmethod
    async def _stream_published_assignment(
        assignment: dict,
        author: dict,
        session: AsyncSession,
        student_ids: set[int] | None = None,
    ) -> None:
        try:
            from app.repositories.streaming_repository import StreamingRepository
            from app.services.streaming.payload_factory import StreamingEvent
            from app.services.streaming.service import StreamingService

            course_id = assignment["course_id"]
            course = await StreamingRepository(session).get_course_summary(course_id)
            course_code = (course or {}).get("course_code") or f"COURSE-{course_id}"
            course_name = (course or {}).get("course_name") or course_code
            event = StreamingEvent(
                course_id=course_id,
                course_code=course_code,
                course_name=course_name,
                event_type="ASSIGNMENT_PUBLISHED",
                reference_id=assignment.get("assignment_id"),
                title=assignment["title"],
                content=assignment.get("description") or "A new assignment has been published.",
                author_name=author.get("email", "Instructor"),
                triggered_by_user=author.get("user_id"),
                deadline=assignment.get("deadline"),
                total_marks=str(assignment.get("total_marks")) if assignment.get("total_marks") is not None else None,
            )
            await StreamingService.stream_course_event(
                event, author=author, session=session, student_ids=student_ids
            )
        except Exception as exc:
            logger.warning("Failed to stream assignment %s: %s", assignment.get("assignment_id"), exc)

    @staticmethod
    async def list_assignments(
        course_id: int,
        user: dict,
        session: AsyncSession | None,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict]:
        items, _ = await AssignmentService.list_assignments_page(
            course_id,
            user,
            session,
            limit=limit,
            offset=offset,
        )
        return items

    @staticmethod
    async def list_assignments_page(
        course_id: int,
        user: dict,
        session: AsyncSession | None,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> tuple[list[dict], bool]:
        AssignmentService._require_database(session)
        await AssignmentService.require_course_access(course_id, user, session)
        pagination_sql = " LIMIT :fetch_limit OFFSET :offset" if limit is not None else ""
        page_params = {"fetch_limit": limit + 1, "offset": offset} if limit is not None else {}

        if user["role"] == "student":
            result = await session.execute(
                text(
                    "SELECT a.*, s.submission_id, s.status AS submission_status, s.submitted_at, "
                    "s.wax_seal_token, NULL::CHAR(64) AS sha256_hash, "
                    "s.marks_obtained, s.feedback "
                    "FROM public.assignments a "
                    "LEFT JOIN LATERAL ("
                    "SELECT s.submission_id, s.status, s.submitted_at, s.wax_seal_token, "
                    "s.marks_obtained, s.feedback "
                    "FROM public.submissions s "
                    "WHERE s.assignment_id = a.assignment_id AND s.student_id = :student_id "
                    "ORDER BY s.attempt_number DESC, s.submission_id DESC LIMIT 1"
                    ") s ON TRUE "
                    "WHERE a.course_id = :course_id "
                    "AND (a.status = 'PUBLISHED' OR a.status = 'CLOSED') "
                    f"AND {assigned_to(':student_id')} "
                    f"ORDER BY a.created_at DESC, a.assignment_id DESC{pagination_sql}"
                ),
                {"course_id": course_id, "student_id": user["user_id"], **page_params},
            )
        else:
            result = await session.execute(
                text(
                    "SELECT a.*, NULL::INTEGER AS submission_id, NULL::VARCHAR AS submission_status, "
                    "NULL::TIMESTAMPTZ AS submitted_at, NULL::VARCHAR AS wax_seal_token, "
                    "NULL::CHAR(64) AS sha256_hash, NULL::DECIMAL AS marks_obtained, NULL::TEXT AS feedback "
                    "FROM public.assignments a "
                    "WHERE a.course_id = :course_id "
                    f"ORDER BY a.created_at DESC, a.assignment_id DESC{pagination_sql}"
                ),
                {"course_id": course_id, **page_params},
            )
        raw_rows = result.mappings().all()
        has_more = False
        if limit is not None and len(raw_rows) > limit:
            has_more = True
            raw_rows = raw_rows[:limit]

        include_submission = user["role"] == "student"
        assignments = [
            AssignmentService.serialize_assignment(dict(row), row if include_submission else None)
            for row in raw_rows
        ]
        assignments = await AssignmentService.attach_assignment_resources(assignments, session)

        if user["role"] == "teacher" and assignments:
            await AssignmentAudience.attach(assignments, session)
            assignment_ids = [item["assignment_id"] for item in assignments]
            summary_result = await session.execute(
                text(
                    "WITH enrolled AS ("
                    "  SELECT student_id FROM public.enrollments WHERE course_id = :course_id"
                    "), "
                    "latest AS ("
                    "  SELECT DISTINCT ON (s.assignment_id, s.student_id) "
                    "         s.assignment_id, s.student_id, s.status "
                    "  FROM public.submissions s "
                    "  JOIN enrolled e ON e.student_id = s.student_id "
                    "  WHERE s.assignment_id IN :assignment_ids "
                    "  ORDER BY s.assignment_id, s.student_id, s.attempt_number DESC, s.submission_id DESC"
                    ") "
                    "SELECT a.assignment_id, COUNT(e.student_id)::int AS total_students, "
                    "       COALESCE(COUNT(l.student_id) FILTER (WHERE l.status = 'SUBMITTED'), 0)::int AS submitted, "
                    "       COALESCE(COUNT(l.student_id) FILTER (WHERE l.status = 'GRADED'), 0)::int AS graded "
                    "FROM public.assignments a "
                    f"LEFT JOIN enrolled e ON {assigned_to('e.student_id')} "
                    "LEFT JOIN latest l ON l.assignment_id = a.assignment_id "
                    "AND l.student_id = e.student_id "
                    "WHERE a.assignment_id IN :assignment_ids "
                    "GROUP BY a.assignment_id"
                ).bindparams(bindparam("assignment_ids", expanding=True)),
                {"course_id": course_id, "assignment_ids": assignment_ids},
            )
            summaries: dict[int, dict] = {}
            for row in summary_result.mappings().all():
                total_students = int(row["total_students"])
                submitted = int(row["submitted"])
                graded = int(row["graded"])
                summaries[row["assignment_id"]] = {
                    "total_students": total_students,
                    "submitted": submitted,
                    "graded": graded,
                    "unsubmitted": max(0, total_students - submitted - graded),
                }
            for item in assignments:
                item["submission_summary"] = summaries.get(
                    item["assignment_id"],
                    {"total_students": 0, "submitted": 0, "graded": 0, "unsubmitted": 0},
                )

        return assignments, has_more

    @staticmethod
    async def list_my_upcoming(
        user: dict,
        session: AsyncSession | None,
        *,
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[dict], bool]:
        if user["role"] != "student":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only students can view personal to-do items",
            )
        AssignmentService._require_database(session)
        result = await session.execute(
            text(
                "SELECT item_type, assignment_id, quiz_id, course_id, course_code, course_name, "
                "       title, deadline, start_time, duration_minutes, total_marks, status, created_at, "
                "       submission_status, marks_obtained, submitted_at "
                "FROM ("
                "  SELECT 'ASSIGNMENT'::text AS item_type, a.assignment_id, NULL::integer AS quiz_id, "
                "         a.course_id, c.course_code, c.course_name, a.title, a.deadline, "
                "         NULL::timestamptz AS start_time, NULL::integer AS duration_minutes, "
                "         a.total_marks, a.status::text AS status, a.created_at, "
                "         s.status::text AS submission_status, s.marks_obtained, s.submitted_at "
                "  FROM public.enrollments e "
                "  JOIN public.courses c ON c.course_id = e.course_id "
                "  JOIN public.assignments a ON a.course_id = e.course_id "
                "  LEFT JOIN LATERAL ("
                "    SELECT s.status, s.marks_obtained, s.submitted_at "
                "    FROM public.submissions s "
                "    WHERE s.assignment_id = a.assignment_id AND s.student_id = :student_id "
                "    ORDER BY s.attempt_number DESC, s.submission_id DESC LIMIT 1"
                "  ) s ON TRUE "
                "  WHERE e.student_id = :student_id AND a.status IN ('PUBLISHED', 'CLOSED') "
                f"    AND {assigned_to(':student_id')} "
                "  UNION ALL "
                "  SELECT 'QUIZ'::text AS item_type, NULL::integer AS assignment_id, q.quiz_id, "
                "         q.course_id, c.course_code, c.course_name, q.title, q.end_time AS deadline, "
                "         q.start_time, q.duration_minutes, q.total_marks, q.status::text AS status, q.created_at, "
                "         CASE WHEN qa.submitted_at IS NOT NULL THEN qa.attempt_status "
                "              WHEN qa.attempt_id IS NOT NULL THEN 'IN_PROGRESS' "
                "              ELSE NULL END::text AS submission_status, "
                "         qa.score AS marks_obtained, qa.submitted_at "
                "  FROM public.enrollments e "
                "  JOIN public.courses c ON c.course_id = e.course_id "
                "  JOIN public.quizzes q ON q.course_id = e.course_id "
                "  LEFT JOIN public.quiz_attempts qa "
                "    ON qa.quiz_id = q.quiz_id AND qa.student_id = :student_id "
                "  WHERE e.student_id = :student_id AND q.status IN ('PUBLISHED', 'CLOSED')"
                ") AS upcoming "
                "ORDER BY created_at DESC, item_type, "
                "         COALESCE(assignment_id, quiz_id) DESC "
                "LIMIT :fetch_limit OFFSET :offset"
            ),
            {"student_id": user["user_id"], "fetch_limit": limit + 1, "offset": offset},
        )
        rows = [dict(row) for row in result.mappings().all()]
        has_more = len(rows) > limit
        rows = rows[:limit]
        for row in rows:
            if row.get("total_marks") is not None:
                row["total_marks"] = float(row["total_marks"])
            if row.get("marks_obtained") is not None:
                row["marks_obtained"] = float(row["marks_obtained"])
        return rows, has_more

    @staticmethod
    def serialize_assignment(row: dict, detail_row: dict | None = None) -> dict:
        data = dict(row)
        data.pop("created_by", None)
        data["attachments"] = []
        data["total_marks"] = float(data["total_marks"]) if data.get("total_marks") is not None else None
        data["marks_obtained"] = float(data["marks_obtained"]) if data.get("marks_obtained") is not None else None
        if data.get("weight") is not None:
            data["weight"] = float(data["weight"])
        if detail_row is not None:
            digest = str(detail_row["sha256_hash"]).strip() if detail_row.get("sha256_hash") else None
            submission_status = detail_row.get("submission_status")
            data["submission"] = {
                "submission_id": detail_row.get("submission_id"),
                "status": submission_status,
                "submitted_at": detail_row.get("submitted_at"),
                "sha256_hash": digest,
                "wax_seal_token": detail_row.get("wax_seal_token"),
                "wax_seal_signature_valid": False,
                "marks_obtained": (
                    float(detail_row["marks_obtained"])
                    if detail_row.get("marks_obtained") is not None else None
                ),
                "feedback": detail_row.get("feedback"),
            }
        return data

    @staticmethod
    async def fetch_submission_files(
        session: AsyncSession,
        submission_ids: Sequence[int],
    ) -> dict[int, list[dict]]:
        if not submission_ids:
            return {}
        parameters = {f"id_{index}": value for index, value in enumerate(submission_ids)}
        ids_sql = ", ".join(f":id_{index}" for index in range(len(submission_ids)))
        result = await session.execute(
            text(
                "SELECT file_id, submission_id, file_name, file_size, mime_type, "
                "sha256_hash, storage_bucket, storage_url "
                "FROM public.files WHERE category = 'Assignment_submission' "
                f"AND submission_id IN ({ids_sql}) ORDER BY file_id"
            ),
            parameters,
        )
        files_by_submission: dict[int, list[dict]] = {}
        for item in result.mappings().all():
            row = dict(item)
            files_by_submission.setdefault(row["submission_id"], []).append(row)
        return files_by_submission

    @staticmethod
    def public_file_metadata(file_row: dict) -> dict:
        return {
            "file_id": file_row["file_id"],
            "file_name": file_row["file_name"],
            "file_size": file_row["file_size"],
            "mime_type": file_row["mime_type"],
            "sha256_hash": str(file_row["sha256_hash"]).strip() if file_row.get("sha256_hash") else None,
        }

    @staticmethod
    async def attach_submission_files(
        submissions: list[dict],
        session: AsyncSession,
        files_by_submission: dict[int, list[dict]] | None = None,
        *,
        hide_unsubmitted_files: bool = False,
    ) -> list[dict]:
        if files_by_submission is None:
            files_by_submission = await AssignmentService.fetch_submission_files(
                session,
                [
                    item["submission_id"]
                    for item in submissions
                    if item.get("submission_id") is not None
                    and not (
                        hide_unsubmitted_files
                        and item.get("status") == "UNSUBMITTED"
                    )
                ],
            )
        for submission in submissions:
            submission_id = submission.get("submission_id")
            files = (
                []
                if submission_id is None
                or (hide_unsubmitted_files and submission["status"] == "UNSUBMITTED")
                else files_by_submission.get(submission_id, [])
            )
            submission["files"] = [AssignmentService.public_file_metadata(item) for item in files]
            if files:
                _, manifest_hash = await AssignmentService.build_submission_manifest(
                    files,
                    verify_contents=False,
                )
            else:
                manifest_hash = None
            submission["sha256_hash"] = manifest_hash
            submission["wax_seal_signature_valid"] = bool(
                submission_id is not None
                and submission["status"] in ("SUBMITTED", "GRADED")
                and manifest_hash
                and submission.get("wax_seal_token")
                and submission.get("submitted_at")
                and verify_wax_seal(
                    submission["wax_seal_token"],
                    submission_id,
                    manifest_hash,
                    submission["submitted_at"],
                )
            )
            submission["legacy_override_available"] = bool(
                submission["status"] in ("SUBMITTED", "GRADED")
                and submission.get("wax_seal_token") is None
            )
        return submissions

    @staticmethod
    async def attach_assignment_resources(
        assignments: list[dict],
        session: AsyncSession,
    ) -> list[dict]:
        assignment_ids = [item["assignment_id"] for item in assignments]
        if not assignment_ids:
            return assignments
        assignment_params = {f"a_{index}": value for index, value in enumerate(assignment_ids)}
        assignment_ids_sql = ", ".join(f":a_{index}" for index in range(len(assignment_ids)))
        attachment_result = await session.execute(
            text(
                "SELECT file_id, assignment_id, file_name, file_size, mime_type "
                "FROM public.files WHERE category = 'Assignment_attachment' "
                f"AND assignment_id IN ({assignment_ids_sql}) ORDER BY file_id"
            ),
            assignment_params,
        )
        attachments_by_assignment: dict[int, list[dict]] = {}
        for item in attachment_result.mappings().all():
            row = dict(item)
            attachments_by_assignment.setdefault(row["assignment_id"], []).append(
                AssignmentService.public_file_metadata(row)
            )

        submission_ids = [
            item["submission"]["submission_id"]
            for item in assignments
            if isinstance(item.get("submission"), dict) and item["submission"].get("submission_id") is not None
        ]
        files_by_submission = await AssignmentService.fetch_submission_files(session, submission_ids)
        for assignment in assignments:
            assignment["attachments"] = attachments_by_assignment.get(assignment["assignment_id"], [])
            submission = assignment.get("submission")
            if not isinstance(submission, dict) or submission.get("submission_id") is None:
                continue
            await AssignmentService.attach_submission_files(
                [submission],
                session,
                files_by_submission,
            )
        return assignments

    @staticmethod
    async def build_submission_manifest(
        files: Sequence[dict],
        *,
        verify_contents: bool,
        require_stored_hash: bool = True,
        content_sink: dict[int, bytes] | None = None,
    ) -> tuple[bytes, str | None]:
        """Build the signed manifest for a submission's files.

        With ``verify_contents`` every file is downloaded and re-hashed. Downloads run
        concurrently (they used to run one after another, so multiple files cost multiple round trips).
        When ``content_sink`` is given, the verified bytes are stored in it keyed by file_id
        so callers that go on to serve the files do not download them a second time.
        """
        if not files:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Submission has no attached files",
            )
        sorted_files = sorted(files, key=lambda row: row["file_id"])
        downloaded: dict[int, bytes] = {}
        if verify_contents:
            if any(not item.get("storage_url") for item in sorted_files):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Submission evidence is unavailable",
                )
            contents = await asyncio.gather(
                *(
                    StorageService.download_object(
                        item.get("storage_bucket") or ASSIGNMENT_STORAGE_BUCKET,
                        item["storage_url"],
                        max_bytes=settings.submission_max_file_size_bytes,
                    )
                    for item in sorted_files
                )
            )
            downloaded = {
                item["file_id"]: content for item, content in zip(sorted_files, contents)
            }
        entries = []
        for item in sorted_files:
            stored_hash = str(item["sha256_hash"]).strip() if item.get("sha256_hash") else None
            if verify_contents:
                content = downloaded[item["file_id"]]
                if item.get("file_size") is not None and len(content) != item["file_size"]:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Submission file size does not match its stored metadata",
                    )
                actual_hash = await asyncio.to_thread(sha256_hex, content)
                if stored_hash is not None and actual_hash != stored_hash:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Submission file failed integrity verification",
                    )
                if require_stored_hash and stored_hash is None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Submission file hash is unavailable",
                    )
                digest = actual_hash
            else:
                if stored_hash is None:
                    return b"", None
                digest = stored_hash
            entries.append({
                "file_id": item["file_id"],
                "file_name": item["file_name"],
                "sha256_hash": digest,
            })
        manifest = json.dumps(
            entries,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        if content_sink is not None:
            content_sink.update(downloaded)
        return manifest, hashlib.sha256(manifest).hexdigest()

    @staticmethod
    async def verify_submission_evidence(
        submission_id: int,
        submitted_at: datetime | None,
        wax_seal_token: str | None,
        files: Sequence[dict],
        content_sink: dict[int, bytes] | None = None,
    ) -> None:
        if not submitted_at or not wax_seal_token or not files:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Submission evidence is incomplete",
            )
        _, manifest_hash = await AssignmentService.build_submission_manifest(
            files,
            verify_contents=True,
            content_sink=content_sink,
        )
        if manifest_hash is None or not verify_wax_seal(
            wax_seal_token,
            submission_id,
            manifest_hash,
            submitted_at,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Submission evidence failed integrity verification",
            )

    @staticmethod
    async def verify_legacy_submission_files(
        files: Sequence[dict],
        content_sink: dict[int, bytes] | None = None,
    ) -> None:
        if not files:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Legacy submission file is unavailable",
            )
        await AssignmentService.build_submission_manifest(
            files,
            verify_contents=True,
            require_stored_hash=False,
            content_sink=content_sink,
        )

    @staticmethod
    async def validate_assignment_file_upload(
        file: UploadFile,
        max_bytes: int,
    ) -> dict:
        started = time.monotonic()
        if not file.filename:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Filename is required")
        original_name = file.filename
        safe_name = os.path.basename(original_name).replace("\x00", "")
        if safe_name != original_name or "/" in original_name or "\\" in original_name:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unsafe filename")

        chunks = []
        remaining = max_bytes + 1
        while remaining > 0:
            chunk = await file.read(min(1024 * 1024, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        content = b"".join(chunks)
        if not content:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Empty files are not allowed")
        if len(content) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Assignment files exceed the configured size limit",
            )
        extension = Path(safe_name).suffix.casefold()
        mime_type = ASSIGNMENT_FILE_TYPES.get(extension)
        if mime_type is None:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Use PDF, JPEG, PNG, DOCX, PPTX, or ZIP files",
            )

        page_count = None
        if extension == ".pdf":
            if not content.startswith(b"%PDF-"):
                raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Invalid PDF file")
            try:
                page_count = await asyncio.to_thread(
                    lambda: len(PdfReader(io.BytesIO(content), strict=True).pages)
                )
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="PDF is corrupted or malformed",
                ) from exc
            if page_count < 1:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="PDF must contain at least one page",
                )
        elif extension in (".jpg", ".jpeg") and not content.startswith(b"\xff\xd8\xff"):
            raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Invalid JPEG file")
        elif extension == ".png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Invalid PNG file")
        elif extension in (".zip", ".docx", ".pptx"):
            try:
                with zipfile.ZipFile(io.BytesIO(content)) as archive:
                    members = set(archive.namelist())
            except (OSError, zipfile.BadZipFile) as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Invalid ZIP-based file",
                ) from exc
            required_member = {
                ".docx": "word/document.xml",
                ".pptx": "ppt/presentation.xml",
            }.get(extension)
            if not members or (required_member and required_member not in members):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="ZIP archive is empty or the Office document is malformed",
                )

        return {
            "content": content,
            "file_name": safe_name,
            "mime_type": mime_type,
            "file_size": len(content),
            "sha256_hash": await asyncio.to_thread(sha256_hex, content),
            "page_count": page_count,
            "processing_time": f"{time.monotonic() - started:.3f}s",
        }

    @staticmethod
    async def validate_assignment_uploads(
        files: Sequence[UploadFile],
        existing_count: int = 0,
        existing_size: int = 0,
    ) -> list[dict]:
        if not files:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Select at least one file")
        if existing_count + len(files) > settings.assignment_max_upload_files:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"An assignment accepts up to {settings.assignment_max_upload_files} files",
            )
        total_size = existing_size
        if total_size > settings.assignment_max_total_file_size_bytes:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Existing files exceed the assignment's total upload limit",
            )

        validated = []
        for file in files:
            remaining_total = settings.assignment_max_total_file_size_bytes - total_size
            max_bytes = min(settings.submission_max_file_size_bytes, remaining_total)
            if max_bytes <= 0:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="Combined files exceed the configured total upload limit",
                )
            item = await AssignmentService.validate_assignment_file_upload(file, max_bytes)
            total_size += item["file_size"]
            validated.append(item)
        return validated

    @staticmethod
    async def validate_pdf_upload(file: UploadFile) -> tuple[bytes, int, str]:
        item = await AssignmentService.validate_assignment_file_upload(
            file,
            settings.submission_max_file_size_bytes,
        )
        if item["mime_type"] != "application/pdf":
            raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="A PDF is required")
        return item["content"], item["page_count"], item["processing_time"]

    @staticmethod
    def _require_assigned(is_assigned: bool | None) -> None:
        """None: not enrolled. False: enrolled, but the assignment is for other students."""
        if is_assigned is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course enrollment required")
        if not is_assigned:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    @staticmethod
    async def assert_submission_access(
        assignment_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> None:
        AssignmentService._require_database(session)
        if user["role"] != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
        assignment = await session.execute(
            text(
                "SELECT a.assignment_id, a.course_id, a.deadline, a.status, c.is_active, "
                "clock_timestamp() AS db_now "
                "FROM public.assignments a JOIN public.courses c ON c.course_id = a.course_id "
                "WHERE a.assignment_id = :assignment_id"
            ),
            {"assignment_id": assignment_id},
        )
        assignment_row = assignment.mappings().one_or_none()
        if assignment_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
        CourseService.require_course_active(dict(assignment_row))
        if assignment_row["status"] != "PUBLISHED":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment is not accepting submissions")
        enrollment = await session.execute(
            text(
                f"SELECT {assigned_to('e.student_id')} "
                "FROM public.enrollments e "
                "JOIN public.assignments a ON a.course_id = e.course_id "
                "WHERE a.assignment_id = :assignment_id AND e.student_id = :student_id"
            ),
            {"assignment_id": assignment_id, "student_id": user["user_id"]},
        )
        AssignmentService._require_assigned(enrollment.scalar_one_or_none())
        deadline = assignment_row["deadline"]
        if deadline is not None and assignment_row["db_now"] > deadline:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment deadline has passed")

    @staticmethod
    async def upload_submission(
        assignment_id: int,
        files: Sequence[UploadFile],
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        await AssignmentService.assert_submission_access(assignment_id, user, session)

        validated_files = await AssignmentService.validate_assignment_uploads(files)

        staged_files = []
        for item in validated_files:
            extension = Path(item["file_name"]).suffix.lower()
            staged = {
                **item,
                "object_key": f"{uuid.uuid4().hex}{extension}",
            }
            staged_files.append(staged)

        uploaded_object_keys = []
        try:
            locked_assignment = await session.execute(
                text(
                    "SELECT a.assignment_id, a.course_id, a.deadline, a.status, c.is_active, "
                    "clock_timestamp() AS db_now "
                    "FROM public.assignments a JOIN public.courses c ON c.course_id = a.course_id "
                    "WHERE a.assignment_id = :assignment_id FOR SHARE OF a, c"
                ),
                {"assignment_id": assignment_id},
            )
            current_assignment = locked_assignment.mappings().one_or_none()
            if current_assignment is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
            CourseService.require_course_active(dict(current_assignment))
            if current_assignment["status"] != "PUBLISHED":
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment is not accepting submissions")
            deadline = current_assignment["deadline"]
            if deadline is not None and current_assignment["db_now"] > deadline:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment deadline has passed")

            enrollment = await session.execute(
                text(
                    f"SELECT {assigned_to('e.student_id')} "
                    "FROM public.enrollments e "
                    "JOIN public.assignments a ON a.course_id = e.course_id "
                    "WHERE a.assignment_id = :assignment_id AND e.student_id = :student_id "
                    "FOR SHARE OF e"
                ),
                {"assignment_id": assignment_id, "student_id": user["user_id"]},
            )
            AssignmentService._require_assigned(enrollment.scalar_one_or_none())

            await session.execute(
                text("SELECT pg_advisory_xact_lock(:assignment_id, :student_id)"),
                {"assignment_id": assignment_id, "student_id": user["user_id"]},
            )
            submission_result = await session.execute(
                text(
                    "SELECT submission_id, status FROM public.submissions "
                    "WHERE assignment_id = :assignment_id AND student_id = :student_id "
                    "ORDER BY attempt_number DESC, submission_id DESC LIMIT 1 FOR UPDATE"
                ),
                {"assignment_id": assignment_id, "student_id": user["user_id"]},
            )
            submission_row = submission_result.mappings().one_or_none()
            if submission_row is None:
                submission_insert = await session.execute(
                    text(
                        "INSERT INTO public.submissions "
                        "(assignment_id, student_id, attempt_number, status, submitted_at, unsubmitted_at) "
                        "VALUES (:assignment_id, :student_id, 1, 'UNSUBMITTED', NOW(), NOW()) "
                        "RETURNING submission_id"
                    ),
                    {"assignment_id": assignment_id, "student_id": user["user_id"]},
                )
                submission_id = submission_insert.scalar_one()
            else:
                try:
                    get_submission_state(submission_row["status"]).upload(
                        deadline, current_assignment["db_now"]
                    )
                except ValueError as exc:
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
                submission_id = submission_row["submission_id"]

            existing_files = await session.execute(
                text(
                    "SELECT COUNT(*) AS file_count, COALESCE(SUM(file_size), 0) AS total_size "
                    "FROM public.files WHERE submission_id = :submission_id "
                    "AND category = 'Assignment_submission'"
                ),
                {"submission_id": submission_id},
            )
            existing_stats = existing_files.mappings().one()
            new_total = sum(item["file_size"] for item in staged_files)
            if (
                existing_stats["file_count"] + len(staged_files) > settings.assignment_max_upload_files
                or existing_stats["total_size"] + new_total > settings.assignment_max_total_file_size_bytes
            ):
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=(
                        f"Submission would exceed the {settings.assignment_max_upload_files}-file "
                        f"or {settings.assignment_max_total_file_size_bytes // (1024 * 1024)} MB combined limit"
                    ),
                )

            await AssignmentService.upload_staged_objects(staged_files, uploaded_object_keys)
            for item in staged_files:
                file_result = await session.execute(
                    text(
                        "INSERT INTO public.files "
                        "(course_id, category, submission_id, uploaded_by_student, file_name, "
                        "storage_bucket, storage_url, mime_type, file_size, is_private, sha256_hash) "
                        "VALUES (:course_id, 'Assignment_submission', :submission_id, :student_id, "
                        ":file_name, :storage_bucket, :storage_url, :mime_type, "
                        ":file_size, TRUE, :sha256_hash) "
                        "RETURNING file_id"
                    ),
                    {
                        "course_id": current_assignment["course_id"],
                        "submission_id": submission_id,
                        "student_id": user["user_id"],
                        "file_name": item["file_name"],
                        "storage_bucket": item.get("storage_bucket") or ASSIGNMENT_STORAGE_BUCKET,
                        "storage_url": item["object_key"],
                        "mime_type": item["mime_type"],
                        "file_size": item["file_size"],
                        "sha256_hash": item["sha256_hash"],
                    },
                )
                item["file_id"] = file_result.scalar_one()
            final_clock = await session.execute(text("SELECT clock_timestamp()"))
            if deadline is not None and final_clock.scalar_one() > deadline:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment deadline has passed")
            await session.commit()
        except Exception:
            await session.rollback()
            for object in uploaded_object_keys:
                try:
                    await StorageService.delete_object(object["bucket"], object["object_key"])
                except Exception:
                    logger.exception("Could not clean up uncommitted object %s", object["object_key"])
            raise

        response = {
            "submission_id": submission_id,
            "files": [
                {
                    "file_id": item["file_id"],
                    "file_name": item["file_name"],
                    "file_size": item["file_size"],
                    "mime_type": item["mime_type"],
                    "sha256_hash": item["sha256_hash"],
                }
                for item in staged_files
            ],
            "status": "UNSUBMITTED",
        }
        if len(staged_files) == 1:
            response.update({
                key: value
                for key, value in response["files"][0].items()
                if key != "sha256_hash"
            })
        return response

    @staticmethod
    async def upload_assignment_attachments(
        assignment_id: int,
        files: Sequence[UploadFile],
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        AssignmentService._require_database(session)
        if user["role"] != "teacher":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher access required")
        if not files:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Select at least one file")

        staged_files: list[dict] = []
        uploaded_object_keys = []
        try:
            assignment_result = await session.execute(
                text(
                    "SELECT assignment_id, course_id FROM public.assignments "
                    "WHERE assignment_id = :assignment_id FOR UPDATE"
                ),
                {"assignment_id": assignment_id},
            )
            assignment = assignment_result.mappings().one_or_none()
            if assignment is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
            await AssignmentService.require_course_teacher(assignment["course_id"], user, session)
            existing_result = await session.execute(
                text(
                    "SELECT COUNT(*) AS file_count, COALESCE(SUM(file_size), 0) AS total_size "
                    "FROM public.files WHERE assignment_id = :assignment_id "
                    "AND category = 'Assignment_attachment'"
                ),
                {"assignment_id": assignment_id},
            )
            existing = existing_result.mappings().one()
            validated_files = await AssignmentService.validate_assignment_uploads(
                files,
                existing_count=existing["file_count"],
                existing_size=existing["total_size"],
            )
            for item in validated_files:
                extension = Path(item["file_name"]).suffix.lower()
                item["object_key"] = f"{uuid.uuid4().hex}{extension}"
                staged_files.append(item)

            await AssignmentService.upload_staged_objects(staged_files, uploaded_object_keys)
            for item in staged_files:
                inserted = await session.execute(
                    text(
                        "INSERT INTO public.files "
                        "(course_id, category, assignment_id, uploaded_by_teacher, file_name, "
                        "storage_bucket, storage_url, mime_type, file_size, is_private, sha256_hash) "
                        "VALUES (:course_id, 'Assignment_attachment', :assignment_id, :teacher_id, "
                        ":file_name, :storage_bucket, :storage_url, :mime_type, "
                        ":file_size, TRUE, :sha256_hash) RETURNING file_id"
                    ),
                    {
                        "course_id": assignment["course_id"],
                        "assignment_id": assignment_id,
                        "teacher_id": user["user_id"],
                        "file_name": item["file_name"],
                        "storage_bucket": item.get("storage_bucket") or ASSIGNMENT_STORAGE_BUCKET,
                        "storage_url": item["object_key"],
                        "mime_type": item["mime_type"],
                        "file_size": item["file_size"],
                        "sha256_hash": item["sha256_hash"],
                    },
                )
                item["file_id"] = inserted.scalar_one()
            await session.commit()
        except Exception:
            await session.rollback()
            for object in uploaded_object_keys:
                try:
                    await StorageService.delete_object(object["bucket"], object["object_key"])
                except Exception:
                    logger.exception("Could not clean up uncommitted object %s", object["object_key"])
            raise

        return [AssignmentService.public_file_metadata(item) for item in staged_files]

    @staticmethod
    async def upload_staged_objects(staged_files: Sequence[dict], uploaded_object_keys: list[dict]) -> None:
        """Upload every staged file concurrently, falling back to B2 only for capacity failures.

        Each successful upload is recorded with provider and object metadata so the caller's
        rollback path can clean up only the newly created storage object.
        """

        async def upload(item: dict) -> None:
            stored = await StorageService.upload_object(
                ASSIGNMENT_STORAGE_BUCKET,
                item["object_key"],
                item["content"],
                item["mime_type"],
            )
            item["storage_provider"] = stored.provider
            item["storage_bucket"] = stored.bucket
            item["object_key"] = stored.object_key
            uploaded_object_keys.append(
                {"bucket": stored.bucket, "object_key": stored.object_key}
            )

        results = await asyncio.gather(
            *(upload(item) for item in staged_files),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result

    @staticmethod
    async def read_private_file(file_row: dict) -> bytes:
        object_key = file_row.get("storage_url")
        if not object_key:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Private file is unavailable")
        max_bytes = min(
            int(file_row.get("file_size") or settings.assignment_max_total_file_size_bytes),
            settings.submission_max_file_size_bytes,
        )
        content = await StorageService.download_object(
            file_row.get("storage_bucket") or ASSIGNMENT_STORAGE_BUCKET,
            object_key,
            max_bytes=max_bytes,
        )
        if file_row.get("file_size") is not None and len(content) != file_row["file_size"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Stored file size does not match its database metadata.",
            )
        return content

    @staticmethod
    def private_file_headers(file_name: str) -> dict[str, str]:
        return {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(file_name, safe='')}"}

    @staticmethod
    async def download_assignment_attachment(
        assignment_id: int,
        file_id: int,
        user: dict,
        session: AsyncSession | None,
    ):
        from fastapi.responses import Response

        AssignmentService._require_database(session)
        result = await session.execute(
            text(
                f"SELECT {assigned_to(':user_id')} AS is_assigned, "
                "a.course_id, a.status, f.file_id, f.file_name, f.storage_bucket, "
                "f.storage_url, f.mime_type, f.file_size, f.sha256_hash "
                "FROM public.assignments a JOIN public.files f ON f.assignment_id = a.assignment_id "
                "WHERE a.assignment_id = :assignment_id AND f.file_id = :file_id "
                "AND f.category = 'Assignment_attachment'"
            ),
            {"assignment_id": assignment_id, "file_id": file_id, "user_id": user["user_id"]},
        )
        file_row = result.mappings().one_or_none()
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment attachment not found")
        await AssignmentService.require_course_access(file_row["course_id"], user, session)
        if user["role"] == "student" and (
            file_row["status"] not in {"PUBLISHED", "CLOSED"} or not file_row["is_assigned"]
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment attachment not found")
        file_content = await AssignmentService.read_private_file(dict(file_row))
        stored_hash = str(file_row["sha256_hash"]).strip() if file_row["sha256_hash"] else None
        if stored_hash and hashlib.sha256(file_content).hexdigest() != stored_hash:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment attachment failed integrity verification")
        return Response(
            content=file_content,
            media_type=file_row["mime_type"],
            headers=AssignmentService.private_file_headers(file_row["file_name"]),
        )

    @staticmethod
    async def delete_submission_file(
        submission_id: int,
        file_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        AssignmentService._require_database(session)
        if user["role"] != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
        identity_result = await session.execute(
            text(
                "SELECT assignment_id FROM public.submissions "
                "WHERE submission_id = :submission_id AND student_id = :student_id"
            ),
            {"submission_id": submission_id, "student_id": user["user_id"]},
        )
        identity = identity_result.mappings().one_or_none()
        if identity is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
        assignment_result = await session.execute(
            text(
                "SELECT a.course_id, a.deadline, a.status, c.is_active "
                "FROM public.assignments a JOIN public.courses c ON c.course_id = a.course_id "
                "WHERE a.assignment_id = :assignment_id FOR SHARE OF a, c"
            ),
            {"assignment_id": identity["assignment_id"]},
        )
        assignment = assignment_result.mappings().one_or_none()
        if assignment is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
        CourseService.require_course_active(dict(assignment))
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:assignment_id, :student_id)"),
            {"assignment_id": identity["assignment_id"], "student_id": user["user_id"]},
        )
        submission_result = await session.execute(
            text(
                "SELECT s.assignment_id, s.student_id, s.status "
                "FROM public.submissions s "
                "WHERE s.submission_id = :submission_id AND s.student_id = :student_id "
                "FOR UPDATE"
            ),
            {"submission_id": submission_id, "student_id": user["user_id"]},
        )
        submission = submission_result.mappings().one_or_none()
        if submission is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
        if submission["status"] != "UNSUBMITTED":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Turned-in work cannot be removed")
        if assignment["status"] != "PUBLISHED":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment is not accepting submissions")
        deadline_check = await session.execute(text("SELECT clock_timestamp()"))
        if (
            assignment["deadline"] is not None
            and deadline_check.scalar_one() > assignment["deadline"]
        ):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment deadline has passed")

        file_result = await session.execute(
            text(
                "SELECT file_id, storage_bucket, storage_url FROM public.files "
                "WHERE file_id = :file_id AND submission_id = :submission_id "
                "AND category = 'Assignment_submission' FOR UPDATE"
            ),
            {"file_id": file_id, "submission_id": submission_id},
        )
        file_row = file_result.mappings().one_or_none()
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission file not found")
        history_reference = await session.execute(
            text(
                "SELECT public.app_submission_file_is_historical(:file_id)"
            ),
            {"file_id": file_id},
        )
        keep_for_history = history_reference.scalar_one()
        await session.execute(
            text("DELETE FROM public.files WHERE file_id = :file_id"),
            {"file_id": file_id},
        )
        await session.commit()
        if not keep_for_history:
            try:
                await StorageService.delete_object(
                    file_row["storage_bucket"] or ASSIGNMENT_STORAGE_BUCKET,
                    file_row["storage_url"],
                )
            except HTTPException as exc:
                logger.exception("Could not remove deleted submission file %s from Supabase Storage", file_id)
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="The file record was removed, but its Supabase object could not be deleted.",
                ) from exc
        return {"deleted": True, "file_id": file_id}

    @staticmethod
    async def submit_submission(
        submission_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        AssignmentService._require_database(session)
        if user["role"] != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
        assignment_result = await session.execute(
            text(
                "SELECT a.assignment_id, a.course_id, a.deadline, a.status, c.is_active, "
                "clock_timestamp() AS db_now "
                "FROM public.assignments a "
                "JOIN public.courses c ON c.course_id = a.course_id "
                "JOIN public.enrollments e ON e.course_id = a.course_id "
                "AND e.student_id = :student_id "
                "WHERE a.assignment_id = ("
                "SELECT assignment_id FROM public.submissions "
                "WHERE submission_id = :submission_id AND student_id = :student_id"
                ") FOR SHARE OF a, c, e"
            ),
            {"submission_id": submission_id, "student_id": user["user_id"]},
        )
        assignment_row = assignment_result.mappings().one_or_none()
        if assignment_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
        CourseService.require_course_active(dict(assignment_row))
        if assignment_row["status"] != "PUBLISHED":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment is not accepting submissions")
        deadline = assignment_row["deadline"]
        if deadline is not None and assignment_row["db_now"] > deadline:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment deadline has passed")

        await session.execute(
            text("SELECT pg_advisory_xact_lock(:assignment_id, :student_id)"),
            {"assignment_id": assignment_row["assignment_id"], "student_id": user["user_id"]},
        )
        result = await session.execute(
            text(
                "SELECT submission_id, status FROM public.submissions "
                "WHERE submission_id = :submission_id AND student_id = :student_id "
                "FOR UPDATE"
            ),
            {"submission_id": submission_id, "student_id": user["user_id"]},
        )
        row = result.mappings().first()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
        try:
            get_submission_state(row["status"]).submit(deadline, assignment_row["db_now"])
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

        files_result = await session.execute(
            text(
                "SELECT file_id, file_name, file_size, storage_bucket, storage_url, sha256_hash "
                "FROM public.files WHERE submission_id = :submission_id "
                "AND category = 'Assignment_submission' ORDER BY file_id"
            ),
            {"submission_id": submission_id},
        )
        files = [dict(item) for item in files_result.mappings().all()]
        if not files:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Add at least one file before submitting")
        try:
            manifest_content, _ = await AssignmentService.build_submission_manifest(
                files,
                verify_contents=True,
            )
        except HTTPException as exc:
            if "integrity verification" in str(exc.detail).lower():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A file changed after upload. Remove it and add it again; your work has not been turned in.",
                ) from exc
            raise
        timestamp_result = await session.execute(text("SELECT clock_timestamp()"))
        submitted_at = timestamp_result.scalar_one()
        if deadline is not None and submitted_at > deadline:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment deadline has passed")

        base = BaseSubmissionProcessor()
        processor = WaxSealVerificationDecorator(base)
        processed = await processor.process(
            manifest_content,
            "submission-manifest",
            submission_id=submission_id,
            submitted_at=submitted_at,
        )
        manifest_hash = processed["sha256_hash"]
        if not verify_wax_seal(
            processed["wax_seal_token"],
            submission_id,
            manifest_hash,
            submitted_at,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Submission integrity could not be verified. Your work has not been turned in.",
            )

        try:
            final_clock = await session.execute(text("SELECT clock_timestamp()"))
            if deadline is not None and final_clock.scalar_one() > deadline:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment deadline has passed")
            update_result = await session.execute(
                text(
                    "UPDATE public.submissions SET status = 'SUBMITTED', "
                    "submitted_at = :submitted_at, unsubmitted_at = NULL, wax_seal_token = :wax_seal_token "
                    "WHERE submission_id = :submission_id AND status = 'UNSUBMITTED' "
                    "RETURNING submission_id"
                ),
                {
                    "submitted_at": submitted_at,
                    "wax_seal_token": processed["wax_seal_token"],
                    "submission_id": submission_id,
                },
            )
            updated_id = update_result.scalar_one_or_none()
            if updated_id is None:
                await session.rollback()
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Submission is no longer active")
            await session.execute(
                text(
                    "SELECT public.app_record_assignment_submission_history("
                    ":submission_id, 'SUBMITTED')"
                ),
                {"submission_id": submission_id},
            )
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        return {
            "submission_id": submission_id,
            "status": "SUBMITTED",
            "submitted_at": submitted_at,
            "sha256_hash": manifest_hash,
            "wax_seal_token": processed["wax_seal_token"],
        }

    @staticmethod
    async def unsubmit_submission(
        submission_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        AssignmentService._require_database(session)
        if user["role"] != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
        assignment_result = await session.execute(
            text(
                "SELECT a.assignment_id, a.course_id, a.deadline, a.status, c.is_active, "
                "clock_timestamp() AS db_now "
                "FROM public.assignments a "
                "JOIN public.courses c ON c.course_id = a.course_id "
                "JOIN public.enrollments e ON e.course_id = a.course_id "
                "AND e.student_id = :student_id "
                "WHERE a.assignment_id = ("
                "SELECT assignment_id FROM public.submissions "
                "WHERE submission_id = :submission_id AND student_id = :student_id"
                ") FOR SHARE OF a, c, e"
            ),
            {"submission_id": submission_id, "student_id": user["user_id"]},
        )
        assignment = assignment_result.mappings().one_or_none()
        if assignment is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
        CourseService.require_course_active(dict(assignment))
        if assignment["status"] != "PUBLISHED":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment is not accepting changes")
        deadline = assignment["deadline"]
        if deadline is not None and assignment["db_now"] > deadline:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment deadline has passed")

        await session.execute(
            text("SELECT pg_advisory_xact_lock(:assignment_id, :student_id)"),
            {"assignment_id": assignment["assignment_id"], "student_id": user["user_id"]},
        )
        submission_result = await session.execute(
            text(
                "SELECT status FROM public.submissions "
                "WHERE submission_id = :submission_id AND student_id = :student_id FOR UPDATE"
            ),
            {"submission_id": submission_id, "student_id": user["user_id"]},
        )
        row = submission_result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
        try:
            get_submission_state(row["status"]).unsubmit(deadline, assignment["db_now"])
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

        try:
            final_clock = await session.execute(text("SELECT clock_timestamp()"))
            if deadline is not None and final_clock.scalar_one() > deadline:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment deadline has passed")
            updated = await session.execute(
                text(
                    "UPDATE public.submissions SET status = 'UNSUBMITTED', "
                    "unsubmitted_at = clock_timestamp(), wax_seal_token = NULL "
                    "WHERE submission_id = :submission_id AND student_id = :student_id "
                    "AND status = 'SUBMITTED' "
                    "RETURNING submission_id, status, unsubmitted_at"
                ),
                {"submission_id": submission_id, "student_id": user["user_id"]},
            )
            result = updated.mappings().one_or_none()
            if result is None:
                await session.rollback()
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Submission is no longer turned in")
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        return dict(result)

    @staticmethod
    async def list_submissions(
        assignment_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        AssignmentService._require_database(session)
        assignment = await session.execute(
            text(
                "SELECT a.assignment_id, a.course_id FROM public.assignments a "
                "WHERE a.assignment_id = :assignment_id"
            ),
            {"assignment_id": assignment_id},
        )
        row = assignment.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
        await AssignmentService.require_course_teacher(
            row["course_id"], user, session, require_active=False
        )
        result = await session.execute(
            text(
                "SELECT s.submission_id, :assignment_id AS assignment_id, e.student_id, "
                "st.full_name, st.username, COALESCE(s.status, 'UNSUBMITTED') AS status, "
                "s.submitted_at, s.wax_seal_token, s.marks_obtained, s.feedback "
                "FROM public.enrollments e "
                "JOIN public.assignments a ON a.assignment_id = :assignment_id "
                "JOIN public.students st ON st.student_id = e.student_id "
                "LEFT JOIN LATERAL ("
                "SELECT s.submission_id, s.status, s.submitted_at, s.wax_seal_token, "
                "s.marks_obtained, s.feedback "
                "FROM public.submissions s "
                "WHERE s.assignment_id = :assignment_id AND s.student_id = e.student_id "
                "ORDER BY s.attempt_number DESC, s.submission_id DESC LIMIT 1"
                ") s ON TRUE "
                f"WHERE e.course_id = :course_id AND {assigned_to('e.student_id')} "
                "ORDER BY st.full_name, e.student_id"
            ),
            {"assignment_id": assignment_id, "course_id": row["course_id"]},
        )
        data = []
        for item in result.mappings().all():
            row_data = dict(item)
            if row_data.get("marks_obtained") is not None:
                row_data["marks_obtained"] = float(row_data["marks_obtained"])
            data.append(row_data)
        return await AssignmentService.attach_submission_files(
            data,
            session,
            hide_unsubmitted_files=True,
        )

    @staticmethod
    async def update_submission(
        submission_id: int,
        payload,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        AssignmentService._require_database(session)
        result = await session.execute(
            text(
                "SELECT s.submission_id, s.assignment_id, s.student_id, s.status, "
                "a.course_id, a.total_marks, s.marks_obtained, s.submitted_at, s.wax_seal_token "
                "FROM public.submissions s "
                "JOIN public.assignments a ON a.assignment_id = s.assignment_id "
                "WHERE s.submission_id = :submission_id FOR SHARE OF a"
            ),
            {"submission_id": submission_id},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")

        if payload.action in ("submit", "unsubmit"):
            if row["student_id"] != user["user_id"] or user["role"] != "student":
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Submission owner access required")
            if payload.action == "unsubmit":
                return await AssignmentService.unsubmit_submission(submission_id, user, session)
            return await AssignmentService.submit_submission(submission_id, user, session)

        if (
            payload.marks_obtained is not None
            or payload.feedback is not None
            or payload.legacy_override
        ):
            if user["role"] != "teacher":
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher access required")
            await AssignmentService.require_course_teacher(row["course_id"], user, session)
            try:
                get_submission_state(row["status"]).grade()
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Only turned-in submissions can be graded",
                ) from exc
            if payload.marks_obtained is None:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="marks_obtained is required")
            marks_obtained = Decimal(str(payload.marks_obtained))
            if marks_obtained > Decimal(str(row["total_marks"])):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="marks_obtained cannot exceed assignment total_marks",
                )
            submission_files = (await AssignmentService.fetch_submission_files(session, [submission_id])).get(
                submission_id,
                [],
            )
            legacy_override_used = False
            if payload.legacy_override:
                if row["wax_seal_token"] is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Legacy override is only available when original integrity evidence is unavailable",
                    )
                await AssignmentService.verify_legacy_submission_files(submission_files)
                await session.execute(
                    text("SELECT set_config('app.assignment_legacy_override', 'true', TRUE)")
                )
                legacy_override_used = True
            else:
                await AssignmentService.verify_submission_evidence(
                    submission_id,
                    row["submitted_at"],
                    row["wax_seal_token"],
                    submission_files,
                )
            try:
                grade_result = await session.execute(
                    text(
                        "UPDATE public.submissions SET status = 'GRADED', "
                        "marks_obtained = :marks_obtained, "
                        "feedback = CASE WHEN :keep_feedback THEN feedback ELSE :feedback END "
                        "WHERE submission_id = :submission_id AND status IN ('SUBMITTED', 'GRADED') "
                        "RETURNING submission_id, status, submitted_at, wax_seal_token, "
                        "marks_obtained, feedback"
                    ),
                    {
                        "submission_id": submission_id,
                        "marks_obtained": marks_obtained,
                        "feedback": payload.feedback,
                        "keep_feedback": "feedback" not in payload.model_fields_set,
                    },
                )
                graded = grade_result.mappings().one_or_none()
                if graded is None:
                    await session.rollback()
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Submission is no longer turned in")
                if legacy_override_used:
                    await session.execute(
                        text(
                            "SELECT public.audit_legacy_assignment_grade("
                            ":actor_user_id, :submission_id, :marks_obtained, :reason)"
                        ),
                        {
                            "actor_user_id": user["user_id"],
                            "submission_id": submission_id,
                            "marks_obtained": marks_obtained,
                            "reason": payload.legacy_override_reason,
                        },
                    )
                await session.execute(
                    text(
                        "SELECT public.app_record_assignment_submission_history("
                        ":submission_id, 'GRADED')"
                    ),
                    {"submission_id": submission_id},
                )
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            data = dict(graded)
            if data.get("marks_obtained") is not None:
                data["marks_obtained"] = float(data["marks_obtained"])
            data["legacy_override"] = legacy_override_used
            return data

        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="No supported submission update was provided")

    @staticmethod
    async def get_submission(submission_id: int, user: dict, session: AsyncSession | None) -> dict:
        AssignmentService._require_database(session)
        result = await session.execute(
            text(
                "SELECT s.*, a.course_id "
                "FROM public.submissions s "
                "JOIN public.assignments a ON a.assignment_id = s.assignment_id "
                "WHERE s.submission_id = :submission_id"
            ),
            {"submission_id": submission_id},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
        if user["role"] == "student":
            if row["student_id"] != user["user_id"]:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
        elif user["role"] == "teacher":
            await AssignmentService.require_course_teacher(
                row["course_id"], user, session, require_active=False
            )
            if row["status"] not in ("SUBMITTED", "GRADED"):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
        else:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Submission access required")
        data = dict(row)
        if data.get("marks_obtained") is not None:
            data["marks_obtained"] = float(data["marks_obtained"])
        submissions = await AssignmentService.attach_submission_files([data], session)
        return submissions[0]

    @staticmethod
    async def get_submission_history(
        submission_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        AssignmentService._require_database(session)
        if user["role"] not in ("teacher", "student"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Submission history access required")

        identity_result = await session.execute(
            text(
                "SELECT submission.assignment_id, submission.student_id, submission.status, "
                "assignment.course_id "
                "FROM public.submissions submission "
                "JOIN public.assignments assignment "
                "ON assignment.assignment_id = submission.assignment_id "
                "WHERE submission.submission_id = :submission_id"
            ),
            {"submission_id": submission_id},
        )
        identity = identity_result.mappings().one_or_none()
        if identity is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
        if user["role"] == "teacher":
            await AssignmentService.require_course_teacher(
                identity["course_id"], user, session, require_active=False
            )
        elif identity["student_id"] != user["user_id"]:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
        if user["role"] == "teacher" and identity["status"] not in ("SUBMITTED", "GRADED"):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission history not found")

        result = await session.execute(
            text(
                "SELECT public.app_get_assignment_submission_history(:submission_id)"
            ),
            {"submission_id": submission_id},
        )
        history = result.scalar_one()
        if not isinstance(history, list):
            raise RuntimeError("Submission history function returned an invalid response")
        return history

    @staticmethod
    async def download_submission(submission_id: int, user: dict, session: AsyncSession | None):
        from fastapi.responses import Response

        submission = await AssignmentService.get_submission(submission_id, user, session)
        files_by_submission = await AssignmentService.fetch_submission_files(session, [submission_id])
        files = files_by_submission.get(submission_id, [])
        if not files:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission files not found")
        # Verification already downloads every file; keep those bytes instead of fetching twice.
        verified_contents: dict[int, bytes] = {}
        integrity_status = await AssignmentService.verify_submission_before_download(
            submission, files, content_sink=verified_contents
        )
        if len(files) == 1:
            file_row = files[0]
            content = verified_contents.get(file_row["file_id"])
            if content is None:
                content = await AssignmentService.read_private_file(file_row)
            return Response(
                content=content,
                media_type=file_row["mime_type"],
                headers={
                    **AssignmentService.private_file_headers(file_row["file_name"]),
                    "X-Submission-Integrity": integrity_status,
                },
            )

        members = []
        for file_row in files:
            content = verified_contents.get(file_row["file_id"])
            if content is None:
                content = await AssignmentService.read_private_file(file_row)
            members.append(
                (f"{file_row['file_id']}-{os.path.basename(file_row['file_name'])}", content)
            )

        def build_archive() -> bytes:
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
                for name, content in members:
                    archive.writestr(name, content)
            return buffer.getvalue()

        return Response(
            content=await asyncio.to_thread(build_archive),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="submission-{submission_id}.zip"',
                "X-Submission-Integrity": integrity_status,
            },
        )

    @staticmethod
    async def download_submission_file(
        submission_id: int,
        file_id: int,
        user: dict,
        session: AsyncSession | None,
    ):
        from fastapi.responses import Response

        submission = await AssignmentService.get_submission(submission_id, user, session)
        files_by_submission = await AssignmentService.fetch_submission_files(session, [submission_id])
        files = files_by_submission.get(submission_id, [])
        file_row = next((item for item in files if item["file_id"] == file_id), None)
        if file_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission file not found")
        verified_contents: dict[int, bytes] = {}
        integrity_status = await AssignmentService.verify_submission_before_download(
            submission, files, content_sink=verified_contents
        )
        content = verified_contents.get(file_id)
        if content is None:
            content = await AssignmentService.read_private_file(file_row)
        return Response(
            content=content,
            media_type=file_row["mime_type"],
            headers={
                **AssignmentService.private_file_headers(file_row["file_name"]),
                "X-Submission-Integrity": integrity_status,
            },
        )

    @staticmethod
    async def get_submission_history_file_url(
        submission_id: int,
        version: int,
        file_index: int,
        user: dict,
        session: AsyncSession | None,
        *,
        download: bool = False,
    ):
        AssignmentService._require_database(session)
        if user["role"] not in ("teacher", "student"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Submission history access required",
            )
        result = await session.execute(
            text(
                "SELECT public.app_get_assignment_submission_history_file("
                ":submission_id, :version, :file_index)"
            ),
            {
                "submission_id": submission_id,
                "version": version,
                "file_index": file_index,
            },
        )
        file_row = result.scalar_one_or_none()
        if not isinstance(file_row, dict):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Historical file not found")
        object_path = file_row.get("object_path")
        if not object_path:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Historical file not found")
        file_row["storage_url"] = object_path

        content = await AssignmentService.read_private_file(file_row)
        expected_hash = str(file_row.get("sha256_hash") or "").strip().lower()
        actual_hash = hashlib.sha256(content).hexdigest()
        if len(expected_hash) != 64 or not hmac.compare_digest(actual_hash, expected_hash):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Historical file failed integrity verification",
            )
        expires_in = 300
        signed_url = await StorageService.create_signed_url(
            file_row["storage_bucket"],
            object_path,
            expires_in=expires_in,
            download_name=file_row["file_name"] if download else None,
        )
        return {"url": signed_url, "expires_in": expires_in}

    @staticmethod
    async def verify_submission_before_download(
        submission: dict,
        files: Sequence[dict],
        content_sink: dict[int, bytes] | None = None,
    ) -> str:
        if submission["status"] in ("SUBMITTED", "GRADED") and submission.get("wax_seal_token"):
            await AssignmentService.verify_submission_evidence(
                submission["submission_id"],
                submission.get("submitted_at"),
                submission["wax_seal_token"],
                files,
                content_sink=content_sink,
            )
            return "verified"
        await AssignmentService.verify_legacy_submission_files(files, content_sink=content_sink)
        if submission["status"] in ("SUBMITTED", "GRADED"):
            logger.warning(
                "Submission %s has no stored integrity signature; file hashes were checked where available",
                submission["submission_id"],
            )
            return "unavailable"
        return "not-submitted"

    @staticmethod
    async def get_assignment(assignment_id: int, user: dict, session: AsyncSession | None) -> dict:
        AssignmentService._require_database(session)
        result = await session.execute(
            text(
                f"SELECT a.*, {assigned_to(':user_id')} AS is_assigned "
                "FROM public.assignments a WHERE a.assignment_id = :assignment_id"
            ),
            {"assignment_id": assignment_id, "user_id": user["user_id"]},
        )
        found = result.mappings().one_or_none()
        if found is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
        row = dict(found)
        is_assigned = row.pop("is_assigned")
        await AssignmentService.require_course_access(row["course_id"], user, session)
        if user["role"] == "student" and (
            row["status"] not in {"PUBLISHED", "CLOSED"} or not is_assigned
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
        data = AssignmentService.serialize_assignment(row)
        if user["role"] == "teacher":
            await AssignmentAudience.attach([data], session)
        if user["role"] == "student":
            own = await session.execute(
                text(
                    "SELECT s.submission_id, s.assignment_id, s.student_id, s.status, "
                    "s.submitted_at, s.wax_seal_token, s.marks_obtained, s.feedback "
                    "FROM public.submissions s "
                    "WHERE s.assignment_id = :assignment_id AND s.student_id = :student_id "
                    "ORDER BY s.attempt_number DESC, s.submission_id DESC LIMIT 1"
                ),
                {"assignment_id": assignment_id, "student_id": user["user_id"]},
            )
            own_row = own.mappings().one_or_none()
            if own_row is not None:
                own_data = dict(own_row)
                data["submission"] = own_data
            else:
                data["submission"] = None
        assignments = await AssignmentService.attach_assignment_resources([data], session)
        return assignments[0]
