from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


_MATERIAL_FIELDS = """
    m.material_id, m.course_id, m.topic_id, m.posted_by, m.title, m.description,
    m.material_type, m.external_url, m.status, m.published_at, m.created_at, m.edited_at,
    t.topic_name, te.email AS author_email
"""
_MATERIAL_FROM = """
    FROM public.class_materials m
    LEFT JOIN public.topics t ON t.topic_id = m.topic_id AND t.course_id = m.course_id
    JOIN public.teachers te ON te.teacher_id = m.posted_by
"""


class ClassMaterialRepository:
    _UPDATABLE_COLUMNS = frozenset({
        "title",
        "description",
        "topic_id",
        "material_type",
        "external_url",
    })

    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def serialize(row) -> dict:
        return dict(row)

    async def get_by_id(self, material_id: int, *, for_update: bool = False) -> dict | None:
        locking = " FOR UPDATE OF m" if for_update else ""
        result = await self.session.execute(
            text(
                f"SELECT {_MATERIAL_FIELDS} {_MATERIAL_FROM} "
                f"WHERE m.material_id = :material_id{locking}"
            ),
            {"material_id": material_id},
        )
        row = result.mappings().one_or_none()
        return self.serialize(row) if row is not None else None

    async def list_for_course(self, course_id: int) -> list[dict]:
        result = await self.session.execute(
            text(
                f"SELECT {_MATERIAL_FIELDS} {_MATERIAL_FROM} "
                "WHERE m.course_id = :course_id "
                "ORDER BY m.created_at DESC, m.material_id DESC"
            ),
            {"course_id": course_id},
        )
        return [self.serialize(row) for row in result.mappings().all()]

    async def list_files(self, material_id: int) -> list[dict]:
        result = await self.session.execute(
            text(
                "SELECT file_id, file_name, mime_type, file_size, storage_bucket, "
                "storage_url, uploaded_at "
                "FROM public.files "
                "WHERE material_id = :material_id AND category = 'Class_material' "
                "ORDER BY uploaded_at, file_id"
            ),
            {"material_id": material_id},
        )
        return [dict(row) for row in result.mappings().all()]

    async def list_files_by_material(self, material_ids: list[int]) -> dict[int, list[dict]]:
        """Files of many materials in one query."""
        if not material_ids:
            return {}
        result = await self.session.execute(
            text(
                "SELECT material_id, file_id, file_name, mime_type, file_size, uploaded_at "
                "FROM public.files "
                "WHERE material_id = ANY(:material_ids) AND category = 'Class_material' "
                "ORDER BY uploaded_at, file_id"
            ),
            {"material_ids": material_ids},
        )
        files: dict[int, list[dict]] = {}
        for row in result.mappings().all():
            file = dict(row)
            files.setdefault(file.pop("material_id"), []).append(file)
        return files

    async def create(
        self,
        *,
        course_id: int,
        topic_id: int | None,
        posted_by: int,
        title: str,
        description: str | None,
        material_type: str,
        external_url: str | None,
    ) -> dict:
        result = await self.session.execute(
            text(
                "INSERT INTO public.class_materials "
                "(course_id, topic_id, posted_by, title, description, material_type, external_url, status) "
                "VALUES (:course_id, :topic_id, :posted_by, :title, :description, "
                ":material_type, :external_url, 'DRAFT') "
                "RETURNING material_id"
            ),
            {
                "course_id": course_id,
                "topic_id": topic_id,
                "posted_by": posted_by,
                "title": title,
                "description": description,
                "material_type": material_type,
                "external_url": external_url,
            },
        )
        material = await self.get_by_id(result.scalar_one())
        if material is None:
            raise RuntimeError("Inserted material is not visible under the active RLS context")
        material["files"] = []
        return material

    async def update(self, material_id: int, values: dict) -> dict | None:
        if values:
            invalid = set(values) - self._UPDATABLE_COLUMNS
            if invalid:
                raise ValueError(f"Unsupported material update columns: {sorted(invalid)}")
            assignments = ", ".join(f"{column} = :{column}" for column in values)
            await self.session.execute(
                text(
                    f"UPDATE public.class_materials SET {assignments}, edited_at = NOW() "
                    "WHERE material_id = :material_id"
                ),
                {**values, "material_id": material_id},
            )
        material = await self.get_by_id(material_id)
        if material is None:
            return None
        material["files"] = await self.list_files(material_id)
        return material

    async def publish(self, material_id: int, *, title: str, content: str) -> tuple[dict | None, bool]:
        result = await self.session.execute(
            text(
                "UPDATE public.class_materials "
                "SET status = 'PUBLISHED', published_at = COALESCE(published_at, NOW()), "
                "created_at = NOW(), edited_at = NOW() "
                "WHERE material_id = :material_id AND status = 'DRAFT' "
                "RETURNING material_id"
            ),
            {"material_id": material_id},
        )
        published = result.scalar_one_or_none()
        created_announcement = False
        if published is not None:
            announcement = await self.session.execute(
                text(
                    "INSERT INTO public.announcements "
                    "(course_id, posted_by, title, content, material_id) "
                    "SELECT course_id, posted_by, :title, :content, material_id "
                    "FROM public.class_materials WHERE material_id = :material_id "
                    "ON CONFLICT (material_id) WHERE material_id IS NOT NULL DO NOTHING "
                    "RETURNING announcement_id"
                ),
                {"material_id": material_id, "title": title, "content": content},
            )
            created_announcement = announcement.scalar_one_or_none() is not None
        material = await self.get_by_id(material_id)
        if material is not None:
            material["files"] = await self.list_files(material_id)
        return material, created_announcement

    async def update_published_announcement(
        self,
        material_id: int,
        *,
        title: str,
        content: str,
    ) -> None:
        await self.session.execute(
            text(
                "UPDATE public.announcements SET title = :title, content = :content "
                "WHERE material_id = :material_id"
            ),
            {"material_id": material_id, "title": title, "content": content},
        )

    async def delete_draft(self, material_id: int) -> bool:
        result = await self.session.execute(
            text(
                "DELETE FROM public.class_materials "
                "WHERE material_id = :material_id AND status = 'DRAFT' "
                "RETURNING material_id"
            ),
            {"material_id": material_id},
        )
        return result.scalar_one_or_none() is not None

    async def get_file(self, material_id: int, file_id: int, *, for_update: bool = False) -> dict | None:
        locking = " FOR UPDATE" if for_update else ""
        result = await self.session.execute(
            text(
                "SELECT file_id, course_id, material_id, file_name, storage_bucket, storage_url, "
                "mime_type, file_size FROM public.files "
                "WHERE file_id = :file_id AND material_id = :material_id "
                "AND category = 'Class_material'" + locking
            ),
            {"file_id": file_id, "material_id": material_id},
        )
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    async def get_lecture_note(
        self,
        *,
        source_file_id: int,
        student_id: int,
    ) -> dict | None:
        result = await self.session.execute(
            text(
                "SELECT note_id, course_id, topic_id, source_file_id, created_by, "
                "summary_text, created_at "
                "FROM public.lecture_notes "
                "WHERE source_file_id = :source_file_id AND created_by = :student_id"
            ),
            {"source_file_id": source_file_id, "student_id": student_id},
        )
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    async def insert_lecture_note(
        self,
        *,
        course_id: int,
        topic_id: int | None,
        source_file_id: int,
        student_id: int,
        summary_text: str,
    ) -> dict | None:
        result = await self.session.execute(
            text(
                "INSERT INTO public.lecture_notes "
                "(course_id, topic_id, source_file_id, created_by, summary_text) "
                "VALUES (:course_id, :topic_id, :source_file_id, :student_id, :summary_text) "
                "ON CONFLICT (created_by, source_file_id) "
                "WHERE source_file_id IS NOT NULL DO NOTHING "
                "RETURNING note_id"
            ),
            {
                "course_id": course_id,
                "topic_id": topic_id,
                "source_file_id": source_file_id,
                "student_id": student_id,
                "summary_text": summary_text,
            },
        )
        inserted = result.scalar_one_or_none()
        if inserted is None:
            return await self.get_lecture_note(
                source_file_id=source_file_id,
                student_id=student_id,
            )
        note = await self.session.execute(
            text(
                "SELECT note_id, course_id, topic_id, source_file_id, created_by, "
                "summary_text, created_at "
                "FROM public.lecture_notes WHERE note_id = :note_id"
            ),
            {"note_id": inserted},
        )
        row = note.mappings().one_or_none()
        return dict(row) if row is not None else None

    async def insert_file(
        self,
        *,
        material_id: int,
        course_id: int,
        teacher_id: int,
        file_name: str,
        storage_bucket: str,
        object_key: str,
        mime_type: str,
        file_size: int,
    ) -> dict:
        result = await self.session.execute(
            text(
                "INSERT INTO public.files "
                "(course_id, category, material_id, uploaded_by_teacher, file_name, "
                "storage_bucket, storage_url, mime_type, file_size, is_private) "
                "VALUES (:course_id, 'Class_material', :material_id, :teacher_id, :file_name, "
                ":storage_bucket, :object_key, :mime_type, :file_size, TRUE) "
                "RETURNING file_id, file_name, mime_type, file_size, uploaded_at"
            ),
            {
                "course_id": course_id,
                "material_id": material_id,
                "teacher_id": teacher_id,
                "file_name": file_name,
                "storage_bucket": storage_bucket,
                "object_key": object_key,
                "mime_type": mime_type,
                "file_size": file_size,
            },
        )
        return dict(result.mappings().one())

    async def delete_file(self, file_id: int) -> None:
        await self.session.execute(
            text("DELETE FROM public.files WHERE file_id = :file_id"),
            {"file_id": file_id},
        )
