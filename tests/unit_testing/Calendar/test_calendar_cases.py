# run: PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/Calendar/test_calendar_cases.py
import asyncio
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.calendar import CalendarNoteCreate, CalendarNoteUpdate
from app.services.calendar_service import CalendarService


ROOT = Path(__file__).parents[3]
MIGRATION_PATH = ROOT / "app" / "db" / "migrations" / "028_personal_calendar_notes.sql"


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

    def scalar_one(self):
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


def _week_event(event_type, event_id, submission_status=None):
    return {
        "event_type": event_type,
        "event_id": event_id,
        "course_id": 9,
        "course_code": "CSE-3102",
        "course_name": "Software Design",
        "title": f"{event_type.title()} {event_id}",
        "start_at": datetime(2026, 12, 16, 12, tzinfo=timezone.utc),
        "end_at": None,
        "status": "PUBLISHED",
        "submission_status": submission_status,
        "room": None,
    }


def _note_payload():
    return CalendarNoteCreate(
        note_date=date(2026, 12, 15),
        title="Study",
        body="Review notes",
    )


def test_cal_01_calendar_note_create_payload_validation():
    valid = CalendarNoteCreate(
        note_date=date(2026, 12, 14),
        title="x" * 120,
        body="y" * 5000,
    )
    assert len(valid.title) == 120
    assert len(valid.body) == 5000

    invalid_payloads = (
        {"note_date": date(2026, 12, 14), "title": " ", "body": "Note"},
        {"note_date": date(2026, 12, 14), "title": "Title", "body": "  "},
        {"note_date": date(2026, 12, 14), "title": "x" * 121, "body": "Note"},
        {"note_date": date(2026, 12, 14), "title": "Title", "body": "y" * 5001},
        {
            "note_date": date(2026, 12, 14),
            "title": "Title",
            "body": "Note",
            "unexpected": True,
        },
    )
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            CalendarNoteCreate(**payload)


def test_cal_02_calendar_note_update_payload_validation():
    assert CalendarNoteUpdate(title=" Updated ").title == "Updated"
    assert CalendarNoteUpdate(title=" Updated ").model_dump(exclude_unset=True) == {
        "title": "Updated"
    }

    for payload in (
        {},
        {"note_date": None},
        {"title": None},
        {"body": None},
        {"title": " "},
        {"body": "  "},
        {"title": "x" * 121},
        {"body": "y" * 5001},
        {"unexpected": True},
    ):
        with pytest.raises(ValidationError):
            CalendarNoteUpdate(**payload)


def test_cal_03_week_bounds_use_timezone_local_midnights():
    start, end, week_end = CalendarService._week_bounds(
        date(2026, 12, 14),
        "Asia/Dhaka",
    )

    assert start.isoformat() == "2026-12-14T00:00:00+06:00"
    assert end.isoformat() == "2026-12-21T00:00:00+06:00"
    assert week_end == date(2026, 12, 21)


def test_cal_04_week_bounds_reject_non_monday():
    with pytest.raises(HTTPException) as error:
        CalendarService._week_bounds(date(2026, 12, 15), "Asia/Dhaka")

    assert error.value.status_code == 422
    assert "Monday" in error.value.detail


def test_cal_05_week_bounds_reject_invalid_timezone():
    with pytest.raises(HTTPException) as error:
        CalendarService._week_bounds(date(2026, 12, 14), "Not/A-Timezone")

    assert error.value.status_code == 422
    assert "timezone" in error.value.detail


def test_cal_06_student_week_includes_course_events_and_personal_notes():
    events = [
        _week_event("ASSIGNMENT", 41, "UNSUBMITTED"),
        _week_event("QUIZ", 42, "IN_PROGRESS"),
        _week_event("CLASS", 43),
    ]
    notes = [
        {
            "note_id": 8,
            "note_date": date(2026, 12, 15),
            "title": "Study",
            "body": "Review notes",
        }
    ]
    session = FakeSession([FakeResult(rows=events), FakeResult(rows=notes)])

    week = asyncio.run(
        CalendarService.get_week(
            date(2026, 12, 14),
            "Asia/Dhaka",
            {"role": "student", "user_id": 17},
            session,
        )
    )

    assert [event["event_type"] for event in week["events"]] == [
        "ASSIGNMENT",
        "QUIZ",
        "CLASS",
    ]
    assert week["notes"] == notes
    event_sql, event_params = session.calls[0]
    assert "a.status = 'PUBLISHED'" in event_sql
    assert "q.status IN ('PUBLISHED', 'CLOSED')" in event_sql
    assert "public.class_schedules" in event_sql
    assert "e.student_id = :user_id" in event_sql
    assert event_params["user_id"] == 17
    assert event_params["start_at"].isoformat() == "2026-12-14T00:00:00+06:00"
    assert event_params["end_at"].isoformat() == "2026-12-21T00:00:00+06:00"


