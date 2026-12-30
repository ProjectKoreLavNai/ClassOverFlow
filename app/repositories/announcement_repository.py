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
                    'sha256_hash', lower(btrim(f.sha256_hash)),
                    'uploaded_at', f.uploaded_at
                )
                ORDER BY f.uploaded_at, f.file_id
            )
            FROM public.files f
            WHERE f.announcement_id = a.announcement_id
              AND f.course_id = a.course_id
              AND f.category = 'Announcement_attachment'
        ),
        '[]'::jsonb
    ) AS attachments,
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
    _UPDATABLE_COLUMNS = frozenset({"title", "content"})

    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def _serialize(row) -> dict:
        return dict(row)

    async def create(self, *, course_id: int, author_id: int, title: str | None, content: str) -> dict:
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

    async def get_by_id(self, announcement_id: int, *, for_update: bool = False) -> dict | None:
        locking = " FOR UPDATE OF a" if for_update else ""
        result = await self.session.execute(
            text(
                f"SELECT {_ANNOUNCEMENT_FIELDS} {_ANNOUNCEMENT_FROM} "
                f"WHERE a.announcement_id = :announcement_id{locking}"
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

    async def list_attachments(self, announcement_id: int) -> list[dict]:
        result = await self.session.execute(
            text(
                "SELECT file_id, file_name, file_size, mime_type, sha256_hash, uploaded_at "
                "FROM public.files "
                "WHERE announcement_id = :announcement_id "
                "AND category = 'Announcement_attachment' "
                "ORDER BY uploaded_at, file_id"
            ),
            {"announcement_id": announcement_id},
        )
        return [dict(row) for row in result.mappings().all()]

    async def list_attachments_for_cleanup(self, announcement_id: int) -> list[dict]:
        result = await self.session.execute(
            text(
                "SELECT file_id, storage_bucket, storage_url "
                "FROM public.files "
                "WHERE announcement_id = :announcement_id "
                "AND category = 'Announcement_attachment' "
                "ORDER BY file_id"
            ),
            {"announcement_id": announcement_id},
        )
        return [dict(row) for row in result.mappings().all()]

    async def get_attachment(
        self,
        announcement_id: int,
        file_id: int,
        course_id: int,
        *,
        for_update: bool = False,
    ) -> dict | None:
        locking = " FOR UPDATE" if for_update else ""
        result = await self.session.execute(
            text(
                "SELECT file_id, announcement_id, course_id, uploaded_by_teacher, file_name, "
                "storage_bucket, storage_url, mime_type, file_size, sha256_hash "
                "FROM public.files "
                "WHERE announcement_id = :announcement_id "
                "AND file_id = :file_id "
                "AND course_id = :course_id "
                "AND category = 'Announcement_attachment'" + locking
            ),
            {
                "announcement_id": announcement_id,
                "file_id": file_id,
                "course_id": course_id,
            },
        )
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    async def insert_attachment(
        self,
        *,
        announcement_id: int,
        course_id: int,
        teacher_id: int,
        file_name: str,
        storage_bucket: str,
        object_key: str,
        mime_type: str,
        file_size: int,
        sha256_hash: str,
    ) -> dict:
        result = await self.session.execute(
            text(
                "INSERT INTO public.files "
                "(course_id, category, announcement_id, uploaded_by_teacher, file_name, "
                "storage_bucket, storage_url, mime_type, file_size, is_private, sha256_hash) "
                "VALUES (:course_id, 'Announcement_attachment', :announcement_id, :teacher_id, "
                ":file_name, :storage_bucket, :object_key, :mime_type, :file_size, TRUE, :sha256_hash) "
                "RETURNING file_id, file_name, file_size, mime_type, sha256_hash, uploaded_at"
            ),
            {
                "announcement_id": announcement_id,
                "course_id": course_id,
                "teacher_id": teacher_id,
                "file_name": file_name,
                "storage_bucket": storage_bucket,
                "object_key": object_key,
                "mime_type": mime_type,
                "file_size": file_size,
                "sha256_hash": sha256_hash,
            },
        )
        return dict(result.mappings().one())

    async def has_other_storage_references(
        self,
        storage_bucket: str | None,
        storage_url: str,
        *,
        file_id: int | None = None,
        announcement_id: int | None = None,
    ) -> bool:
        parameters: dict[str, int | str | None] = {
            "storage_bucket": storage_bucket,
            "storage_url": storage_url,
        }
        if file_id is not None:
            parameters["file_id"] = file_id
        elif announcement_id is not None:
            parameters["announcement_id"] = announcement_id
        result = await self.session.execute(
            text(
                "SELECT public.file_storage_object_has_references("
                "CAST(:storage_bucket AS text), CAST(:storage_url AS text), "
                "CAST(:file_id AS integer), CAST(:announcement_id AS integer))"
            ),
            {
                **parameters,
                "file_id": parameters.get("file_id"),
                "announcement_id": parameters.get("announcement_id"),
            },
        )
        return bool(result.scalar_one())

    async def delete_attachment(self, announcement_id: int, file_id: int) -> None:
        await self.session.execute(
            text(
                "DELETE FROM public.files "
                "WHERE announcement_id = :announcement_id "
                "AND file_id = :file_id "
                "AND category = 'Announcement_attachment'"
            ),
            {"announcement_id": announcement_id, "file_id": file_id},
        )

    async def update(self, announcement_id: int, values: dict) -> dict | None:
        invalid = set(values) - self._UPDATABLE_COLUMNS
        if invalid:
            raise ValueError(f"Unsupported announcement update columns: {sorted(invalid)}")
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
