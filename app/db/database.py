from collections.abc import AsyncIterator

from fastapi import Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.config import settings
from app.db.connection import engine, get_db

async def get_db_with_user_context(
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db),
) -> AsyncIterator[AsyncSession | None]:
    if session is not None:
        user_id = user.get("user_id")
        role = user.get("role")
        if not isinstance(user_id, int) or not role:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Database access requires a valid user identity",
            )
        target_ctx = (user_id, role.upper())
        if getattr(session, "info", {}).get("rls_context_set") != target_ctx:
            await session.execute(
                text(
                    "SELECT set_config('app.current_user_id', :uid, true), "
                    "set_config('app.current_user_role', :role, true)"
                ),
                {"uid": str(user_id), "role": role.upper()},
            )
            if hasattr(session, "info"):
                session.info["rls_context_set"] = target_ctx
    yield session


async def check_database_connection() -> None:
    async with engine.connect() as connection:
        if not settings.allow_bypassrls_database:
            role_guard = await connection.execute(
                text(
                    "SELECT current_user, "
                    "COALESCE((SELECT rolbypassrls FROM pg_catalog.pg_roles "
                    "WHERE rolname = current_user), TRUE)"
                )
            )
            current_user, bypasses_rls = role_guard.one()
            if current_user != "classoverflow_app" or bypasses_rls:
                raise RuntimeError(
                    "DATABASE_URL must use classoverflow_app with NOBYPASSRLS; "
                    "postgres/BYPASSRLS connections are forbidden"
                )

        history_schema = await connection.execute(
            text(
                "SELECT "
                "to_regprocedure('public.app_record_assignment_submission_history(integer,text)') IS NOT NULL "
                "AND to_regprocedure('public.app_get_assignment_submission_history(integer)') IS NOT NULL "
                "AND to_regprocedure('public.app_get_assignment_submission_history_file(integer,integer,integer)') IS NOT NULL "
                "AND to_regprocedure('public.app_submission_file_is_historical(integer)') IS NOT NULL"
            )
        )
        if not history_schema.scalar_one():
            raise RuntimeError(
                "Submission-history migration 020 is missing; apply "
                "app/db/migrations/020_assignment_submission_history.sql"
            )

        calendar_schema = await connection.execute(
            text("SELECT to_regclass('public.calendar_notes') IS NOT NULL")
        )
        if not calendar_schema.scalar_one():
            raise RuntimeError(
                "Personal calendar-notes migration 028 is missing; apply "
                "app/db/migrations/028_personal_calendar_notes.sql"
            )

        course_representative_schema = await connection.execute(
            text(
                "SELECT to_regclass('public.course_representatives') IS NOT NULL "
                "AND to_regprocedure('public.app_current_user_is_course_cr(integer)') IS NOT NULL"
            )
        )
        if not course_representative_schema.scalar_one():
            raise RuntimeError(
                "Course representative migration 027 is missing; apply "
                "app/db/migrations/027_course_specific_representatives.sql"
            )

        quiz_ct_gradebook_schema = await connection.execute(
            text(
                "SELECT "
                "to_regprocedure('public.sync_quiz_ct_mark_for_student(integer,integer)') IS NOT NULL "
                "AND to_regprocedure('public.sync_quiz_ct_mark_after_attempt()') IS NOT NULL "
                "AND to_regprocedure('public.sync_quiz_ct_marks_after_course_change()') IS NOT NULL "
                "AND EXISTS (SELECT 1 FROM pg_catalog.pg_trigger "
                "WHERE tgrelid = 'public.quiz_attempts'::regclass "
                "AND tgname = 'quiz_attempt_ct_gradebook_sync' AND NOT tgisinternal) "
                "AND EXISTS (SELECT 1 FROM pg_catalog.pg_trigger "
                "WHERE tgrelid = 'public.courses'::regclass "
                "AND tgname = 'course_quiz_ct_gradebook_sync' AND NOT tgisinternal) "
                "AND EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'courses' "
                "AND column_name = 'quiz_ct_policy')"
            )
        )
        if not quiz_ct_gradebook_schema.scalar_one():
            raise RuntimeError(
                "Quiz-to-CT gradebook migration 025 is missing; apply "
                "app/db/migrations/025_quiz_attempt_ct_gradebook_sync.sql"
            )

        quiz_timing_schema = await connection.execute(
            text(
                "SELECT "
                "position('clock_timestamp()' IN "
                "pg_get_functiondef('public.reject_future_mark_recorded_at()'::regprocedure)) > 0 "
                "AND position('OLD.duration_minutes IS DISTINCT FROM NEW.duration_minutes' IN "
                "pg_get_functiondef('public.guard_published_quiz_mutation()'::regprocedure)) = 0 "
                "AND position('OLD.start_time IS DISTINCT FROM NEW.start_time' IN "
                "pg_get_functiondef('public.guard_published_quiz_mutation()'::regprocedure)) = 0 "
                "AND position('OLD.end_time IS DISTINCT FROM NEW.end_time' IN "
                "pg_get_functiondef('public.guard_published_quiz_mutation()'::regprocedure)) = 0"
            )
        )
        if not quiz_timing_schema.scalar_one():
            raise RuntimeError(
                "Quiz timing and mark timestamp migration 029 is missing; apply "
                "app/db/migrations/029_quiz_timing_edits_and_mark_timestamp.sql"
            )

        lecture_summary_schema = await connection.execute(
            text(
                "SELECT to_regclass('public.lecture_notes') IS NOT NULL "
                "AND EXISTS (SELECT 1 FROM pg_catalog.pg_indexes "
                "WHERE schemaname = 'public' "
                "AND tablename = 'lecture_notes' "
                "AND indexname = 'uq_lecture_notes_student_source_file')"
            )
        )
        if not lecture_summary_schema.scalar_one():
            raise RuntimeError(
                "Lecture-summary RLS migration 030 is missing; apply "
                "app/db/migrations/030_lecture_notes_summary_rls.sql"
            )

        lecture_plan_schema = await connection.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'lecture_plans' "
                "AND column_name = 'draft_json') "
                "AND EXISTS (SELECT 1 FROM pg_catalog.pg_indexes "
                "WHERE schemaname = 'public' "
                "AND tablename = 'lecture_plans' "
                "AND indexname = 'idx_lecture_plans_course_owner')"
            )
        )
        if not lecture_plan_schema.scalar_one():
            raise RuntimeError(
                "Lecture-plan draft migration 031 is missing; apply "
                "app/db/migrations/031_lecture_plan_drafts.sql"
            )

        assignment_recipient_schema = await connection.execute(
            text(
                "SELECT to_regclass('public.assignment_recipients') IS NOT NULL "
                "AND to_regprocedure('public.sync_assignment_mark_for_student(integer,integer,integer,boolean)') IS NOT NULL"
            )
        )
        if not assignment_recipient_schema.scalar_one():
            raise RuntimeError(
                "Assignment recipients and weights migration 036 is missing; apply "
                "app/db/migrations/036_assignment_recipients_and_weights.sql"
            )

        result = await connection.execute(
            text(
                "SELECT "
                "to_regprocedure('public.app_authenticate_user(text)') IS NOT NULL "
                "AND to_regprocedure('public.app_register_user(text,text,text,text,text,text)') IS NOT NULL "
                "AND to_regprocedure('public.app_get_user_profile(integer)') IS NOT NULL "
                "AND to_regprocedure('public.app_update_user_profile(integer,text,text,text,text,text)') IS NOT NULL "
                "AND to_regprocedure('public.app_find_course_by_code(text)') IS NOT NULL "
                "AND to_regprocedure('public.app_hash_course_code(text)') IS NOT NULL "
                "AND to_regprocedure('public.app_course_code_exists(text,integer)') IS NOT NULL "
                "AND EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'courses' "
                "AND column_name = 'is_active') "
                "AND EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'enrollments' "
                "AND column_name = 'is_hidden') "
                "AND to_regprocedure('public.app_set_course_hidden(integer,boolean)') IS NOT NULL "
                "AND to_regprocedure('public.app_course_is_active(integer)') IS NOT NULL "
                "AND to_regprocedure('public.app_reset_password(text,text,text)') IS NOT NULL "
                "AND to_regprocedure('public.app_current_user_teaches_course(integer)') IS NOT NULL "
                "AND to_regprocedure('public.app_current_user_enrolled_in_course(integer)') IS NOT NULL "
                "AND to_regprocedure('public.finalize_expired_quiz_attempts()') IS NOT NULL "
                "AND to_regprocedure('public.audit_legacy_assignment_grade(integer,integer,numeric,text)') IS NOT NULL "
                "AND to_regprocedure('public.current_app_user_id()') IS NOT NULL "
                "AND to_regprocedure('public.current_app_user_role()') IS NOT NULL "
                "AND to_regclass('public.token_revocations') IS NOT NULL "
                "AND to_regprocedure('public.app_email_is_verified(text)') IS NOT NULL "
                "AND to_regprocedure('public.app_email_address_is_verified(text)') IS NOT NULL "
                "AND to_regprocedure('public.app_email_verification_for_user(integer)') IS NOT NULL "
                "AND to_regprocedure('public.app_issue_email_challenge(text,text,text)') IS NOT NULL "
                "AND to_regprocedure('public.app_consume_email_challenge(text,text,text)') IS NOT NULL "
                "AND to_regprocedure('public.app_verify_email_otp(text,text)') IS NOT NULL "
                "AND to_regclass('public.email_otp_challenges') IS NOT NULL "
                "AND EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'courses' "
                "AND column_name = 'marks_distribution') "
                "AND (SELECT COUNT(*) = 2 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'courses' "
                "AND column_name IN ('email_domain_restriction_enabled', 'allowed_email_domains')) "
                "AND EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'assignments' "
                "AND column_name = 'status') "
                "AND EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'submissions' "
                "AND column_name = 'wax_seal_token') "
                "AND EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'files' "
                "AND column_name = 'sha256_hash') "
                "AND (SELECT COUNT(*) = 6 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'class_materials' "
                "AND column_name IN ('status', 'material_type', 'external_url', "
                "'published_at', 'edited_at', 'topic_id')) "
                "AND EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'announcements' "
                "AND column_name = 'material_id') "
                "AND EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'quizzes' "
                "AND column_name = 'question_count') "
                "AND EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'quiz_attempts' "
                "AND column_name = 'expires_at') "
                "AND EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'quiz_attempts' "
                "AND column_name = 'attempt_status') "
                "AND EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'questions' "
                "AND column_name = 'explanation') "
                "AND (SELECT COUNT(*) = 5 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'questions' "
                "AND column_name IN ('question_kind', 'generation_id', 'generation_data', "
                "'is_selected', 'question_fingerprint')) "
            )
        )
        if not result.scalar_one():
            raise RuntimeError(
                "Required database functions, tables, or columns are missing; apply the supplied "
                "security SQL and all application database migrations"
            )
