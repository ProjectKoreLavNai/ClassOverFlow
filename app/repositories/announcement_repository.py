from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


_ANNOUNCEMENT_FIELDS = """
    a.announcement_id, a.course_id, a.posted_by, a.material_id, a.title, a.content,
    a.created_at, COALESCE(t.email, s.email) AS author_email,
    COALESCE(
        t.full_name,
        s.full_name,
        CASE WHEN t.teacher_id IS NOT NULL THEN 'Teacher' ELSE 'Class Representative' END
    ) AS author_name,
    CASE WHEN t.teacher_id IS NOT NULL THEN 'TEACHER' ELSE 'CR' END AS author_role,
    m.title AS material_title,
    COALESCE(
        (
            SELECT jsonb_agg(
                jsonb_build_object(
                    'file_id', f.file_id,
                    'file_name', f.file_name,
                    'file_size', f.file_size,
                    'mime_type', f.mime_type,
                    'uploaded_at', f.uploaded_at
                )
                ORDER BY f.uploaded_at, f.file_id
            )
            FROM public.files f
            WHERE f.material_id = m.material_id
              AND f.category = 'Class_material'
        ),
        '[]'::jsonb
    ) AS material_files
"""
_ANNOUNCEMENT_FROM = """
    FROM public.announcements a
    LEFT JOIN public.teachers t ON t.teacher_id = a.posted_by
    LEFT JOIN public.students s ON s.student_id = a.posted_by
    LEFT JOIN public.class_materials m ON m.material_id = a.material_id
"""


class AnnouncementRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def _serialize(row) -> dict:
        return dict(row)

    async def create(self, *, course_id: int, author_id: int, title: str, content: str) -> dict:
        result = await self.session.execute(
            text(
                "INSERT INTO public.announcements (course_id, posted_by, title, content) "
                "VALUES (:course_id, :author_id, :title, :content) "
                "RETURNING announcement_id"
            ),
            {
                "course_id": course_id,
                "author_id": author_id,
                "title": title,
                "content": content,
            },
        )
        announcement = await self.get_by_id(result.scalar_one())
        if announcement is None:
            raise RuntimeError("Inserted announcement is not visible under the active RLS context")
        return announcement

    async def get_by_id(self, announcement_id: int) -> dict | None:
        result = await self.session.execute(
            text(
                f"SELECT {_ANNOUNCEMENT_FIELDS} {_ANNOUNCEMENT_FROM} "
                "WHERE a.announcement_id = :announcement_id"
            ),
            {"announcement_id": announcement_id},
        )
        row = result.mappings().one_or_none()
        return self._serialize(row) if row is not None else None

    async def list_for_course(
        self,
        course_id: int,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict]:
        pagination_sql = ""
        params: dict = {"course_id": course_id}
        if limit is not None:
            pagination_sql = " LIMIT :limit OFFSET :offset"
            params["limit"] = limit
            params["offset"] = offset
        result = await self.session.execute(
            text(
                f"SELECT {_ANNOUNCEMENT_FIELDS} {_ANNOUNCEMENT_FROM} "
                f"WHERE a.course_id = :course_id ORDER BY a.created_at DESC, a.announcement_id DESC{pagination_sql}"
            ),
            params,
        )
        return [self._serialize(row) for row in result.mappings().all()]

    async def update(self, announcement_id: int, values: dict) -> dict | None:
        assignments = ", ".join(f"{column} = :{column}" for column in values)
        if assignments:
            await self.session.execute(
                text(
                    f"UPDATE public.announcements SET {assignments} "
                    "WHERE announcement_id = :announcement_id"
                ),
                {**values, "announcement_id": announcement_id},
            )
        return await self.get_by_id(announcement_id)

    async def delete(self, announcement_id: int) -> None:
        await self.session.execute(
            text("DELETE FROM public.announcements WHERE announcement_id = :announcement_id"),
            {"announcement_id": announcement_id},
        )
