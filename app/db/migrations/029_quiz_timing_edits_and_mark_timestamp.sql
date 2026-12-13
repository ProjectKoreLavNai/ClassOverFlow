BEGIN;

CREATE OR REPLACE FUNCTION public.reject_future_mark_recorded_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.recorded_at > clock_timestamp() THEN
        RAISE EXCEPTION 'Mark date cannot be in the future'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION public.guard_published_quiz_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'DRAFT' THEN
            RAISE EXCEPTION 'Published quizzes cannot be deleted'
                USING ERRCODE = '42501';
        END IF;
        RETURN OLD;
    END IF;

    IF OLD.status = 'DRAFT' THEN
        IF NEW.status NOT IN ('DRAFT', 'PUBLISHED') THEN
            RAISE EXCEPTION 'A draft quiz can only be published'
                USING ERRCODE = '42501';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.quiz_id IS DISTINCT FROM NEW.quiz_id
       OR OLD.course_id IS DISTINCT FROM NEW.course_id
       OR OLD.created_by IS DISTINCT FROM NEW.created_by
       OR OLD.title IS DISTINCT FROM NEW.title
       OR OLD.topic_id IS DISTINCT FROM NEW.topic_id
       OR OLD.question_count IS DISTINCT FROM NEW.question_count
       OR OLD.total_marks IS DISTINCT FROM NEW.total_marks
       OR OLD.created_at IS DISTINCT FROM NEW.created_at
    THEN
        RAISE EXCEPTION 'Published quiz content is immutable'
            USING ERRCODE = '42501';
    END IF;

    IF OLD.status = 'PUBLISHED' AND NEW.status = 'CLOSED' AND EXISTS (
        SELECT 1
        FROM public.quiz_attempts attempt
        WHERE attempt.quiz_id = OLD.quiz_id
          AND attempt.submitted_at IS NULL
          AND (attempt.expires_at IS NULL OR attempt.expires_at > clock_timestamp())
    ) THEN
        RAISE EXCEPTION 'A quiz cannot close while attempts are active'
            USING ERRCODE = '42501';
    END IF;

    IF OLD.status = 'PUBLISHED' AND NEW.status NOT IN ('PUBLISHED', 'CLOSED') THEN
        RAISE EXCEPTION 'A published quiz cannot be reopened'
            USING ERRCODE = '42501';
    END IF;
    IF OLD.status = 'CLOSED' AND NEW.status <> 'CLOSED' THEN
        RAISE EXCEPTION 'A closed quiz cannot be reopened'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;

DROP POLICY IF EXISTS quizzes_teacher_update_policy ON public.quizzes;
CREATE POLICY quizzes_teacher_update_policy ON public.quizzes FOR UPDATE
    USING (
        current_app_user_role() = 'TEACHER'
        AND created_by = current_app_user_id()
        AND status IN ('DRAFT', 'PUBLISHED', 'CLOSED')
        AND public.app_current_user_teaches_course(course_id)
    )
    WITH CHECK (
        current_app_user_role() = 'TEACHER'
        AND created_by = current_app_user_id()
        AND status IN ('DRAFT', 'PUBLISHED', 'CLOSED')
        AND public.app_current_user_teaches_course(course_id)
    );

COMMIT;
