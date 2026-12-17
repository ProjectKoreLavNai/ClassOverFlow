from __future__ import annotations

import json

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class LecturePlanRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_for_course(self, course_id: int, teacher_id: int) -> list[dict]:
        result = await self.session.execute(
            text(
                "SELECT plan_id, course_id, topic_id, created_by, lecture_date, "
                "learning_objectives, subtopics, activities, plan_status, draft_json, created_at "
                "FROM public.lecture_plans "
                "WHERE course_id = :course_id AND created_by = :teacher_id "
                "AND plan_status = 'DRAFT' "
                "ORDER BY created_at DESC, plan_id DESC"
            ),
            {"course_id": course_id, "teacher_id": teacher_id},
        )
        return [dict(row) for row in result.mappings().all()]

    async def get_for_course(
        self,
        course_id: int,
        plan_id: int,
        teacher_id: int,
        *,
        for_update: bool = False,
    ) -> dict | None:
        locking = " FOR UPDATE" if for_update else ""
        result = await self.session.execute(
            text(
                "SELECT plan_id, course_id, topic_id, created_by, lecture_date, "
                "learning_objectives, subtopics, activities, plan_status, draft_json, created_at "
                "FROM public.lecture_plans "
                "WHERE plan_id = :plan_id AND course_id = :course_id "
                "AND created_by = :teacher_id AND plan_status = 'DRAFT'" + locking
            ),
            {"plan_id": plan_id, "course_id": course_id, "teacher_id": teacher_id},
        )
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    async def create(
        self,
        *,
        course_id: int,
        topic_id: int | None,
        teacher_id: int,
        learning_objectives: str,
        subtopics: str,
        activities: str,
        draft_json: dict,
    ) -> dict:
        result = await self.session.execute(
            text(
                "INSERT INTO public.lecture_plans "
                "(course_id, topic_id, created_by, learning_objectives, subtopics, activities, "
                "plan_status, draft_json) "
                "VALUES (:course_id, :topic_id, :teacher_id, :learning_objectives, :subtopics, "
                ":activities, 'DRAFT', CAST(:draft_json AS jsonb)) "
                "RETURNING plan_id, course_id, topic_id, created_by, lecture_date, "
                "learning_objectives, subtopics, activities, plan_status, draft_json, created_at"
            ),
            {
                "course_id": course_id,
                "topic_id": topic_id,
                "teacher_id": teacher_id,
                "learning_objectives": learning_objectives,
                "subtopics": subtopics,
                "activities": activities,
                "draft_json": json.dumps(draft_json, ensure_ascii=False),
            },
        )
        return dict(result.mappings().one())

    async def update(
        self,
        *,
        course_id: int,
        plan_id: int,
        teacher_id: int,
        learning_objectives: str,
        subtopics: str,
        activities: str,
        draft_json: dict,
    ) -> dict | None:
        result = await self.session.execute(
            text(
                "UPDATE public.lecture_plans "
                "SET learning_objectives = :learning_objectives, subtopics = :subtopics, "
                "activities = :activities, draft_json = CAST(:draft_json AS jsonb) "
                "WHERE plan_id = :plan_id AND course_id = :course_id "
                "AND created_by = :teacher_id AND plan_status = 'DRAFT' "
                "RETURNING plan_id, course_id, topic_id, created_by, lecture_date, "
                "learning_objectives, subtopics, activities, plan_status, draft_json, created_at"
            ),
            {
                "plan_id": plan_id,
                "course_id": course_id,
                "teacher_id": teacher_id,
                "learning_objectives": learning_objectives,
                "subtopics": subtopics,
                "activities": activities,
                "draft_json": json.dumps(draft_json, ensure_ascii=False),
            },
        )
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    async def get_outline_file(self, course_id: int, file_id: int) -> dict | None:
        result = await self.session.execute(
            text(
                "SELECT f.file_id, f.course_id, f.material_id, f.file_name, f.storage_bucket, "
                "f.storage_url, f.mime_type, f.file_size, m.material_type "
                "FROM public.files f "
                "JOIN public.class_materials m ON m.material_id = f.material_id "
                "WHERE f.file_id = :file_id AND f.course_id = :course_id "
                "AND f.category = 'Class_material' AND f.mime_type = 'application/pdf' "
                "AND m.material_type = 'COURSE_OUTLINE' AND m.status = 'PUBLISHED'"
            ),
            {"course_id": course_id, "file_id": file_id},
        )
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    async def list_outline_files(self, course_id: int) -> list[dict]:
        result = await self.session.execute(
            text(
                "SELECT f.file_id, f.course_id, f.material_id, f.file_name, f.mime_type, "
                "f.file_size, f.uploaded_at, m.material_type "
                "FROM public.files f "
                "JOIN public.class_materials m ON m.material_id = f.material_id "
                "WHERE f.course_id = :course_id AND f.category = 'Class_material' "
                "AND f.mime_type = 'application/pdf' AND m.status = 'PUBLISHED' "
                "AND m.material_type = 'COURSE_OUTLINE' "
                "ORDER BY f.uploaded_at DESC, f.file_id DESC"
            ),
            {"course_id": course_id},
        )
        return [dict(row) for row in result.mappings().all()]
