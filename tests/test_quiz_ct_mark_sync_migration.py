from pathlib import Path


def test_quiz_completion_migration_syncs_ct_marks_for_submissions_and_timeouts():
    migration_path = (
        Path(__file__).parents[1]
        / "app"
        / "db"
        / "migrations"
        / "025_quiz_attempt_ct_gradebook_sync.sql"
    )
    migration = migration_path.read_text(encoding="utf-8")

    assert "SECURITY DEFINER" in migration
    assert "avg(attempt.score / NULLIF(quiz.total_marks, 0)) * ct_total" in migration
    assert "ct_policy = 'LATEST'" in migration
    assert "ct_policy = 'SUM_CAPPED'" in migration
    assert "attempt.attempt_status IN ('SUBMITTED', 'TIMED_OUT')" in migration
    assert "AFTER UPDATE OF submitted_at, score, attempt_status" in migration
    assert "AFTER UPDATE OF quiz_ct_policy, marks_distribution" in migration
    assert "sync_quiz_ct_mark_for_student" in migration


def test_database_schema_check_requires_quiz_ct_sync_migration():
    database_source = (
        Path(__file__).parents[1] / "app" / "db" / "database.py"
    ).read_text(encoding="utf-8")

    assert "public.sync_quiz_ct_mark_for_student(integer,integer)" in database_source
    assert "quiz_attempt_ct_gradebook_sync" in database_source
    assert "course_quiz_ct_gradebook_sync" in database_source
    assert "quiz_ct_policy" in database_source


def test_quiz_timing_migration_fixes_timestamp_guard_and_allows_timing_edits():
    migration_path = (
        Path(__file__).parents[1]
        / "app"
        / "db"
        / "migrations"
        / "029_quiz_timing_edits_and_mark_timestamp.sql"
    )
    migration = migration_path.read_text(encoding="utf-8")

    assert "NEW.recorded_at > clock_timestamp()" in migration
    assert "OLD.duration_minutes IS DISTINCT FROM NEW.duration_minutes" not in migration
    assert "OLD.start_time IS DISTINCT FROM NEW.start_time" not in migration
    assert "OLD.end_time IS DISTINCT FROM NEW.end_time" not in migration
    assert "status IN ('DRAFT', 'PUBLISHED', 'CLOSED')" in migration


def test_database_schema_check_requires_quiz_timing_migration():
    database_source = (
        Path(__file__).parents[1] / "app" / "db" / "database.py"
    ).read_text(encoding="utf-8")

    assert "Quiz timing and mark timestamp migration 029 is missing" in database_source
    assert "reject_future_mark_recorded_at()" in database_source
    assert "guard_published_quiz_mutation()" in database_source
