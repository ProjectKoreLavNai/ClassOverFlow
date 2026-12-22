"""Who an assignment is given to: the whole class or selected students."""

from __future__ import annotations

from collections.abc import Collection

from fastapi import HTTPException, status
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession


def assigned_to(student_sql: str) -> str:
    """SQL condition: assignment ``a`` is given to ``student_sql`` (a column or bind name).

    Queries need this as well as the RLS policy, because BYPASSRLS connections skip policies.
    """
    return (
        "(a.audience = 'ALL' OR EXISTS ("
        "SELECT 1 FROM public.assignment_recipients recipient "
        "WHERE recipient.assignment_id = a.assignment_id "
        f"AND recipient.student_id = {student_sql}))"
    )


class AssignmentAudience:
    @staticmethod
    async def assigned_student_ids(session: AsyncSession, assignment_id: int) -> set[int]:
        """Enrolled students who currently have this assignment."""
        result = await session.execute(
            text(
                "SELECT e.student_id FROM public.assignments a "
                "JOIN public.enrollments e ON e.course_id = a.course_id "
                f"WHERE a.assignment_id = :assignment_id AND {assigned_to('e.student_id')}"
            ),
            {"assignment_id": assignment_id},
        )
        return set(result.scalars().all())

    @staticmethod
    async def replace(
        session: AsyncSession,
        assignment_id: int,
        course_id: int,
        student_ids: Collection[int] | None,
    ) -> set[int]:
        """Give the assignment to ``student_ids`` (None: everyone); return newly added students.

        The caller holds a lock on the assignment row, so no upload can start in between.
        """
        before = await AssignmentAudience.assigned_student_ids(session, assignment_id)
        if student_ids is not None:
            selected = set(student_ids)
            enrolled_result = await session.execute(
                text("SELECT student_id FROM public.enrollments WHERE course_id = :course_id"),
                {"course_id": course_id},
            )
            enrolled = set(enrolled_result.scalars().all())
            if not selected <= enrolled:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Every selected student must be enrolled in this course",
                )
            started_result = await session.execute(
                text(
                    "SELECT DISTINCT student_id FROM public.submissions "
                    "WHERE assignment_id = :assignment_id"
                ),
                {"assignment_id": assignment_id},
            )
            if (set(started_result.scalars().all()) & enrolled) - selected:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A student who has already started this assignment cannot be removed from it",
                )

        await session.execute(
            text("UPDATE public.assignments SET audience = :audience WHERE assignment_id = :assignment_id"),
            {
                "audience": "ALL" if student_ids is None else "SELECTED",
                "assignment_id": assignment_id,
            },
        )
        # Students who left the course keep their entry, so rejoining restores their work.
        await session.execute(
            text(
                "DELETE FROM public.assignment_recipients recipient "
                "USING public.enrollments e "
                "WHERE recipient.assignment_id = :assignment_id "
                "AND e.course_id = :course_id AND e.student_id = recipient.student_id"
            ),
            {"assignment_id": assignment_id, "course_id": course_id},
        )
        if student_ids is None:
            after = await AssignmentAudience.assigned_student_ids(session, assignment_id)
        else:
            after = set(student_ids)
            await session.execute(
                text(
                    "INSERT INTO public.assignment_recipients (assignment_id, student_id) "
                    "VALUES (:assignment_id, :student_id)"
                ),
                [
                    {"assignment_id": assignment_id, "student_id": student_id}
                    for student_id in sorted(after)
                ],
            )
        return after - before

    @staticmethod
    async def attach(assignments: list[dict], session: AsyncSession) -> list[dict]:
        """Add ``student_ids`` for the teacher: None means the whole class."""
        for item in assignments:
            item["student_ids"] = None
        selected = {
            item["assignment_id"]: item
            for item in assignments
            if item.get("audience") == "SELECTED"
        }
        if not selected:
            return assignments
        for item in selected.values():
            item["student_ids"] = []
        result = await session.execute(
            text(
                "SELECT recipient.assignment_id, recipient.student_id "
                "FROM public.assignment_recipients recipient "
                "JOIN public.assignments a ON a.assignment_id = recipient.assignment_id "
                "JOIN public.enrollments e ON e.course_id = a.course_id "
                "AND e.student_id = recipient.student_id "
                "WHERE recipient.assignment_id IN :assignment_ids "
                "ORDER BY recipient.assignment_id, recipient.student_id"
            ).bindparams(bindparam("assignment_ids", expanding=True)),
            {"assignment_ids": list(selected)},
        )
        for row in result.mappings().all():
            selected[row["assignment_id"]]["student_ids"].append(row["student_id"])
        return assignments
