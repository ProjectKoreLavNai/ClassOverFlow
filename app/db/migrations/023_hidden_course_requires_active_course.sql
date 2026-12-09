BEGIN;

CREATE OR REPLACE FUNCTION public.app_set_course_hidden(
    p_course_id integer,
    p_is_hidden boolean
) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_student_id integer := public.current_app_user_id();
    v_role text := public.current_app_user_role();
BEGIN
    IF p_course_id IS NULL
       OR p_is_hidden IS NULL
       OR v_student_id IS NULL
       OR v_role NOT IN ('STUDENT', 'CR') THEN
        RAISE EXCEPTION 'Student course visibility access is required';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM public.enrollments e
        WHERE e.course_id = p_course_id
          AND e.student_id = v_student_id
    ) THEN
        RAISE EXCEPTION 'Course membership required';
    END IF;

    PERFORM 1
    FROM public.courses c
    WHERE c.course_id = p_course_id
      AND c.is_active
    FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Archived courses are read-only';
    END IF;

    UPDATE public.enrollments
    SET is_hidden = p_is_hidden
    WHERE course_id = p_course_id
      AND student_id = v_student_id;
END;
$$;

REVOKE ALL ON FUNCTION public.app_set_course_hidden(integer, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_set_course_hidden(integer, boolean) TO classoverflow_app;

COMMIT;
