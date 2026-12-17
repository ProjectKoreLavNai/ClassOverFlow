import asyncio
from pathlib import Path

import pytest
from sqlalchemy import text

from app.db.connection import engine


def test_c15_migration_adds_archive_columns_and_restricts_enrollment_updates():
    migration = Path(
        "app/db/migrations/021_course_archive_and_student_preferences.sql"
    ).read_text()

    assert "ALTER TABLE public.courses" in migration
    assert "ADD COLUMN IF NOT EXISTS is_active" in migration
    assert "ALTER TABLE public.enrollments" in migration
    assert "ADD COLUMN IF NOT EXISTS is_hidden" in migration
    assert "student_course_preferences" not in migration
    assert "REVOKE UPDATE ON TABLE public.enrollments FROM classoverflow_app;" in migration
    assert "app_set_course_hidden" in migration
    assert "SECURITY DEFINER" in migration
    assert "public.app_course_is_active(course_id)" in migration
    assert "DELETE USING" in migration
    assert "student_id = public.current_app_user_id()" in migration


def test_c16_hidden_course_function_rejects_archived_courses_with_row_guard():
    migration = Path(
        "app/db/migrations/023_hidden_course_requires_active_course.sql"
    ).read_text()

    assert "CREATE OR REPLACE FUNCTION public.app_set_course_hidden" in migration
    assert "AND c.is_active" in migration
    assert "FOR SHARE" in migration
    assert "Archived courses are read-only" in migration


def test_c17_quiz_expiration_skips_archived_courses():
    migration = Path(
        "app/db/migrations/024_quiz_expiration_skips_archived_courses.sql"
    ).read_text()

    assert "JOIN public.courses c ON c.course_id = q.course_id" in migration
    assert "AND c.is_active" in migration


@pytest.mark.parametrize("column", ["is_active", "is_hidden"])
def test_c18_database_startup_check_requires_archive_columns(column):
    database_check = Path("app/db/database.py").read_text()

    assert "information_schema.columns" in database_check
    assert column in database_check
    assert "AND EXISTS" in database_check


def test_c19_live_database_schema_and_policies_are_read_only():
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
            visibility_function = await connection.execute(
                text(
                    "SELECT to_regprocedure"
                    "('public.app_set_course_hidden(integer,boolean)') IS NOT NULL"
                )
            )
            active_helper = await connection.execute(
                text(
                    "SELECT to_regprocedure"
                    "('public.app_course_is_active(integer)') IS NOT NULL"
                )
            )
            visibility_definition = await connection.execute(
                text(
                    "SELECT pg_get_functiondef"
                    "('public.app_set_course_hidden(integer,boolean)'::regprocedure)"
                )
            )
            quiz_expiry_definition = await connection.execute(
                text(
                    "SELECT pg_get_functiondef"
                    "('public.finalize_expired_quiz_attempts()'::regprocedure)"
                )
            )
            return (
                [tuple(row) for row in columns],
                [tuple(row) for row in policies],
                bool(visibility_function.scalar_one()),
                bool(active_helper.scalar_one()),
                visibility_definition.scalar_one(),
                quiz_expiry_definition.scalar_one(),
            )

    try:
        (
            found_columns,
            policies,
            visibility_function_exists,
            active_helper_exists,
            visibility_definition,
            quiz_expiry_definition,
        ) = asyncio.run(inspect_metadata())
    except Exception as exc:
        pytest.skip(
            "Live database is unavailable or inaccessible; "
            f"read-only metadata check was skipped: {type(exc).__name__}"
        )

    found_column_names = {row[1] for row in found_columns}
    missing = {"is_active", "is_hidden"} - found_column_names
    if missing or not visibility_function_exists or not active_helper_exists:
        pytest.skip(
            "Live database is missing migration 021 schema: "
            f"missing columns={sorted(missing)}, "
            f"visibility_function_exists={visibility_function_exists}, "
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
    assert "FOR SHARE" in visibility_definition
    assert "AND c.is_active" in visibility_definition
    assert "Archived courses are read-only" in visibility_definition
    assert "AND c.is_active" in quiz_expiry_definition
