import asyncio
from unittest.mock import AsyncMock
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from app.db.connection import engine
from app.repositories.in_memory_store import InMemoryStore
from app.services.assignment_service import AssignmentService
from app.services.course_service import CourseService
from app.services.quiz_service import QuizService


class FakeResult:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return self

    def one_or_none(self):
        return self.row


@pytest.fixture(autouse=True)
def clear_memory_store():
    InMemoryStore.reset()
    InMemoryStore.courses[1] = {
        "course_id": 1,
        "course_name": "Test Course",
        "course_code": "TEST-101",
        "description": "Test",
        "syllabus": "Test",
        "class_code": "test-101",
        "class_code_hash": "placeholder",
        "teacher_email": "teacher@example.edu",
        "email_domain_restriction_enabled": False,
        "allowed_email_domains": [],
        "is_active": True,
    }
    InMemoryStore.users["student@example.edu"] = {
        "user_id": 10,
        "email": "student@example.edu",
        "full_name": "Test Student",
        "username": "student",
        "role": "student",
        "email_verified": True,
    }
    yield
    InMemoryStore.reset()


def test_teacher_can_archive_and_restore_owned_course():
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    InMemoryStore.memberships.add((1, student["email"]))

    archived = asyncio.run(CourseService.archive_course(1, teacher))
    assert archived["is_active"] is False
    assert (1, student["email"]) in InMemoryStore.memberships
    assert asyncio.run(CourseService.get_course(1, student))["course_id"] == 1
    assert asyncio.run(CourseService.list_courses(student))[0]["is_active"] is False

    with pytest.raises(HTTPException) as error:
        asyncio.run(CourseService.leave_course(1, student))
    assert error.value.status_code == 403
    with pytest.raises(HTTPException) as error:
        asyncio.run(CourseService.join_by_code("test-101", student))
    assert error.value.status_code == 409

    restored = asyncio.run(CourseService.unarchive_course(1, teacher))
    assert restored["is_active"] is True
    asyncio.run(CourseService.leave_course(1, student))
    assert (1, student["email"]) not in InMemoryStore.memberships


@pytest.mark.parametrize("method_name", ["archive_course", "unarchive_course"])
def test_teacher_archive_permissions_reject_student(method_name):
    user = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    with pytest.raises(HTTPException) as error:
        asyncio.run(getattr(CourseService, method_name)(1, user))
    assert error.value.status_code == 403
    assert "Teacher" in error.value.detail


def test_non_owner_cannot_archive_or_restore_course():
    other_teacher = {"user_id": 2, "role": "teacher", "email": "other@example.edu"}

    with pytest.raises(HTTPException) as error:
        asyncio.run(CourseService.archive_course(1, other_teacher))
    assert error.value.status_code == 403
    assert InMemoryStore.courses[1]["is_active"] is True

    with pytest.raises(HTTPException) as error:
        asyncio.run(CourseService.unarchive_course(1, other_teacher))
    assert error.value.status_code == 403
    assert InMemoryStore.courses[1]["is_active"] is True


def test_hide_is_personal_and_keeps_course_active_and_accessible():
    first_student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    second_student = {"user_id": 11, "role": "student", "email": "second@example.edu"}
    InMemoryStore.memberships.update({
        (1, first_student["email"]),
        (1, second_student["email"]),
    })

    hidden = asyncio.run(CourseService.hide_course(1, first_student))

    assert hidden["is_hidden"] is True
    assert InMemoryStore.courses[1]["is_active"] is True
    assert (1, first_student["email"]) in InMemoryStore.memberships
    assert asyncio.run(CourseService.get_course(1, first_student))["course_id"] == 1
    assert asyncio.run(CourseService.list_courses(first_student))[0]["is_hidden"] is True
    assert asyncio.run(CourseService.list_courses(second_student))[0]["is_hidden"] is False


def test_archiving_overrides_hidden_view_then_restore_keeps_personal_preference():
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    first_student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    second_student = {"user_id": 11, "role": "student", "email": "second@example.edu"}
    InMemoryStore.memberships.update({
        (1, first_student["email"]),
        (1, second_student["email"]),
    })
    asyncio.run(CourseService.hide_course(1, first_student))

    asyncio.run(CourseService.archive_course(1, teacher))
    for student in (first_student, second_student):
        state = asyncio.run(CourseService.list_courses(student))[0]
        assert state["is_active"] is False
    assert asyncio.run(CourseService.list_courses(first_student))[0]["is_hidden"] is True
    assert asyncio.run(CourseService.list_courses(second_student))[0]["is_hidden"] is False

    asyncio.run(CourseService.unarchive_course(1, teacher))
    assert asyncio.run(CourseService.list_courses(first_student))[0]["is_active"] is True
    assert asyncio.run(CourseService.list_courses(first_student))[0]["is_hidden"] is True
    assert asyncio.run(CourseService.list_courses(second_student))[0]["is_active"] is True


