-- Course scoped CR appointments. Students keep the STUDENT account role; elevated
-- actions are authorized through an enrolled course-specific assignment.
BEGIN;

CREATE TABLE IF NOT EXISTS public.course_representatives (
    course_id INT PRIMARY KEY REFERENCES public.courses(course_id) ON DELETE CASCADE,
    student_id INT NOT NULL REFERENCES public.students(student_id) ON DELETE CASCADE,
    assigned_by_teacher_id INT NOT NULL REFERENCES public.teachers(teacher_id) ON DELETE RESTRICT,
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_course_representatives_student
    ON public.course_representatives(student_id);
ALTER TABLE public.course_representatives ENABLE ROW LEVEL SECURITY;

CREATE OR REPLACE FUNCTION public.app_current_user_is_course_cr(p_course_id INT)
RETURNS BOOLEAN
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT public.current_app_user_role() = 'STUDENT' AND EXISTS (
        SELECT 1 FROM public.course_representatives cr
        WHERE cr.course_id = p_course_id
          AND cr.student_id = public.current_app_user_id()
          AND EXISTS (
              SELECT 1 FROM public.enrollments e
              WHERE e.course_id = cr.course_id AND e.student_id = cr.student_id
          )
    );
$$;
REVOKE ALL ON FUNCTION public.app_current_user_is_course_cr(INT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_current_user_is_course_cr(INT) TO classoverflow_app;

-- Keep assignment tied to a current course enrollment, including direct SQL writes.
CREATE OR REPLACE FUNCTION public.guard_course_representative_enrollment()
RETURNS TRIGGER LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM public.enrollments e
        WHERE e.course_id = NEW.course_id AND e.student_id = NEW.student_id
    ) THEN
        RAISE EXCEPTION 'Course representative must be enrolled in the course'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.guard_course_representative_enrollment() FROM PUBLIC;
DROP TRIGGER IF EXISTS course_representative_enrollment_guard ON public.course_representatives;
CREATE TRIGGER course_representative_enrollment_guard
    BEFORE INSERT OR UPDATE ON public.course_representatives
    FOR EACH ROW EXECUTE FUNCTION public.guard_course_representative_enrollment();

CREATE OR REPLACE FUNCTION public.clear_course_representative_on_unenroll()
RETURNS TRIGGER LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public AS $$
BEGIN
    DELETE FROM public.course_representatives
    WHERE course_id = OLD.course_id AND student_id = OLD.student_id;
    RETURN OLD;
END;
$$;
REVOKE ALL ON FUNCTION public.clear_course_representative_on_unenroll() FROM PUBLIC;
DROP TRIGGER IF EXISTS clear_course_representative_after_unenroll ON public.enrollments;
CREATE TRIGGER clear_course_representative_after_unenroll
    AFTER DELETE ON public.enrollments
    FOR EACH ROW EXECUTE FUNCTION public.clear_course_representative_on_unenroll();

DROP POLICY IF EXISTS course_representatives_select_policy ON public.course_representatives;
CREATE POLICY course_representatives_select_policy ON public.course_representatives FOR SELECT
    USING (
        public.current_app_user_role() = 'ADMIN'
        OR public.app_current_user_teaches_course(course_id)
        OR public.app_current_user_enrolled_in_course(course_id)
    );
DROP POLICY IF EXISTS course_representatives_teacher_write_policy ON public.course_representatives;
CREATE POLICY course_representatives_teacher_write_policy ON public.course_representatives FOR ALL
    USING (
        public.current_app_user_role() = 'TEACHER'
        AND public.app_current_user_teaches_course(course_id)
    )
    WITH CHECK (
        public.current_app_user_role() = 'TEACHER'
        AND public.app_current_user_teaches_course(course_id)
        AND assigned_by_teacher_id = public.current_app_user_id()
    );
GRANT SELECT, INSERT, UPDATE, DELETE ON public.course_representatives TO classoverflow_app;

-- Old account wide CR flags no longer grant privileges.
CREATE OR REPLACE FUNCTION public.app_authenticate_user(p_email text)
RETURNS TABLE (
    user_id integer, role varchar, full_name varchar, username varchar,
    email varchar, password_hash varchar
)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    SELECT u.user_id, u.role, s.full_name, s.username, s.email, s.password_hash
    FROM public.users u JOIN public.students s ON s.student_id = u.user_id
    WHERE u.role = 'STUDENT' AND lower(s.email) = lower(p_email)
    UNION ALL
    SELECT u.user_id, u.role, t.full_name, t.username, t.email, t.password_hash
    FROM public.users u JOIN public.teachers t ON t.teacher_id = u.user_id
    WHERE u.role = 'TEACHER' AND lower(t.email) = lower(p_email)
    UNION ALL
    SELECT u.user_id, u.role, a.full_name, a.username, a.email, a.password_hash
    FROM public.users u JOIN public.admins a ON a.admin_id = u.user_id
    WHERE u.role = 'ADMIN' AND lower(a.email) = lower(p_email);
$$;

-- Poll creation/closing is granted only to the appointment holder in that course.
DROP POLICY IF EXISTS cr_polls_cr_insert_policy ON public.cr_polls;
CREATE POLICY cr_polls_cr_insert_policy ON public.cr_polls FOR INSERT
    WITH CHECK (
        public.current_app_user_role() = 'STUDENT'
        AND created_by = public.current_app_user_id()
        AND status = 'OPEN'
        AND public.app_current_user_enrolled_in_course(course_id)
        AND public.app_current_user_is_course_cr(course_id)
    );
DROP POLICY IF EXISTS cr_polls_cr_update_policy ON public.cr_polls;
CREATE POLICY cr_polls_cr_update_policy ON public.cr_polls FOR UPDATE
    USING (
        public.current_app_user_role() = 'STUDENT'
        AND created_by = public.current_app_user_id()
        AND public.app_current_user_enrolled_in_course(course_id)
        AND public.app_current_user_is_course_cr(course_id)
    )
    WITH CHECK (
        public.current_app_user_role() = 'STUDENT'
        AND created_by = public.current_app_user_id()
        AND status IN ('OPEN', 'CLOSED')
    );

-- CR notices and poll events may be queued only for a course where the sender is appointed.
DROP POLICY IF EXISTS notification_queue_rls_policy ON public.notification_queue;
CREATE POLICY notification_queue_rls_policy ON public.notification_queue FOR ALL
    USING (
        public.current_app_user_role() = 'ADMIN'
        OR public.app_current_user_teaches_course(course_id)
        OR (
            current_app_user_role() = 'STUDENT'
            AND triggered_by_user = public.current_app_user_id()
            AND public.app_current_user_is_course_cr(course_id)
        )
    )
    WITH CHECK (
        public.current_app_user_role() = 'ADMIN'
        OR public.app_current_user_teaches_course(course_id)
        OR (
            current_app_user_role() = 'STUDENT'
            AND triggered_by_user = public.current_app_user_id()
            AND event_type IN ('ANNOUNCEMENT', 'SCHEDULE_UPDATE', 'DEADLINE_ALERT', 'POLL_CREATED')
            AND public.app_current_user_is_course_cr(course_id)
        )
    );

-- Resolve external destinations only for an appointed CR in the requested course.
CREATE OR REPLACE FUNCTION public.app_list_course_streaming_targets(p_course_id INT)
RETURNS TABLE (student_id INT, platform_name VARCHAR, destination_id TEXT)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    SELECT up.student_id, up.platform_name, up.destination_id
    FROM public.enrollments e
    JOIN public.user_platforms up ON up.student_id = e.student_id
    JOIN public.course_streaming_preferences csp
      ON csp.course_id = e.course_id AND csp.student_id = e.student_id
     AND csp.platform_name = up.platform_name
    WHERE e.course_id = p_course_id
      AND up.is_enabled = TRUE AND csp.is_enabled = TRUE
      AND (
          public.current_app_user_role() = 'ADMIN'
          OR public.app_current_user_teaches_course(p_course_id)
          OR public.app_current_user_is_course_cr(p_course_id)
      );
$$;
REVOKE ALL ON FUNCTION public.app_list_course_streaming_targets(INT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_list_course_streaming_targets(INT) TO classoverflow_app;

-- Announcements historically referenced teachers only. Permit student authors for
-- appointed CR notices while keeping all edits constrained to the same course.
ALTER TABLE public.announcements DROP CONSTRAINT IF EXISTS announcements_posted_by_fkey;
ALTER TABLE public.announcements ADD CONSTRAINT announcements_posted_by_fkey
    FOREIGN KEY (posted_by) REFERENCES public.users(user_id) ON DELETE CASCADE;
DROP POLICY IF EXISTS announcements_teacher_write_policy ON public.announcements;
CREATE POLICY announcements_teacher_write_policy ON public.announcements FOR ALL
    USING (
        posted_by = public.current_app_user_id()
        AND (
            public.app_current_user_teaches_course(course_id)
            OR public.app_current_user_is_course_cr(course_id)
        )
    )
    WITH CHECK (
        posted_by = public.current_app_user_id()
        AND (
            public.app_current_user_teaches_course(course_id)
            OR public.app_current_user_is_course_cr(course_id)
        )
    );

COMMIT;
