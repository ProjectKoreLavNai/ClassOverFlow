-- 016_cr_notice_streaming.sql
-- Allows verified, enrolled Class Representatives (CRs) to resolve course streaming
-- targets safely without granting direct SELECT access to classmates' user_platforms rows.

BEGIN;

CREATE OR REPLACE FUNCTION public.app_list_course_streaming_targets(p_course_id INT)
RETURNS TABLE (
    student_id INT,
    platform_name VARCHAR,
    destination_id TEXT
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_role TEXT := public.current_app_user_role();
    v_uid  INT  := public.current_app_user_id();
    v_allowed BOOLEAN := FALSE;
BEGIN
    IF v_role = 'ADMIN' THEN
        v_allowed := TRUE;
    ELSIF v_role = 'TEACHER' THEN
        v_allowed := public.app_current_user_teaches_course(p_course_id);
    ELSIF v_role IN ('STUDENT', 'CR') AND v_uid IS NOT NULL THEN
        SELECT EXISTS (
            SELECT 1
            FROM public.enrollments e
            JOIN public.students s ON s.student_id = e.student_id
            WHERE e.course_id = p_course_id
              AND e.student_id = v_uid
              AND s.cr_status = TRUE
        ) INTO v_allowed;
    END IF;

    IF NOT v_allowed THEN
        RETURN;
    END IF;

    RETURN QUERY
    SELECT up.student_id, up.platform_name, up.destination_id
    FROM public.enrollments e
    JOIN public.user_platforms up
      ON up.student_id = e.student_id
    JOIN public.course_streaming_preferences csp
      ON csp.course_id = e.course_id
     AND csp.student_id = e.student_id
     AND csp.platform_name = up.platform_name
    WHERE e.course_id = p_course_id
      AND up.is_enabled = TRUE
      AND csp.is_enabled = TRUE;
END;
$$;

REVOKE ALL ON FUNCTION public.app_list_course_streaming_targets(INT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_list_course_streaming_targets(INT) TO classoverflow_app;

COMMIT;
