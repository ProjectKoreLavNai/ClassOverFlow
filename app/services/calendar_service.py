from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.calendar import CalendarNoteCreate, CalendarNoteUpdate
from app.services.assignment_audience import assigned_to


class CalendarService:
    _UPDATABLE_NOTE_COLUMNS = frozenset({"note_date", "title", "body"})

    @staticmethod
    def _require_database(session: AsyncSession | None) -> None:
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Calendar operations require PostgreSQL storage",
            )

    @staticmethod
    def _require_calendar_role(user: dict) -> None:
        if user.get("role") not in ("teacher", "student"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Calendar access required")

    @staticmethod
    def _require_note_role(user: dict) -> None:
        if user.get("role") != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student notes access required")

    @staticmethod
    def _week_bounds(week_start: date, timezone_name: str) -> tuple[datetime, datetime, date]:
        if week_start.weekday() != 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="week_start must be a Monday",
            )
        try:
            local_timezone = ZoneInfo(timezone_name)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="timezone must be a valid IANA timezone",
            ) from exc

        week_end = week_start + timedelta(days=7)
        start_at = datetime.combine(week_start, time.min, tzinfo=local_timezone)
        end_at = datetime.combine(week_end, time.min, tzinfo=local_timezone)
        return start_at, end_at, week_end

    @staticmethod
    async def get_week(
        week_start: date,
        timezone_name: str,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        CalendarService._require_calendar_role(user)
        CalendarService._require_database(session)
        start_at, end_at, week_end = CalendarService._week_bounds(week_start, timezone_name)

        if user["role"] == "teacher":
            course_scope = "c.teacher_id = :user_id"
            assignment_scope = course_scope
        else:
            course_scope = (
                "EXISTS (SELECT 1 FROM public.enrollments e "
                "WHERE e.course_id = c.course_id AND e.student_id = :user_id)"
            )
            assignment_scope = f"{course_scope} AND {assigned_to(':user_id')}"

        result = await session.execute(
            text(
                "SELECT event_type, event_id, course_id, course_code, course_name, title, "
                "       start_at, end_at, status, submission_status, room "
                "FROM ("
                "  SELECT 'ASSIGNMENT'::text AS event_type, a.assignment_id AS event_id, "
                "         c.course_id, c.course_code, c.course_name, a.title, "
                "         a.deadline AS start_at, NULL::timestamptz AS end_at, "
                "         a.status::text AS status, "
                "         latest.status::text AS submission_status, NULL::text AS room "
                "  FROM public.assignments a "
                "  JOIN public.courses c ON c.course_id = a.course_id "
                "  LEFT JOIN LATERAL ("
                "    SELECT s.status FROM public.submissions s "
                "    WHERE s.assignment_id = a.assignment_id "
                "      AND s.student_id = :user_id AND :user_role = 'student' "
                "    ORDER BY s.attempt_number DESC, s.submission_id DESC LIMIT 1"
                "  ) latest ON TRUE "
                f"  WHERE {assignment_scope} AND a.status = 'PUBLISHED' "
                "    AND a.deadline >= :start_at AND a.deadline < :end_at "
                "  UNION ALL "
                "  SELECT 'QUIZ'::text AS event_type, q.quiz_id AS event_id, "
                "         c.course_id, c.course_code, c.course_name, q.title, "
                "         q.start_time AS start_at, q.end_time AS end_at, "
                "         q.status::text AS status, latest_attempt.attempt_status::text AS submission_status, "
                "         NULL::text AS room "
                "  FROM public.quizzes q "
                "  JOIN public.courses c ON c.course_id = q.course_id "
                "  LEFT JOIN LATERAL ("
                "    SELECT qa.attempt_status FROM public.quiz_attempts qa "
                "    WHERE qa.quiz_id = q.quiz_id "
                "      AND qa.student_id = :user_id AND :user_role = 'student' "
                "    ORDER BY qa.started_at DESC LIMIT 1"
                "  ) latest_attempt ON TRUE "
                f"  WHERE {course_scope} AND q.status IN ('PUBLISHED', 'CLOSED') "
                "    AND (q.start_time IS NOT NULL OR q.end_time IS NOT NULL) "
                "    AND COALESCE(q.start_time, q.end_time) < :end_at "
                "    AND COALESCE(q.end_time, q.start_time) >= :start_at "
                "  UNION ALL "
                "  SELECT 'CLASS'::text AS event_type, cs.schedule_id AS event_id, "
                "         c.course_id, c.course_code, c.course_name, c.course_name AS title, "
                "         (cs.class_date + cs.start_time) AT TIME ZONE :timezone AS start_at, "
                "         (cs.class_date + cs.end_time) AT TIME ZONE :timezone AS end_at, "
                "         NULL::text AS status, NULL::text AS submission_status, cs.room "
                "  FROM public.class_schedules cs "
                "  JOIN public.courses c ON c.course_id = cs.course_id "
                f"  WHERE {course_scope} AND cs.class_date >= :week_start AND cs.class_date < :week_end"
                ") calendar_events "
                "ORDER BY start_at NULLS LAST, event_type, event_id"
            ),
            {
                "user_id": user["user_id"],
                "user_role": user["role"],
                "week_start": week_start,
                "week_end": week_end,
                "start_at": start_at,
                "end_at": end_at,
                "timezone": timezone_name,
            },
        )
        events = [dict(row) for row in result.mappings().all()]

        notes = []
        if user["role"] == "student":
            note_result = await session.execute(
                text(
                    "SELECT note_id, note_date, title, body, created_at, updated_at "
                    "FROM public.calendar_notes "
                    "WHERE user_id = :user_id AND note_date >= :week_start AND note_date < :week_end "
                    "ORDER BY note_date, note_id"
                ),
                {
                    "user_id": user["user_id"],
                    "week_start": week_start,
                    "week_end": week_end,
                },
            )
            notes = [dict(row) for row in note_result.mappings().all()]

        return {
            "week_start": week_start,
            "week_end": week_end,
            "timezone": timezone_name,
            "events": events,
            "notes": notes,
        }

    @staticmethod
    async def create_note(
        payload: CalendarNoteCreate,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        CalendarService._require_note_role(user)
        CalendarService._require_database(session)
        result = await session.execute(
            text(
                "INSERT INTO public.calendar_notes (user_id, note_date, title, body) "
                "VALUES (:user_id, :note_date, :title, :body) "
                "RETURNING note_id, note_date, title, body, created_at, updated_at"
            ),
            {
                "user_id": user["user_id"],
                "note_date": payload.note_date,
                "title": payload.title,
                "body": payload.body,
            },
        )
        note = dict(result.mappings().one())
        await session.commit()
        return note

    @staticmethod
    async def update_note(
        note_id: int,
        payload: CalendarNoteUpdate,
        user: dict,
        session: AsyncSession | None,
    ) -> dict:
        CalendarService._require_note_role(user)
        CalendarService._require_database(session)
        values = payload.model_dump(exclude_unset=True)
        invalid = set(values) - CalendarService._UPDATABLE_NOTE_COLUMNS
        if invalid:
            raise ValueError(f"Unsupported calendar note update columns: {sorted(invalid)}")
        if not values:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="At least one field must be provided",
            )
        assignments = ", ".join(f"{field} = :{field}" for field in values)
        values.update({"note_id": note_id, "user_id": user["user_id"]})
        result = await session.execute(
            text(
                "UPDATE public.calendar_notes SET "
                f"{assignments}, updated_at = NOW() "
                "WHERE note_id = :note_id AND user_id = :user_id "
                "RETURNING note_id, note_date, title, body, created_at, updated_at"
            ),
            values,
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Calendar note not found")
        await session.commit()
        return dict(row)

    @staticmethod
    async def delete_note(
        note_id: int,
        user: dict,
        session: AsyncSession | None,
    ) -> None:
        CalendarService._require_note_role(user)
        CalendarService._require_database(session)
        result = await session.execute(
            text(
                "DELETE FROM public.calendar_notes "
                "WHERE note_id = :note_id AND user_id = :user_id RETURNING note_id"
            ),
            {"note_id": note_id, "user_id": user["user_id"]},
        )
        if result.scalar_one_or_none() is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Calendar note not found")
        await session.commit()
