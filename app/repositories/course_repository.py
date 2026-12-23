from __future__ import annotations

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.assignment_audience import assigned_to


_COURSE_FIELDS = """
    c.course_id, c.teacher_id, c.course_name, c.course_code,
    c.description, c.syllabus, c.email_domain_restriction_enabled, c.allowed_email_domains,
    c.is_active, c.created_at, t.email AS teacher_email, t.full_name AS teacher_name,
    (SELECT COUNT(*) FROM public.enrollments e WHERE e.course_id = c.course_id) AS students_count,
    (SELECT s.full_name FROM public.course_representatives cr JOIN public.students s ON s.student_id = cr.student_id WHERE cr.course_id = c.course_id) AS representative_name,
    (SELECT cr.student_id FROM public.course_representatives cr WHERE cr.course_id = c.course_id) AS representative_student_id,
    (SELECT COUNT(*) FROM public.topics tp WHERE tp.course_id = c.course_id) AS topics_count,
    (SELECT COUNT(*) FROM public.topics tp WHERE tp.course_id = c.course_id AND tp.is_completed) AS completed_topics_count,
    (
        SELECT CASE
            WHEN COUNT(*) = 0 THEN NULL
            WHEN COALESCE(SUM(tp.weightage_pct), 0) <= 0 THEN
                ROUND((COUNT(*) FILTER (WHERE tp.is_completed)::numeric / COUNT(*)::numeric) * 100.0, 1)::float8
            ELSE
                ROUND((COALESCE(SUM(CASE WHEN tp.is_completed THEN tp.weightage_pct ELSE 0 END), 0) / SUM(tp.weightage_pct)) * 100.0, 1)::float8
        END
        FROM public.topics tp
        WHERE tp.course_id = c.course_id
    ) AS syllabus_coverage_pct
"""
_COURSE_FROM = """
    FROM public.courses c
    JOIN public.teachers t ON t.teacher_id = c.teacher_id
"""