def test_cal_07_teacher_week_is_limited_to_taught_courses_without_personal_notes():
    session = FakeSession([FakeResult(rows=[_week_event("CLASS", 43)])])

    week = asyncio.run(
        CalendarService.get_week(
            date(2026, 12, 14),
            "UTC",
            {"role": "teacher", "user_id": 12},
            session,
        )
    )

    assert len(week["events"]) == 1
    assert week["notes"] == []
    assert len(session.calls) == 1
    event_sql, event_params = session.calls[0]
    assert "c.teacher_id = :user_id" in event_sql
    assert event_params["user_id"] == 12


def test_cal_08_student_week_queries_latest_assignment_and_quiz_statuses():
    events = [
        _week_event("ASSIGNMENT", 41, "SUBMITTED"),
        _week_event("QUIZ", 42, "COMPLETED"),
    ]
    session = FakeSession([FakeResult(rows=events), FakeResult()])

    week = asyncio.run(
        CalendarService.get_week(
            date(2026, 12, 14),
            "UTC",
            {"role": "student", "user_id": 17},
            session,
        )
    )

    assert [event["submission_status"] for event in week["events"]] == [
        "SUBMITTED",
        "COMPLETED",
    ]
    event_sql = session.calls[0][0]
    assert "ORDER BY s.attempt_number DESC, s.submission_id DESC LIMIT 1" in event_sql
    assert "ORDER BY qa.started_at DESC LIMIT 1" in event_sql


def test_cal_09_admin_is_denied_calendar_events_and_note_access():
    with pytest.raises(HTTPException) as week_error:
        asyncio.run(
            CalendarService.get_week(
                date(2026, 12, 14),
                "UTC",
                {"role": "admin", "user_id": 2},
                FakeSession(),
            )
        )
    assert week_error.value.status_code == 403

    operations = (
        lambda: CalendarService.create_note(
            _note_payload(), {"role": "admin", "user_id": 2}, FakeSession()
        ),
        lambda: CalendarService.update_note(
            8,
            CalendarNoteUpdate(title="Updated"),
            {"role": "admin", "user_id": 2},
            FakeSession(),
        ),
        lambda: CalendarService.delete_note(
            8, {"role": "admin", "user_id": 2}, FakeSession()
        ),
    )
    for operation in operations:
        with pytest.raises(HTTPException) as error:
            asyncio.run(operation())
        assert error.value.status_code == 403


def test_cal_10_calendar_operations_require_database_session():
    operations = (
        lambda: CalendarService.get_week(
            date(2026, 12, 14), "UTC", {"role": "student", "user_id": 2}, None
        ),
        lambda: CalendarService.create_note(
            _note_payload(), {"role": "student", "user_id": 2}, None
        ),
        lambda: CalendarService.update_note(
            8, CalendarNoteUpdate(title="Updated"), {"role": "student", "user_id": 2}, None
        ),
        lambda: CalendarService.delete_note(8, {"role": "student", "user_id": 2}, None),
    )
    for operation in operations:
        with pytest.raises(HTTPException) as error:
            asyncio.run(operation())
        assert error.value.status_code == 503


def test_cal_11_create_note_trims_text_and_uses_authenticated_owner():
    session = FakeSession(
        [
            FakeResult(
                rows=[
                    {
                        "note_id": 8,
                        "note_date": date(2026, 12, 15),
                        "title": "Study",
                        "body": "Review notes",
                    }
                ]
            )
        ]
    )
    payload = CalendarNoteCreate(
        note_date=date(2026, 12, 15),
        title=" Study ",
        body=" Review notes ",
    )

    note = asyncio.run(
        CalendarService.create_note(payload, {"role": "student", "user_id": 21}, session)
    )

    assert note["note_id"] == 8
    assert session.calls[0][1] == {
        "user_id": 21,
        "note_date": date(2026, 12, 15),
        "title": "Study",
        "body": "Review notes",
    }
    assert session.commits == 1


