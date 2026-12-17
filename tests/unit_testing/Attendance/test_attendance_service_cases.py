#run: PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/Attendance/test_attendance_service_cases.py
from datetime import date, timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.repositories.gradebook_repository import GradebookRepository
from app.schemas.gradebook import AttendanceRecordInput, AttendanceSave
from app.services.course_service import CourseService
from app.services.gradebook_service import GradebookService


def _attendance_payload(session_date=None, records=None):
    return AttendanceSave(
        session_date=session_date or date.today(),
        records=records
        if records is not None
        else [
            AttendanceRecordInput(student_id=1, status="PRESENT"),
            AttendanceRecordInput(student_id=2, status="ABSENT"),
        ],
    )


def _user(role="teacher", user_id=10):
    return {"user_id": user_id, "email": f"{role}@example.edu", "role": role}


def _stub_course_owner(monkeypatch, side_effect=None):
    owner_check = AsyncMock(side_effect=side_effect)
    monkeypatch.setattr(CourseService, "require_course_owner", owner_check)
    return owner_check


def _stub_attendance_repository(monkeypatch, enrolled_ids=None, save_side_effect=None):
    repository = AsyncMock()
    repository.enrolled_student_ids = AsyncMock(
        return_value={1, 2} if enrolled_ids is None else enrolled_ids
    )
    repository.save_attendance = AsyncMock(
        return_value={"session_id": 41}, side_effect=save_side_effect
    )
    monkeypatch.setattr(
        "app.services.gradebook_service.GradebookRepository",
        lambda session: repository,
    )
    return repository


@pytest.mark.parametrize(
    "payload",
    [
        {"session_date": date.today(), "records": [{"student_id": 1}]},
        {"session_date": date.today(), "records": [{"student_id": 0, "status": "PRESENT"}]},
        {"session_date": date.today(), "records": [{"student_id": -1, "status": "ABSENT"}]},
        {"session_date": date.today(), "records": [{"student_id": 1, "status": "LATE"}]},
        {"session_date": "not-a-date", "records": [{"student_id": 1, "status": "PRESENT"}]},
        {"records": [{"student_id": 1, "status": "PRESENT"}]},
        {"session_date": date.today()},
    ],
)
def test_at01_attendance_payload_rejects_invalid_fields(payload):
    with pytest.raises(ValidationError):
        AttendanceSave(**payload)


def test_at01_attendance_payload_accepts_valid_fields():
    payload = AttendanceSave(
        session_date=date.today(),
        records=[
            {"student_id": 1, "status": "PRESENT"},
            {"student_id": 2, "status": "ABSENT"},
        ],
    )
    assert [record.status for record in payload.records] == ["PRESENT", "ABSENT"]


@pytest.mark.parametrize("session_date", [date.today() + timedelta(days=1)])
def test_at02_future_attendance_date_is_rejected_before_persistence(
    session_date, monkeypatch
):
    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    repository = _stub_attendance_repository(monkeypatch)

    with pytest.raises(HTTPException) as error:
        import asyncio

        asyncio.run(
            GradebookService.save_attendance(
                7, _attendance_payload(session_date), _user(), session
            )
        )

    assert error.value.status_code == 422
    assert error.value.detail == "Attendance date cannot be in the future"
    repository.save_attendance.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize("session_date", [date.today(), date.today() - timedelta(days=1)])
def test_at03_today_and_past_attendance_dates_reach_persistence(
    session_date, monkeypatch
):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    repository = _stub_attendance_repository(monkeypatch)

    result = asyncio.run(
        GradebookService.save_attendance(
            7, _attendance_payload(session_date), _user(), session
        )
    )

    assert result == {"session_id": 41}
    repository.save_attendance.assert_awaited_once()
    session.commit.assert_awaited_once()


@pytest.mark.parametrize("role", ["student", "admin", "unknown"])
def test_at04_non_teachers_cannot_save_attendance(role):
    import asyncio

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            GradebookService.save_attendance(
                7, _attendance_payload(), _user(role), AsyncMock()
            )
        )

    assert error.value.status_code == 403
    assert error.value.detail == "Teacher access required"


def test_at05_non_owner_teacher_cannot_save_attendance(monkeypatch):
    import asyncio

    session = AsyncMock()
    owner_error = HTTPException(status_code=403, detail="Course owner access required")
    owner_check = _stub_course_owner(monkeypatch, side_effect=owner_error)
    repository = _stub_attendance_repository(monkeypatch)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            GradebookService.save_attendance(
                7, _attendance_payload(), _user(), session
            )
        )

    assert error.value.status_code == 403
    owner_check.assert_awaited_once()
    repository.save_attendance.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_at06_missing_database_session_returns_service_unavailable():
    import asyncio

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            GradebookService.save_attendance(
                7, _attendance_payload(), _user(), None
            )
        )

    assert error.value.status_code == 503
    assert error.value.detail == "Persistent gradebook storage is unavailable"


