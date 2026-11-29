from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


_TOPIC_COLUMNS = """
    topic_id,
    course_id,
    topic_name,
    description,
    sequence_no,
    weightage_pct::float8 AS weightage_pct,
    is_completed,
    completed_at
"""


class TopicRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_by_course(self, course_id: int) -> list[dict]:
        result = await self.session.execute(
            text(
                f"SELECT {_TOPIC_COLUMNS} "
                "FROM public.topics "
                "WHERE course_id = :course_id "
                "ORDER BY sequence_no ASC, topic_id ASC"
            ),
            {"course_id": course_id},
        )
        return [dict(row) for row in result.mappings().all()]

    async def get_by_id(self, course_id: int, topic_id: int) -> dict | None:
        result = await self.session.execute(
            text(
                f"SELECT {_TOPIC_COLUMNS} "
                "FROM public.topics "
                "WHERE course_id = :course_id AND topic_id = :topic_id"
            ),
            {"course_id": course_id, "topic_id": topic_id},
        )
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    async def next_sequence_no(self, course_id: int) -> int:
        result = await self.session.execute(
            text(
                "SELECT COALESCE(MAX(sequence_no), 0) + 1 "
                "FROM public.topics "
                "WHERE course_id = :course_id"
            ),
            {"course_id": course_id},
        )
        return int(result.scalar_one())

    async def create(
        self,
        *,
        course_id: int,
        topic_name: str,
        description: str | None,
        weightage_pct: float,
        sequence_no: int | None = None,
    ) -> dict:
        seq = sequence_no if sequence_no is not None else await self.next_sequence_no(course_id)
        result = await self.session.execute(
            text(
                "INSERT INTO public.topics "
                "(course_id, topic_name, description, sequence_no, weightage_pct, is_completed, completed_at) "
                "VALUES (:course_id, :topic_name, :description, :sequence_no, :weightage_pct, FALSE, NULL) "
                f"RETURNING {_TOPIC_COLUMNS}"
            ),
            {
                "course_id": course_id,
                "topic_name": topic_name,
                "description": description,
                "sequence_no": seq,
                "weightage_pct": weightage_pct,
            },
        )
        return dict(result.mappings().one())

    async def update(
        self,
        *,
        course_id: int,
        topic_id: int,
        fields: dict,
    ) -> dict | None:
        if not fields:
            return await self.get_by_id(course_id, topic_id)

        set_clauses: list[str] = []
        params: dict = {"course_id": course_id, "topic_id": topic_id}

        for key in ("topic_name", "description", "weightage_pct"):
            if key in fields:
                set_clauses.append(f"{key} = :{key}")
                params[key] = fields[key]

        if "is_completed" in fields:
            is_completed = bool(fields["is_completed"])
            set_clauses.append("is_completed = :is_completed")
            params["is_completed"] = is_completed
            # Maintain chk_topic_completion_time invariant in SQL
            if is_completed:
                set_clauses.append("completed_at = COALESCE(completed_at, NOW())")
            else:
                set_clauses.append("completed_at = NULL")

        result = await self.session.execute(
            text(
                f"UPDATE public.topics SET {', '.join(set_clauses)} "
                "WHERE course_id = :course_id AND topic_id = :topic_id "
                f"RETURNING {_TOPIC_COLUMNS}"
            ),
            params,
        )
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None
