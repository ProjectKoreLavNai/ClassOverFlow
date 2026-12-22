from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.course_service import CourseService


class AssignmentWeightService:
    @staticmethod
    async def save(
        course_id: int,
        weights: dict[int, object],
        user: dict,
        session: AsyncSession | None,
    ) -> list[dict]:
        """Save weights; database triggers then recalculate the affected gradebook marks."""
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Assignment operations require PostgreSQL storage",
            )
        await CourseService.require_course_owner(course_id, user, session)
        result = await session.execute(
            text(
                "SELECT assignment_id, weight FROM public.assignments "
                "WHERE course_id = :course_id ORDER BY assignment_id FOR UPDATE"
            ),
            {"course_id": course_id},
        )
        current = {row["assignment_id"]: row["weight"] for row in result.mappings().all()}
        if not weights.keys() <= current.keys():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Every assignment must belong to this course",
            )
        changed = {
            assignment_id: weight
            for assignment_id, weight in weights.items()
            if weight != current[assignment_id]
        }
        if changed:
            # One statement, so the triggers only ever see (and audit) the final weights.
            await session.execute(
                text(
                    "UPDATE public.assignments a SET weight = v.weight "
                    "FROM unnest(CAST(:assignment_ids AS integer[]), CAST(:weights AS numeric[])) "
                    "AS v(assignment_id, weight) WHERE a.assignment_id = v.assignment_id"
                ),
                {"assignment_ids": list(changed), "weights": list(changed.values())},
            )
        await session.commit()
        return [
            {"assignment_id": assignment_id, "weight": float(weight)}
            for assignment_id, weight in {**current, **weights}.items()
        ]