@pytest.mark.parametrize(
    "records",
    [
        [{"student_id": 1, "status": "PRESENT"}],
        [
            {"student_id": 1, "status": "PRESENT"},
            {"student_id": 2, "status": "ABSENT"},
            {"student_id": 3, "status": "PRESENT"},
        ],
    ],
)
def test_at07_attendance_requires_exactly_the_enrolled_students(records, monkeypatch):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    repository = _stub_attendance_repository(monkeypatch)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            GradebookService.save_attendance(
                7, _attendance_payload(records=records), _user(), session
            )
        )

    assert error.value.status_code == 422
    assert error.value.detail == (
        "Attendance must include exactly one status for every enrolled student"
    )
    repository.save_attendance.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_at08_duplicate_student_records_are_rejected(monkeypatch):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    repository = _stub_attendance_repository(monkeypatch)
    records = [
        {"student_id": 1, "status": "PRESENT"},
        {"student_id": 1, "status": "ABSENT"},
    ]

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            GradebookService.save_attendance(
                7, _attendance_payload(records=records), _user(), session
            )
        )

    assert error.value.status_code == 422
    assert error.value.detail == "Duplicate student attendance records"
    repository.save_attendance.assert_not_awaited()
    session.commit.assert_not_awaited()


class _MappingRows:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class _RepositoryResult:
    def __init__(self, rows=None, scalar=None):
        self.rows = rows or []
        self.scalar = scalar

    def mappings(self):
        return _MappingRows(self.rows)

    def scalar_one(self):
        return self.scalar


class _AttendanceDbSession:
    def __init__(self, existing_sessions=None, new_session_id=41):
        self.existing_sessions = existing_sessions or []
        self.new_session_id = new_session_id
        self.executed = []

    async def execute(self, statement, params=None):
        sql = str(statement)
        self.executed.append((sql, params or {}))
        if "SELECT session_id, session_date" in sql:
            return _RepositoryResult(rows=self.existing_sessions)
        if "INSERT INTO public.attendance_sessions" in sql:
            return _RepositoryResult(scalar=self.new_session_id)
        return _RepositoryResult()


def test_at09_repository_creates_session_and_inserts_each_status():
    import asyncio

    db_session = _AttendanceDbSession(new_session_id=52)
    records = [
        {"student_id": 1, "status": "PRESENT"},
        {"student_id": 2, "status": "ABSENT"},
    ]

    result = asyncio.run(
        GradebookRepository(db_session).save_attendance(7, date.today(), records)
    )

    assert result == {"session_id": 52}
    insert_session = next(
        sql for sql, _ in db_session.executed if "INSERT INTO public.attendance_sessions" in sql
    )
    insert_records, params = next(
        (sql, params)
        for sql, params in db_session.executed
        if "INSERT INTO public.attendance_records" in sql
    )
    assert "VALUES (:session_id, :student_id_0, :status_0)" in insert_records
    assert params == {
        "session_id": 52,
        "student_id_0": 1,
        "status_0": "PRESENT",
        "student_id_1": 2,
        "status_1": "ABSENT",
    }
    assert insert_session


def test_at10_repository_reuses_session_and_upserts_student_statuses():
    import asyncio

    db_session = _AttendanceDbSession(
        existing_sessions=[{"session_id": 17, "session_date": date.today()}]
    )

    result = asyncio.run(
        GradebookRepository(db_session).save_attendance(
            7, date.today(), [{"student_id": 1, "status": "ABSENT"}]
        )
    )

    assert result == {"session_id": 17}
    assert not any(
        "INSERT INTO public.attendance_sessions" in sql for sql, _ in db_session.executed
    )
    record_insert = next(
        sql
        for sql, _ in db_session.executed
        if "INSERT INTO public.attendance_records" in sql
    )
    assert "ON CONFLICT (session_id, student_id) DO UPDATE SET status = EXCLUDED.status" in record_insert


def test_at11_duplicate_persisted_sessions_return_conflict(monkeypatch):
    import asyncio

    session = _AttendanceDbSession(
        existing_sessions=[
            {"session_id": 17, "session_date": date.today()},
            {"session_id": 18, "session_date": date.today()},
        ]
    )
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    _stub_course_owner(monkeypatch)
    repository = GradebookRepository(session)
    repository.enrolled_student_ids = AsyncMock(return_value={1, 2})
    monkeypatch.setattr(
        "app.services.gradebook_service.GradebookRepository",
        lambda db_session: repository,
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            GradebookService.save_attendance(
                7, _attendance_payload(), _user(), session
            )
        )

    assert error.value.status_code == 409
    assert error.value.detail == "Multiple attendance sessions already exist for this date"
    session.rollback.assert_awaited_once()


class _GradebookBundleResult:
    def __init__(self, bundle):
        self.bundle = bundle

    def mappings(self):
        return self

    def one(self):
        return self.bundle


class _GradebookReadSession:
    def __init__(self, bundle):
        self.bundle = bundle
        self.statement = ""
        self.params = {}

    async def execute(self, statement, params=None):
        self.statement = str(statement)
        self.params = params or {}
        return _GradebookBundleResult(self.bundle)