def test_archived_course_is_readable_but_course_writes_are_rejected():
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    InMemoryStore.memberships.add((1, student["email"]))
    asyncio.run(CourseService.archive_course(1, teacher))

    assert asyncio.run(CourseService.require_course_access(1, student))["is_active"] is False
    assert asyncio.run(CourseService.require_course_access(1, teacher))["is_active"] is False
    for user in (student, teacher):
        with pytest.raises(HTTPException) as error:
            asyncio.run(CourseService.require_course_access(1, user, for_write=True))
        assert error.value.status_code == 409
        assert error.value.detail == "Archived courses are read-only"


def test_archived_course_rejects_assignment_upload_before_mutating():
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(return_value=FakeResult({
        "assignment_id": 20,
        "course_id": 1,
        "deadline": None,
        "status": "PUBLISHED",
        "is_active": False,
        "db_now": None,
    }))

    with pytest.raises(HTTPException) as error:
        asyncio.run(AssignmentService.assert_submission_access(20, student, session))
    assert error.value.status_code == 409
    assert error.value.detail == "Archived courses are read-only"


def test_archived_course_rejects_teacher_assignment_mutations_but_allows_reads():
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(return_value=FakeResult({
        "course_id": 1,
        "teacher_id": 1,
        "is_active": False,
    }))

    with pytest.raises(HTTPException) as error:
        asyncio.run(AssignmentService.require_course_teacher(1, teacher, session))
    assert error.value.status_code == 409
    assert asyncio.run(
        AssignmentService.require_course_teacher(1, teacher, session, require_active=False)
    )["is_active"] is False


def test_archived_course_rejects_teacher_quiz_mutations_but_allows_reads():
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(return_value=FakeResult({
        "course_id": 1,
        "teacher_id": 1,
        "is_active": False,
    }))

    with pytest.raises(HTTPException) as error:
        asyncio.run(QuizService._require_course_teacher(session, 1, teacher))
    assert error.value.status_code == 409
    assert asyncio.run(
        QuizService._require_course_teacher(session, 1, teacher, require_active=False)
    )["is_active"] is False


def test_hidden_preference_cannot_be_changed_while_archived():
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    InMemoryStore.memberships.add((1, student["email"]))
    asyncio.run(CourseService.archive_course(1, teacher))

    for operation in (CourseService.hide_course, CourseService.unhide_course):
        with pytest.raises(HTTPException) as error:
            asyncio.run(operation(1, student))
        assert error.value.status_code == 409
    assert InMemoryStore.courses[1]["is_active"] is False
    assert (1, student["email"]) not in InMemoryStore.hidden_courses


def test_student_hide_leave_and_rejoin_regressions():
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    InMemoryStore.memberships.add((1, "student@example.edu"))

    hidden = asyncio.run(CourseService.hide_course(1, student))
    assert hidden["is_hidden"] is True
    assert (1, "student@example.edu") in InMemoryStore.hidden_courses

    visible = asyncio.run(CourseService.unhide_course(1, student))
    assert visible["is_hidden"] is False
    assert (1, "student@example.edu") not in InMemoryStore.hidden_courses

    hidden = asyncio.run(CourseService.hide_course(1, student))
    assert hidden["is_hidden"] is True
    asyncio.run(CourseService.leave_course(1, student))

    assert (1, "student@example.edu") not in InMemoryStore.memberships
    assert (1, "student@example.edu") not in InMemoryStore.hidden_courses
    assert 1 in InMemoryStore.courses

    asyncio.run(CourseService.join_by_code("test-101", student))
    assert (1, "student@example.edu") in InMemoryStore.memberships
    assert (1, "student@example.edu") not in InMemoryStore.hidden_courses


@pytest.mark.parametrize(
    ("method_name", "expected_detail"),
    [
        ("hide_course", "Student"),
        ("unhide_course", "Student"),
        ("leave_course", "Student"),
    ],
)
def test_student_visibility_permissions_reject_teacher(method_name, expected_detail):
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    with pytest.raises(HTTPException) as error:
        asyncio.run(getattr(CourseService, method_name)(1, teacher))
    assert error.value.status_code == 403
    assert expected_detail in error.value.detail


def test_leave_requires_existing_membership():
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    with pytest.raises(HTTPException) as error:
        asyncio.run(CourseService.leave_course(1, student))
    assert error.value.status_code == 404


