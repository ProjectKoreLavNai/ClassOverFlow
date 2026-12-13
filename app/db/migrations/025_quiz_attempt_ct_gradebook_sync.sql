BEGIN;

ALTER TABLE public.courses
    ADD COLUMN IF NOT EXISTS quiz_ct_policy VARCHAR(20) NOT NULL DEFAULT 'AVERAGE'
        CHECK (quiz_ct_policy IN ('AVERAGE', 'LATEST', 'SUM_CAPPED'));

CREATE OR REPLACE FUNCTION public.sync_quiz_ct_mark_for_student(
    p_course_id INTEGER,
    p_student_id INTEGER
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    ct_policy TEXT;
    ct_total NUMERIC;
    ct_score NUMERIC;
    existing_mark_id INTEGER;
BEGIN
    PERFORM pg_advisory_xact_lock(
        hashtext(format('mark:%s:%s:ct', p_course_id, p_student_id))
    );

    SELECT course.quiz_ct_policy,
           (item.value->>'total_marks')::NUMERIC
    INTO ct_policy, ct_total
    FROM public.courses course
    CROSS JOIN LATERAL jsonb_array_elements(course.marks_distribution)
        WITH ORDINALITY AS item(value, ordinal)
    WHERE course.course_id = p_course_id
      AND lower(btrim(item.value->>'name')) = 'ct'
    ORDER BY item.ordinal
    LIMIT 1;

    IF ct_total IS NULL OR ct_total <= 0 THEN
        RETURN;
    END IF;

    IF ct_policy = 'LATEST' THEN
        SELECT round(
            (attempt.score / NULLIF(quiz.total_marks, 0)) * ct_total,
            2
        )
        INTO ct_score
        FROM public.quiz_attempts attempt
        JOIN public.quizzes quiz ON quiz.quiz_id = attempt.quiz_id
        WHERE quiz.course_id = p_course_id
          AND attempt.student_id = p_student_id
          AND attempt.submitted_at IS NOT NULL
          AND attempt.score IS NOT NULL
          AND attempt.attempt_status IN ('SUBMITTED', 'TIMED_OUT')
        ORDER BY attempt.submitted_at DESC, attempt.attempt_id DESC
        LIMIT 1;
    ELSIF ct_policy = 'SUM_CAPPED' THEN
        SELECT least(coalesce(sum(attempt.score), 0), ct_total)
        INTO ct_score
        FROM public.quiz_attempts attempt
        JOIN public.quizzes quiz ON quiz.quiz_id = attempt.quiz_id
        WHERE quiz.course_id = p_course_id
          AND attempt.student_id = p_student_id
          AND attempt.submitted_at IS NOT NULL
          AND attempt.score IS NOT NULL
          AND attempt.attempt_status IN ('SUBMITTED', 'TIMED_OUT');
    ELSE
        SELECT round(
            avg(attempt.score / NULLIF(quiz.total_marks, 0)) * ct_total,
            2
        )
        INTO ct_score
        FROM public.quiz_attempts attempt
        JOIN public.quizzes quiz ON quiz.quiz_id = attempt.quiz_id
        WHERE quiz.course_id = p_course_id
          AND attempt.student_id = p_student_id
          AND attempt.submitted_at IS NOT NULL
          AND attempt.score IS NOT NULL
          AND attempt.attempt_status IN ('SUBMITTED', 'TIMED_OUT');
    END IF;

    IF ct_score IS NULL THEN
        RETURN;
    END IF;

    SELECT mark_id
    INTO existing_mark_id
    FROM public.marks
    WHERE course_id = p_course_id
      AND student_id = p_student_id
      AND lower(btrim(assessment_name)) = 'ct'
    ORDER BY mark_id
    LIMIT 1
    FOR UPDATE;

    IF existing_mark_id IS NULL THEN
        INSERT INTO public.marks (
            course_id,
            student_id,
            assessment_name,
            marks_obtained,
            total_marks
        )
        VALUES (
            p_course_id,
            p_student_id,
            'CT',
            ct_score,
            ct_total
        );
    ELSE
        UPDATE public.marks
        SET assessment_name = 'CT',
            marks_obtained = ct_score,
            total_marks = ct_total,
        recorded_at = CURRENT_TIMESTAMP
        WHERE mark_id = existing_mark_id;
    END IF;
END;
$$;

REVOKE ALL ON FUNCTION public.sync_quiz_ct_mark_for_student(INTEGER, INTEGER) FROM PUBLIC;

CREATE OR REPLACE FUNCTION public.sync_quiz_ct_mark_after_attempt()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    attempt_course_id INTEGER;
BEGIN
    IF OLD.submitted_at IS NULL AND NEW.submitted_at IS NOT NULL THEN
        SELECT course_id
        INTO attempt_course_id
        FROM public.quizzes
        WHERE quiz_id = NEW.quiz_id;

        IF attempt_course_id IS NOT NULL THEN
            PERFORM public.sync_quiz_ct_mark_for_student(
                attempt_course_id,
                NEW.student_id
            );
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.sync_quiz_ct_mark_after_attempt() FROM PUBLIC;

CREATE OR REPLACE FUNCTION public.sync_quiz_ct_marks_after_course_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    attempt_student RECORD;
BEGIN
    IF OLD.quiz_ct_policy IS DISTINCT FROM NEW.quiz_ct_policy
       OR OLD.marks_distribution IS DISTINCT FROM NEW.marks_distribution
    THEN
        FOR attempt_student IN
            SELECT DISTINCT quiz.course_id, attempt.student_id
            FROM public.quiz_attempts attempt
            JOIN public.quizzes quiz ON quiz.quiz_id = attempt.quiz_id
            WHERE quiz.course_id = NEW.course_id
              AND attempt.submitted_at IS NOT NULL
              AND attempt.score IS NOT NULL
              AND attempt.attempt_status IN ('SUBMITTED', 'TIMED_OUT')
        LOOP
            PERFORM public.sync_quiz_ct_mark_for_student(
                attempt_student.course_id,
                attempt_student.student_id
            );
        END LOOP;
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.sync_quiz_ct_marks_after_course_change() FROM PUBLIC;

DROP TRIGGER IF EXISTS course_quiz_ct_gradebook_sync ON public.courses;
CREATE TRIGGER course_quiz_ct_gradebook_sync
AFTER UPDATE OF quiz_ct_policy, marks_distribution
ON public.courses
FOR EACH ROW
EXECUTE FUNCTION public.sync_quiz_ct_marks_after_course_change();

DROP TRIGGER IF EXISTS quiz_attempt_ct_gradebook_sync ON public.quiz_attempts;
CREATE TRIGGER quiz_attempt_ct_gradebook_sync
AFTER UPDATE OF submitted_at, score, attempt_status
ON public.quiz_attempts
FOR EACH ROW
EXECUTE FUNCTION public.sync_quiz_ct_mark_after_attempt();

DO $$
DECLARE
    attempt_record RECORD;
BEGIN
    FOR attempt_record IN
        SELECT DISTINCT quiz.course_id, attempt.student_id
        FROM public.quiz_attempts attempt
        JOIN public.quizzes quiz ON quiz.quiz_id = attempt.quiz_id
        WHERE attempt.submitted_at IS NOT NULL
          AND attempt.score IS NOT NULL
          AND attempt.attempt_status IN ('SUBMITTED', 'TIMED_OUT')
    LOOP
        PERFORM public.sync_quiz_ct_mark_for_student(
            attempt_record.course_id,
            attempt_record.student_id
        );
    END LOOP;
END;
$$;

COMMIT;