def _bundle(sessions, students, records):
    return {
        "sessions": sessions,
        "students": students,
        "marks": [],
        "records": records,
    }


def test_at12_student_attendance_percentages_cover_empty_and_fractional_cases():
    import asyncio

    no_sessions = _GradebookReadSession(
        _bundle(
            [],
            [{"student_id": 1, "full_name": "A", "username": "a"}],
            [],
        )
    )
    empty_result = asyncio.run(
        GradebookRepository(no_sessions).get_gradebook(7, _user("teacher"))
    )
    assert empty_result["students"][0]["attendance_percent"] is None

    fractional = _GradebookReadSession(
        _bundle(
            [
                {"session_id": 1, "session_date": "2026-01-01"},
                {"session_id": 2, "session_date": "2026-01-02"},
                {"session_id": 3, "session_date": "2026-01-03"},
            ],
            [{"student_id": 1, "full_name": "A", "username": "a"}],
            [{"session_id": 1, "student_id": 1, "status": "PRESENT"}],
        )
    )
    result = asyncio.run(
        GradebookRepository(fractional).get_gradebook(7, _user("teacher"))
    )
    assert result["students"][0]["attendance_percent"] == 33.3


def test_at13_average_attendance_and_75_percent_boundary_are_correct():
    import asyncio

    session = _GradebookReadSession(
        _bundle(
            [{"session_id": sid, "session_date": f"2026-01-0{sid}"} for sid in range(1, 5)],
            [
                {"student_id": 1, "full_name": "At threshold", "username": "a"},
                {"student_id": 2, "full_name": "Below threshold", "username": "b"},
            ],
            [
                {"session_id": sid, "student_id": 1, "status": "PRESENT"}
                for sid in range(1, 4)
            ]
            + [
                {"session_id": sid, "student_id": 2, "status": "PRESENT"}
                for sid in range(1, 3)
            ],
        )
    )

    result = asyncio.run(
        GradebookRepository(session).get_gradebook(7, _user("teacher"))
    )

    assert result["average_attendance"] == 62.5
    assert [item["attendance_percent"] for item in result["students"]] == [75.0, 50.0]
    assert result["below_minimum"] == [
        {
            "student_id": 2,
            "full_name": "Below threshold",
            "attendance_percent": 50.0,
        }
    ]

    no_sessions = _GradebookReadSession(
        _bundle([], [{"student_id": 1, "full_name": "A", "username": "a"}], [])
    )
    assert asyncio.run(
        GradebookRepository(no_sessions).get_gradebook(7, _user("teacher"))
    )["average_attendance"] is None


def test_at14_student_query_is_scoped_and_other_roles_are_denied(monkeypatch):
    import asyncio

    sessions = [{"session_id": 1, "session_date": "2026-01-01"}]
    student_rows = [{"student_id": 10, "full_name": "Learner", "username": "learner"}]
    records = [{"session_id": 1, "student_id": 10, "status": "PRESENT"}]
    marks = [
        {
            "mark_id": 3,
            "student_id": 10,
            "assessment_name": "Quiz",
            "marks_obtained": 8,
            "total_marks": 10,
            "recorded_at": None,
        }
    ]
    learner_session = _GradebookReadSession(
        _bundle(sessions, student_rows, records)
    )
    learner_session.bundle["marks"] = marks
    learner_result = asyncio.run(
        GradebookRepository(learner_session).get_gradebook(7, _user("student", 10))
    )

    assert learner_result["students"][0]["student_id"] == 10
    assert learner_result["sessions"][0]["records"] == [
        {"student_id": 10, "status": "PRESENT"}
    ]
    assert learner_result["students"][0]["marks"] == marks
    assert learner_session.params["student_id"] == 10
    assert "e.student_id = :student_id" in learner_session.statement
    assert "m.student_id = :student_id" in learner_session.statement
    assert "ar.student_id = :student_id" in learner_session.statement

    teacher_rows = [
        *student_rows,
        {"student_id": 11, "full_name": "Second learner", "username": "second"},
    ]
    teacher_records = [
        *records,
        {"session_id": 1, "student_id": 11, "status": "ABSENT"},
    ]
    teacher_session = _GradebookReadSession(
        _bundle(sessions, teacher_rows, teacher_records)
    )
    teacher_result = asyncio.run(
        GradebookRepository(teacher_session).get_gradebook(7, _user("teacher"))
    )
    assert [student["student_id"] for student in teacher_result["students"]] == [10, 11]
    assert len(teacher_result["sessions"][0]["records"]) == 2
    assert "student_id = :student_id" not in teacher_session.statement
    assert "student_id" not in teacher_session.params

    async def allow_access(*args):
        return None

    monkeypatch.setattr(CourseService, "require_course_access", allow_access)
    monkeypatch.setattr(
        "app.services.gradebook_service.GradebookRepository",
        lambda session: AsyncMock(get_gradebook=AsyncMock(return_value={})),
    )
    for role in ("outsider", "admin"):
        with pytest.raises(HTTPException) as error:
            asyncio.run(GradebookService.get(7, _user(role), AsyncMock()))
        assert error.value.status_code == 403