def test_migration_uses_existing_tables_and_restricts_enrollment_privileges():
    migration = Path("app/db/migrations/021_course_archive_and_student_preferences.sql").read_text()

    assert "ALTER TABLE public.courses" in migration
    assert "ADD COLUMN IF NOT EXISTS is_active" in migration
    assert "ALTER TABLE public.enrollments" in migration
    assert "ADD COLUMN IF NOT EXISTS is_hidden" in migration
    assert "student_course_preferences" not in migration
    assert "REVOKE UPDATE ON TABLE public.enrollments FROM classoverflow_app;" in migration
    assert "app_set_course_hidden" in migration
    assert "SECURITY DEFINER" in migration
    assert "public.app_current_user_teaches_course" not in migration[migration.index("DROP POLICY IF EXISTS enrollments_delete_policy"):
                                                         ]
    assert "public.app_course_is_active(course_id)" in migration
    assert "DELETE USING" in migration
    assert "student_id = public.current_app_user_id()" in migration


def test_archived_course_cannot_be_hidden_through_visibility_function():
    migration = Path("app/db/migrations/023_hidden_course_requires_active_course.sql").read_text()

    assert "CREATE OR REPLACE FUNCTION public.app_set_course_hidden" in migration
    assert "AND c.is_active" in migration
    assert "FOR SHARE" in migration
    assert "Archived courses are read-only" in migration


def test_quiz_expiration_does_not_mutate_archived_courses():
    migration = Path("app/db/migrations/024_quiz_expiration_skips_archived_courses.sql").read_text()

    assert "JOIN public.courses c ON c.course_id = q.course_id" in migration
    assert "AND c.is_active" in migration


@pytest.mark.parametrize("column", ["is_active", "is_hidden"])
def test_database_check_requires_new_existing_table_columns(column):
    database_check = Path("app/db/database.py").read_text()
    assert "information_schema.columns" in database_check
    assert column in database_check


def test_live_database_schema_and_policies_are_read_only():
    # This intentionally verifies only schema/policy metadata; it performs no writes.
    async def inspect_metadata():
        async with engine.connect() as connection:
            columns = await connection.execute(
                text(
                    "SELECT table_name, column_name "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public' "
                    "AND ((table_name = 'courses' AND column_name = 'is_active') "
                    "OR (table_name = 'enrollments' AND column_name = 'is_hidden'))"
                )
            )
            policies = await connection.execute(
                text(
                    "SELECT policyname, cmd, qual, with_check "
                    "FROM pg_policies "
                    "WHERE schemaname = 'public' "
                    "AND tablename = 'enrollments'"
                )
            )
            function = await connection.execute(
                text(
                    "SELECT to_regprocedure"
                    "('public.app_set_course_hidden(integer,boolean)') IS NOT NULL"
                )
            )
            active_helper = await connection.execute(
                text("SELECT to_regprocedure('public.app_course_is_active(integer)') IS NOT NULL")
            )
            visibility_guard = await connection.execute(
                text("SELECT pg_get_functiondef('public.app_set_course_hidden(integer,boolean)'::regprocedure)")
            )
            quiz_expiry_guard = await connection.execute(
                text("SELECT pg_get_functiondef('public.finalize_expired_quiz_attempts()'::regprocedure)")
            )
            return (
                [tuple(row) for row in columns],
                [tuple(row) for row in policies],
                bool(function.scalar_one()),
                bool(active_helper.scalar_one()),
                visibility_guard.scalar_one(),
                quiz_expiry_guard.scalar_one(),
            )

    async def inspect_and_release():
        try:
            return await inspect_metadata()
        finally:
            # Pooled connections belong to this event loop; later tests use a new one.
            await engine.dispose()

    try:
        (
            found_columns,
            policies,
            function_exists,
            active_helper_exists,
            visibility_definition,
            quiz_expiry_definition,
        ) = asyncio.run(inspect_and_release())
    except OSError as exc:
        pytest.skip(f"Live database is unreachable: {type(exc).__name__}")
    found_column_names = {row[1] for row in found_columns}
    missing = {"is_active", "is_hidden"} - found_column_names
    if missing or not function_exists or not active_helper_exists:
        pytest.skip(
            "Live database is missing migration 021 schema: "
            f"missing columns={sorted(missing)}, visibility_function_exists={function_exists}, "
            f"active_course_function_exists={active_helper_exists}. "
            "Apply app/db/migrations/021_course_archive_and_student_preferences.sql."
        )
    policy_names = {row[0] for row in policies}
    if "enrollments_delete_policy" not in policy_names:
        pytest.skip(
            "Live database is missing migration 021 RLS policy "
            "'enrollments_delete_policy'; apply migration 021."
        )
    delete_policy = next(row for row in policies if row[0] == "enrollments_delete_policy")
    assert "app_course_is_active" in (delete_policy[2] or "")
    if "FOR SHARE" not in visibility_definition or "AND c.is_active" not in quiz_expiry_definition:
        pytest.skip(
            "Live database is missing migrations 023/024 archived-course guards; "
            "apply app/db/migrations/023_hidden_course_requires_active_course.sql and "
            "app/db/migrations/024_quiz_expiration_skips_archived_courses.sql."
        )
    assert "Archived courses are read-only" in visibility_definition
    assert "AND c.is_active" in quiz_expiry_definition