class CourseRepository:
    _UPDATABLE_COLUMNS = frozenset({
        "course_name",
        "course_code",
        "description",
        "syllabus",
        "email_domain_restriction_enabled",
        "allowed_email_domains",
    })

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        *,
        course_name: str,
        course_code: str,
        description: str | None,
        syllabus: str | None,
        class_code_hash: str,
        teacher_id: int,
        email_domain_restriction_enabled: bool,
        allowed_email_domains: list[str],
    ) -> dict:
        result = await self.session.execute(
            text(
                "INSERT INTO public.courses "
                "(course_name, course_code, description, syllabus, class_code_hash, teacher_id, "
                "email_domain_restriction_enabled, allowed_email_domains) "
                "VALUES (:course_name, :course_code, :description, :syllabus, :class_code_hash, :teacher_id, "
                ":email_domain_restriction_enabled, :allowed_email_domains) "
                "RETURNING course_id"
            ),
            {
                "course_name": course_name,
                "course_code": course_code,
                "description": description,
                "syllabus": syllabus,
                "class_code_hash": class_code_hash,
                "teacher_id": teacher_id,
                "email_domain_restriction_enabled": email_domain_restriction_enabled,
                "allowed_email_domains": allowed_email_domains,
            },
        )
        course = await self.get_by_id(result.scalar_one())
        if course is None:
            raise RuntimeError("Inserted course is not visible under the active RLS context")
        return course

    async def get_by_id(self, course_id: int) -> dict | None:
        result = await self.session.execute(
            text(f"SELECT {_COURSE_FIELDS} {_COURSE_FROM} WHERE c.course_id = :course_id"),
            {"course_id": course_id},
        )
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    async def get_by_id_with_enrollment(
        self,
        course_id: int,
        student_id: int,
    ) -> tuple[dict | None, bool]:
        result = await self.session.execute(
            text(
                f"SELECT {_COURSE_FIELDS}, "
                "EXISTS ("
                "SELECT 1 FROM public.enrollments e "
                "WHERE e.course_id = c.course_id AND e.student_id = :student_id AND e.is_hidden"
                ") AS is_hidden, "
                "EXISTS ("
                "SELECT 1 FROM public.enrollments e "
                "WHERE e.course_id = c.course_id AND e.student_id = :student_id"
                ") AS is_enrolled "
                f"{_COURSE_FROM} WHERE c.course_id = :course_id"
            ),
            {"course_id": course_id, "student_id": student_id},
        )
        row = result.mappings().one_or_none()
        if row is None:
            return None, False
        data = dict(row)
        is_enrolled = bool(data.pop("is_enrolled", False))
        return data, is_enrolled

    async def list_for_user(self, user: dict) -> list[dict]:
        if user["role"] == "admin":
            access_filter = ""
            params = {}
        elif user["role"] == "teacher":
            access_filter = "WHERE c.teacher_id = :user_id"
            params = {"user_id": user["user_id"]}
        elif user["role"] == "student":
            access_filter = (
                "WHERE EXISTS (SELECT 1 FROM public.enrollments e "
                "WHERE e.course_id = c.course_id AND e.student_id = :user_id)"
            )
            params = {"user_id": user["user_id"]}
        else:
            return []

        fields = _COURSE_FIELDS
        if user["role"] == "student":
            fields = (
                f"{_COURSE_FIELDS}, "
                "EXISTS ("
                "SELECT 1 FROM public.enrollments e "
                "WHERE e.course_id = c.course_id AND e.student_id = :user_id AND e.is_hidden"
                ") AS is_hidden, EXISTS ("
                "SELECT 1 FROM public.course_representatives cr "
                "WHERE cr.course_id = c.course_id AND cr.student_id = :user_id"
                ") AS is_course_cr"
            )
        result = await self.session.execute(
            text(f"SELECT {fields} {_COURSE_FROM} {access_filter} ORDER BY c.course_id"),
            params,
        )
        return [dict(row) for row in result.mappings().all()]

    async def course_code_exists(self, course_code: str, exclude_id: int | None = None) -> bool:
        result = await self.session.execute(
            text("SELECT public.app_course_code_exists(:course_code, :exclude_id)"),
            {"course_code": course_code, "exclude_id": exclude_id},
        )
        return bool(result.scalar_one())

    async def get_class_code_hashes(self, course_ids: list[int]) -> dict[int, str | None]:
        if not course_ids:
            return {}
        # Expanding IN (...) with scalar params, not ANY(:array): asyncpg introspects array
        # types on each new connection, which costs several extra round trips.
        result = await self.session.execute(
            text(
                "SELECT course_id, class_code_hash FROM public.courses "
                "WHERE course_id IN :course_ids"
            ).bindparams(bindparam("course_ids", expanding=True)),
            {"course_ids": course_ids},
        )
        return {row.course_id: row.class_code_hash for row in result}

    async def hash_class_code(self, class_code: str) -> str:
        result = await self.session.execute(
            text("SELECT public.app_hash_course_code(:class_code)"),
            {"class_code": class_code},
        )
        return result.scalar_one()

    async def update_class_code_hash(self, course_id: int, class_code_hash: str) -> None:
        await self.session.execute(
            text(
                "UPDATE public.courses SET class_code_hash = :class_code_hash "
                "WHERE course_id = :course_id"
            ),
            {"course_id": course_id, "class_code_hash": class_code_hash},
        )

    async def teacher_exists(self, teacher_id: int) -> bool:
        result = await self.session.execute(
            text("SELECT EXISTS (SELECT 1 FROM public.teachers WHERE teacher_id = :teacher_id)"),
            {"teacher_id": teacher_id},
        )
        return bool(result.scalar_one())

    async def is_enrolled(self, course_id: int, student_id: int) -> bool:
        result = await self.session.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM public.enrollments "
                "WHERE course_id = :course_id AND student_id = :student_id)"
            ),
            {"course_id": course_id, "student_id": student_id},
        )
        return bool(result.scalar_one())

    async def update(self, course_id: int, values: dict) -> dict | None:
        invalid = set(values) - self._UPDATABLE_COLUMNS
        if invalid:
            raise ValueError(f"Unsupported course update columns: {sorted(invalid)}")
        assignments = ", ".join(f"{column} = :{column}" for column in values)
        if assignments:
            await self.session.execute(
                text(f"UPDATE public.courses SET {assignments} WHERE course_id = :course_id"),
                {**values, "course_id": course_id},
            )
        return await self.get_by_id(course_id)

    async def delete(self, course_id: int) -> None:
        await self.session.execute(
            text("DELETE FROM public.courses WHERE course_id = :course_id"),
            {"course_id": course_id},
        )

    async def find_by_class_code(self, class_code: str) -> int | None:
        result = await self.session.execute(
            text("SELECT public.app_find_course_by_code(:class_code)"),
            {"class_code": class_code},
        )
        return result.scalar_one_or_none()

    async def enroll(self, course_id: int, student_id: int) -> None:
        await self.session.execute(
            text(
                "INSERT INTO public.enrollments (course_id, student_id) "
                "VALUES (:course_id, :student_id) ON CONFLICT (course_id, student_id) DO NOTHING"
            ),
            {"course_id": course_id, "student_id": student_id},
        )

    async def set_active(self, course_id: int, is_active: bool) -> dict | None:
        await self.session.execute(
            text("UPDATE public.courses SET is_active = :is_active WHERE course_id = :course_id"),
            {"course_id": course_id, "is_active": is_active},
        )
        return await self.get_by_id(course_id)

    async def set_hidden(self, course_id: int, student_id: int, is_hidden: bool) -> None:
        await self.session.execute(
            text("SELECT public.app_set_course_hidden(:course_id, :is_hidden)"),
            {"course_id": course_id, "is_hidden": is_hidden},
        )

    async def unenroll(self, course_id: int, student_id: int) -> bool:
        result = await self.session.execute(
            text(
                "DELETE FROM public.enrollments "
                "WHERE course_id = :course_id AND student_id = :student_id "
                "RETURNING enrollment_id"
            ),
            {"course_id": course_id, "student_id": student_id},
        )
        return result.scalar_one_or_none() is not None

    async def clear_hidden_preference(self, course_id: int, student_id: int) -> None:
        await self.session.execute(
            text("SELECT public.app_set_course_hidden(:course_id, false)"),
            {"course_id": course_id, "student_id": student_id},
        )

    async def list_members(self, course_id: int) -> list[dict]:
        result = await self.session.execute(
            text(
                "SELECT e.student_id, s.full_name, s.username, s.email, e.enrolled_at, "
                "EXISTS (SELECT 1 FROM public.course_representatives cr "
                "WHERE cr.course_id = e.course_id AND cr.student_id = e.student_id) AS is_course_cr "
                "FROM public.enrollments e "
                "JOIN public.students s ON s.student_id = e.student_id "
                "WHERE e.course_id = :course_id ORDER BY e.enrolled_at"
            ),
            {"course_id": course_id},
        )
        return [dict(row) for row in result.mappings().all()]

    async def set_course_representative(self, course_id: int, student_id: int | None, teacher_id: int) -> dict | None:
        if student_id is None:
            await self.session.execute(
                text("DELETE FROM public.course_representatives WHERE course_id = :course_id"),
                {"course_id": course_id},
            )
            return None
        await self.session.execute(
            text(
                "INSERT INTO public.course_representatives (course_id, student_id, assigned_by_teacher_id) "
                "VALUES (:course_id, :student_id, :teacher_id) "
                "ON CONFLICT (course_id) DO UPDATE SET student_id = EXCLUDED.student_id, "
                "assigned_by_teacher_id = EXCLUDED.assigned_by_teacher_id, assigned_at = NOW()"
            ),
            {"course_id": course_id, "student_id": student_id, "teacher_id": teacher_id},
        )
        result = await self.session.execute(
            text("SELECT cr.course_id, cr.student_id, s.full_name, s.email, cr.assigned_at "
                 "FROM public.course_representatives cr JOIN public.students s ON s.student_id = cr.student_id "
                 "WHERE cr.course_id = :course_id"),
            {"course_id": course_id},
        )
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    async def is_course_representative(self, course_id: int, student_id: int) -> bool:
        result = await self.session.execute(
            text("SELECT EXISTS (SELECT 1 FROM public.course_representatives "
                 "WHERE course_id = :course_id AND student_id = :student_id)"),
            {"course_id": course_id, "student_id": student_id},
        )
        return bool(result.scalar_one())

    async def list_upcoming(self, course_id: int, student_id: int | None = None) -> list[dict]:
        student_filter = f"AND {assigned_to(':student_id')} " if student_id is not None else ""
        params = {"course_id": course_id}
        if student_id is not None:
            params["student_id"] = student_id
        result = await self.session.execute(
            text(
                "SELECT a.assignment_id, a.title, a.deadline, a.total_marks "
                "FROM public.assignments a WHERE a.course_id = :course_id "
                "AND a.status = 'PUBLISHED' "
                "AND a.deadline IS NOT NULL AND a.deadline >= NOW() "
                f"{student_filter}"
                "ORDER BY a.deadline, a.assignment_id LIMIT 10"
            ),
            params,
        )
        return [dict(row) for row in result.mappings().all()]
