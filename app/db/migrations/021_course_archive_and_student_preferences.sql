BEGIN;

ALTER TABLE public.courses
    ADD COLUMN IF NOT EXISTS is_active boolean NOT NULL DEFAULT true;

ALTER TABLE public.enrollments
    ADD COLUMN IF NOT EXISTS is_hidden boolean NOT NULL DEFAULT false;

CREATE OR REPLACE FUNCTION public.app_course_is_active(p_course_id integer)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.courses c
        WHERE c.course_id = p_course_id
          AND c.is_active
    );
$$;

REVOKE ALL ON FUNCTION public.app_course_is_active(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_course_is_active(integer) TO classoverflow_app;

DROP POLICY IF EXISTS enrollments_delete_policy ON public.enrollments;
CREATE POLICY enrollments_delete_policy ON public.enrollments
    FOR DELETE USING (
        public.app_course_is_active(course_id)
        AND (
            public.current_app_user_role() IN ('STUDENT', 'CR')
            AND student_id = public.current_app_user_id()
        )
    );

REVOKE UPDATE ON TABLE public.enrollments FROM classoverflow_app;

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

    UPDATE public.enrollments
    SET is_hidden = p_is_hidden
    WHERE course_id = p_course_id
      AND student_id = v_student_id;
END;
$$;

REVOKE ALL ON FUNCTION public.app_set_course_hidden(integer, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_set_course_hidden(integer, boolean) TO classoverflow_app;

COMMIT;
