import asyncio
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.calendar import CalendarNoteCreate, CalendarNoteUpdate
from app.services.calendar_service import CalendarService


MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "app"
    / "db"
    / "migrations"
    / "028_personal_calendar_notes.sql"
)


class FakeMappings:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows

    def one(self):
        return self.rows[0]

    def one_or_none(self):
        return self.rows[0] if self.rows else None


class FakeResult:
    def __init__(self, rows=(), scalar=None):
        self.rows = list(rows)
        self.scalar = scalar

    def mappings(self):
        return FakeMappings(self.rows)

    def scalar_one_or_none(self):
        return self.scalar


class FakeSession:
    def __init__(self, results=()):
        self.results = list(results)
        self.calls = []
        self.commits = 0

    async def execute(self, statement, params):
        self.calls.append((str(statement), params))
        return self.results.pop(0)

    async def commit(self):
        self.commits += 1


def test_calendar_note_schemas_reject_blank_or_client_owned_fields():
    with pytest.raises(ValidationError):
        CalendarNoteCreate(note_date=date(2026, 12, 14), title=" ", body="Some note")
    with pytest.raises(ValidationError):
        CalendarNoteCreate(
            note_date=date(2026, 12, 14),
            title="Reminder",
            body="Some note",
            user_id=999,
        )
    with pytest.raises(ValidationError):
        CalendarNoteUpdate()
    with pytest.raises(ValidationError):
        CalendarNoteUpdate(title=None)


def test_calendar_week_uses_local_midnights_and_requires_monday():
    start, end, week_end = CalendarService._week_bounds(
        date(2026, 12, 14),
        "Asia/Dhaka",
    )

    assert start.isoformat() == "2026-12-14T00:00:00+06:00"
    assert end.isoformat() == "2026-12-21T00:00:00+06:00"
    assert week_end == date(2026, 12, 21)
    with pytest.raises(HTTPException) as error:
        CalendarService._week_bounds(date(2026, 12, 15), "Asia/Dhaka")
    assert error.value.status_code == 422


def test_calendar_week_rejects_unknown_timezone():
    with pytest.raises(HTTPException) as error:
        CalendarService._week_bounds(date(2026, 12, 14), "Not/A-Timezone")
    assert error.value.status_code == 422


def test_calendar_week_queries_published_events_for_the_authorized_course_scope():
    session = FakeSession(
        results=[
            FakeResult(
                rows=[
                    {
                        "event_type": "ASSIGNMENT",
                        "event_id": 41,
                        "course_id": 9,
                        "course_code": "CSE-3102",
                        "course_name": "Software Design",
                        "title": "Project",
                        "start_at": datetime(2026, 12, 16, 12, tzinfo=timezone.utc),
                        "end_at": None,
                        "status": "PUBLISHED",
                        "submission_status": "UNSUBMITTED",
                        "room": None,
                    }
                ]
            ),
            FakeResult(),
        ]
    )

    week = asyncio.run(
        CalendarService.get_week(
            date(2026, 12, 14),
            "Asia/Dhaka",
            {"role": "student", "user_id": 17},
            session,
        )
    )

    assert len(week["events"]) == 1
    assert week["events"][0]["event_type"] == "ASSIGNMENT"
    event_sql, event_params = session.calls[0]
    assert "details" not in week["events"][0]
    assert "a.description" not in event_sql
    assert "cs.notes" not in event_sql
    assert "a.status = 'PUBLISHED'" in event_sql
    assert "q.status IN ('PUBLISHED', 'CLOSED')" in event_sql
    assert "qa.attempt_status" in event_sql
    assert "cs.class_date >= :week_start AND cs.class_date < :week_end" in event_sql
    assert "e.student_id = :user_id" in event_sql
    assert event_params["user_id"] == 17
    assert event_params["start_at"].isoformat() == "2026-12-14T00:00:00+06:00"
    assert event_params["end_at"].isoformat() == "2026-12-21T00:00:00+06:00"


def test_calendar_rejects_admins():
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            CalendarService.get_week(
                date(2026, 12, 14),
                "UTC",
                {"role": "admin", "user_id": 2},
                FakeSession(),
            )
        )
    assert error.value.status_code == 403


def test_personal_note_create_uses_authenticated_owner_and_rls_migration():
    session = FakeSession(
        results=[
            FakeResult(
                rows=[
                    {
                        "note_id": 8,
                        "note_date": date(2026, 12, 15),
                        "title": "Study",
                        "body": "Review lecture notes",
                        "created_at": datetime(2026, 12, 13, tzinfo=timezone.utc),
                        "updated_at": datetime(2026, 12, 13, tzinfo=timezone.utc),
                    }
                ]
            )
        ]
    )

    note = asyncio.run(
        CalendarService.create_note(
            CalendarNoteCreate(
                note_date=date(2026, 12, 15),
                title=" Study ",
                body=" Review lecture notes ",
            ),
            {"role": "student", "user_id": 21},
            session,
        )
    )

    assert note["note_id"] == 8
    assert session.calls[0][1]["user_id"] == 21
    assert session.commits == 1
    migration = MIGRATION_PATH.read_text(encoding="utf-8")
    assert "ALTER TABLE public.calendar_notes FORCE ROW LEVEL SECURITY" in migration
    assert "user_id = public.current_app_user_id()" in migration
    assert "public.current_app_user_role() = 'STUDENT'" in migration


def test_personal_note_update_is_owner_scoped_and_missing_notes_are_not_disclosed():
    session = FakeSession(results=[FakeResult()])

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            CalendarService.update_note(
                999,
                CalendarNoteUpdate(title="Updated"),
                {"role": "student", "user_id": 21},
                session,
            )
        )

    assert error.value.status_code == 404
    update_sql, params = session.calls[0]
    assert "WHERE note_id = :note_id AND user_id = :user_id" in update_sql
    assert params["user_id"] == 21
    assert session.commits == 0


def test_only_students_can_create_personal_notes():
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            CalendarService.create_note(
                CalendarNoteCreate(
                    note_date=date(2026, 12, 15),
                    title="Study",
                    body="Review notes",
                ),
                {"role": "teacher", "user_id": 10},
                FakeSession(),
            )
        )
    assert error.value.status_code == 403


def test_runtime_database_guard_requires_the_calendar_notes_migration():
    database_source = (
        Path(__file__).parents[1] / "app" / "db" / "database.py"
    ).read_text(encoding="utf-8")

    assert "to_regclass('public.calendar_notes')" in database_source
    assert "app/db/migrations/028_personal_calendar_notes.sql" in database_source