def test_cal_12_non_students_cannot_create_personal_notes():
    for role in ("teacher", "admin"):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                CalendarService.create_note(
                    _note_payload(),
                    {"role": role, "user_id": 10},
                    FakeSession(),
                )
            )
        assert error.value.status_code == 403


def test_cal_13_update_note_changes_only_supplied_fields_for_owner():
    updated_note = {
        "note_id": 8,
        "note_date": date(2026, 12, 15),
        "title": "Updated",
        "body": "Review notes",
    }
    session = FakeSession([FakeResult(rows=[updated_note])])

    result = asyncio.run(
        CalendarService.update_note(
            8,
            CalendarNoteUpdate(title="Updated"),
            {"role": "student", "user_id": 21},
            session,
        )
    )

    update_sql, params = session.calls[0]
    assert result == updated_note
    assert "title = :title" in update_sql
    assert "body = :body" not in update_sql
    assert "note_date = :note_date" not in update_sql
    assert params == {"title": "Updated", "note_id": 8, "user_id": 21}
    assert "WHERE note_id = :note_id AND user_id = :user_id" in update_sql
    assert session.commits == 1


def test_cal_14_update_missing_or_inaccessible_note_returns_not_found():
    session = FakeSession([FakeResult()])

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
    assert error.value.detail == "Calendar note not found"
    assert "WHERE note_id = :note_id AND user_id = :user_id" in session.calls[0][0]
    assert session.calls[0][1]["user_id"] == 21
    assert session.commits == 0


def test_cal_15_delete_owned_note_commits_and_uses_owner_scope():
    session = FakeSession([FakeResult(scalar=8)])

    result = asyncio.run(
        CalendarService.delete_note(8, {"role": "student", "user_id": 21}, session)
    )

    delete_sql, params = session.calls[0]
    assert result is None
    assert "WHERE note_id = :note_id AND user_id = :user_id" in delete_sql
    assert params == {"note_id": 8, "user_id": 21}
    assert session.commits == 1


def test_cal_16_delete_missing_or_inaccessible_note_returns_not_found():
    session = FakeSession([FakeResult(scalar=None)])

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            CalendarService.delete_note(999, {"role": "student", "user_id": 21}, session)
        )

    assert error.value.status_code == 404
    assert error.value.detail == "Calendar note not found"
    assert session.calls[0][1]["user_id"] == 21
    assert session.commits == 0


def test_cal_17_non_students_cannot_update_or_delete_personal_notes():
    for role in ("teacher", "admin"):
        operations = (
            lambda role=role: CalendarService.update_note(
                8,
                CalendarNoteUpdate(title="Updated"),
                {"role": role, "user_id": 10},
                FakeSession(),
            ),
            lambda role=role: CalendarService.delete_note(
                8, {"role": role, "user_id": 10}, FakeSession()
            ),
        )
        for operation in operations:
            with pytest.raises(HTTPException) as error:
                asyncio.run(operation())
            assert error.value.status_code == 403


def test_cal_18_calendar_notes_migration_enforces_owner_rls_and_grants():
    migration = MIGRATION_PATH.read_text(encoding="utf-8")

    assert "ALTER TABLE public.calendar_notes ENABLE ROW LEVEL SECURITY" in migration
    assert "ALTER TABLE public.calendar_notes FORCE ROW LEVEL SECURITY" in migration
    assert "CREATE POLICY calendar_notes_owner_policy" in migration
    assert "user_id = public.current_app_user_id()" in migration
    assert "public.current_app_user_role() = 'STUDENT'" in migration
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.calendar_notes" in migration
    assert "GRANT USAGE, SELECT ON SEQUENCE public.calendar_notes_note_id_seq" in migration


def test_cal_19_runtime_database_guard_reports_missing_calendar_migration(monkeypatch):
    import app.db.database as database

    class FakeConnection:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        async def execute(self, statement):
            sql = str(statement)
            if "to_regprocedure" in sql:
                return FakeResult(scalar=True)
            if "to_regclass('public.calendar_notes')" in sql:
                return FakeResult(scalar=False)
            raise AssertionError(f"Unexpected database guard query: {sql}")

    class FakeEngine:
        def connect(self):
            return FakeConnection()

    monkeypatch.setattr(database, "engine", FakeEngine())
    monkeypatch.setattr(
        database,
        "settings",
        SimpleNamespace(allow_bypassrls_database=True),
    )

    with pytest.raises(RuntimeError, match="Personal calendar-notes migration 028 is missing"):
        asyncio.run(database.check_database_connection())
