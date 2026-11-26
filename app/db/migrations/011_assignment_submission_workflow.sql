BEGIN;

ALTER TABLE public.assignments
    ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'PUBLISHED'
        CHECK (status IN ('DRAFT', 'PUBLISHED', 'CLOSED', 'ARCHIVED'));

ALTER TABLE public.submissions
    ADD COLUMN IF NOT EXISTS wax_seal_token VARCHAR(128);

ALTER TABLE public.files
    ADD COLUMN IF NOT EXISTS sha256_hash CHAR(64);

ALTER TABLE public.assignments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.submissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.files ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS assignments_select_policy ON public.assignments;
CREATE POLICY assignments_select_policy ON public.assignments FOR SELECT USING (
    current_app_user_role() = 'ADMIN'
    OR app_current_user_teaches_course(course_id)
    OR (status = 'PUBLISHED' AND app_current_user_enrolled_in_course(course_id))
);

DROP POLICY IF EXISTS assignments_teacher_write_policy ON public.assignments;
CREATE POLICY assignments_teacher_write_policy ON public.assignments FOR ALL
    USING (
        current_app_user_role() = 'TEACHER'
        AND app_current_user_teaches_course(course_id)
    )
    WITH CHECK (
        current_app_user_role() = 'TEACHER'
        AND app_current_user_teaches_course(course_id)
    );

DROP POLICY IF EXISTS submissions_select_policy ON public.submissions;
CREATE POLICY submissions_select_policy ON public.submissions FOR SELECT USING (
    (current_app_user_role() IN ('STUDENT', 'CR')
        AND student_id = current_app_user_id())
    OR (
        current_app_user_role() = 'TEACHER'
        AND EXISTS (
            SELECT 1 FROM public.assignments a
            JOIN public.courses c ON c.course_id = a.course_id
            WHERE a.assignment_id = submissions.assignment_id
              AND c.teacher_id = current_app_user_id()
        )
    )
);

DROP POLICY IF EXISTS submissions_student_insert_policy ON public.submissions;
CREATE POLICY submissions_student_insert_policy ON public.submissions FOR INSERT
    WITH CHECK (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND student_id = current_app_user_id()
        AND status = 'UNSUBMITTED'
        AND wax_seal_token IS NULL
        AND EXISTS (
            SELECT 1 FROM public.assignments a
            JOIN public.enrollments e ON e.course_id = a.course_id
            WHERE a.assignment_id = submissions.assignment_id
              AND e.student_id = current_app_user_id()
              AND a.status = 'PUBLISHED'
              AND a.deadline IS NOT NULL
              AND clock_timestamp() <= a.deadline
        )
    );

DROP POLICY IF EXISTS submissions_update_policy ON public.submissions;
CREATE POLICY submissions_update_policy ON public.submissions FOR UPDATE
    USING (
        (current_app_user_role() IN ('STUDENT', 'CR')
            AND student_id = current_app_user_id()
            AND status = 'UNSUBMITTED')
        OR (
            current_app_user_role() = 'TEACHER'
            AND status = 'SUBMITTED'
            AND EXISTS (
                SELECT 1 FROM public.assignments a
                JOIN public.courses c ON c.course_id = a.course_id
                WHERE a.assignment_id = submissions.assignment_id
                  AND c.teacher_id = current_app_user_id()
            )
        )
    )
    WITH CHECK (
        (
            current_app_user_role() IN ('STUDENT', 'CR')
            AND student_id = current_app_user_id()
            AND marks_obtained IS NULL
            AND (
                (status = 'UNSUBMITTED' AND wax_seal_token IS NULL)
                OR (
                    status = 'SUBMITTED'
                    AND wax_seal_token IS NOT NULL
                    AND EXISTS (
                        SELECT 1 FROM public.files f
                        WHERE f.submission_id = submissions.submission_id
                          AND f.category = 'Assignment_submission'
                          AND f.uploaded_by_student = current_app_user_id()
                          AND f.sha256_hash IS NOT NULL
                    )
                )
            )
            AND EXISTS (
                SELECT 1 FROM public.assignments a
                JOIN public.enrollments e ON e.course_id = a.course_id
                WHERE a.assignment_id = submissions.assignment_id
                  AND e.student_id = current_app_user_id()
                  AND a.status = 'PUBLISHED'
                  AND a.deadline IS NOT NULL
                  AND clock_timestamp() <= a.deadline
            )
        )
        OR (
            current_app_user_role() = 'TEACHER'
            AND status = 'GRADED'
            AND marks_obtained IS NOT NULL
            AND (
                (
                    wax_seal_token IS NOT NULL
                    AND EXISTS (
                        SELECT 1 FROM public.files f
                        WHERE f.submission_id = submissions.submission_id
                          AND f.category = 'Assignment_submission'
                          AND f.sha256_hash IS NOT NULL
                    )
                )
                OR (
                    wax_seal_token IS NULL
                    AND current_setting('app.assignment_legacy_override', TRUE) = 'true'
                )
            )
            AND EXISTS (
                SELECT 1 FROM public.assignments a
                JOIN public.courses c ON c.course_id = a.course_id
                WHERE a.assignment_id = submissions.assignment_id
                  AND c.teacher_id = current_app_user_id()
            )
        )
    );

DROP POLICY IF EXISTS files_select_policy ON public.files;
CREATE POLICY files_select_policy ON public.files FOR SELECT USING (
    uploaded_by_student = current_app_user_id()
    OR uploaded_by_teacher = current_app_user_id()
    OR (
        current_app_user_role() = 'ADMIN'
        AND category <> 'Assignment_submission'
    )
    OR (
        current_app_user_role() = 'TEACHER'
        AND app_current_user_teaches_course(course_id)
    )
    OR (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND category IN ('Assignment_attachment', 'Announcement_attachment', 'Class_material')
        AND app_current_user_enrolled_in_course(course_id)
    )
);

DROP POLICY IF EXISTS files_insert_policy ON public.files;
CREATE POLICY files_insert_policy ON public.files FOR INSERT WITH CHECK (
    (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND uploaded_by_student = current_app_user_id()
        AND category = 'Assignment_submission'
        AND EXISTS (
            SELECT 1 FROM public.submissions s
            JOIN public.assignments a ON a.assignment_id = s.assignment_id
            JOIN public.enrollments e ON e.course_id = a.course_id
            WHERE s.submission_id = files.submission_id
              AND s.student_id = current_app_user_id()
              AND s.status = 'UNSUBMITTED'
              AND e.student_id = current_app_user_id()
              AND a.status = 'PUBLISHED'
              AND a.deadline IS NOT NULL
              AND clock_timestamp() <= a.deadline
        )
    )
    OR (
        current_app_user_role() = 'TEACHER'
        AND uploaded_by_teacher = current_app_user_id()
        AND category IN ('Assignment_attachment', 'Announcement_attachment', 'Class_material')
        AND app_current_user_teaches_course(course_id)
    )
);

DROP POLICY IF EXISTS files_delete_policy ON public.files;
CREATE POLICY files_delete_policy ON public.files FOR DELETE USING (
    current_app_user_role() = 'ADMIN'
    OR (
        current_app_user_role() = 'TEACHER'
        AND uploaded_by_teacher = current_app_user_id()
    )
    OR (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND uploaded_by_student = current_app_user_id()
        AND EXISTS (
            SELECT 1 FROM public.submissions s
            WHERE s.submission_id = files.submission_id
              AND s.student_id = current_app_user_id()
              AND s.status = 'UNSUBMITTED'
        )
    )
);

CREATE OR REPLACE FUNCTION public.audit_legacy_assignment_grade(
    p_actor_user_id INTEGER,
    p_submission_id INTEGER,
    p_marks_obtained NUMERIC,
    p_reason TEXT
) RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF p_actor_user_id IS DISTINCT FROM public.current_app_user_id()
       OR public.current_app_user_role() <> 'TEACHER'
       OR current_setting('app.assignment_legacy_override', TRUE) IS DISTINCT FROM 'true' THEN
        RAISE EXCEPTION 'Teacher identity is required for legacy grade override';
    END IF;
    IF p_reason IS NULL OR length(btrim(p_reason)) < 10 THEN
        RAISE EXCEPTION 'A meaningful override reason is required';
    END IF;
    IF NOT EXISTS (
        SELECT 1
        FROM public.submissions s
        JOIN public.assignments a ON a.assignment_id = s.assignment_id
        JOIN public.courses c ON c.course_id = a.course_id
        WHERE s.submission_id = p_submission_id
          AND s.status = 'GRADED'
          AND s.wax_seal_token IS NULL
          AND s.marks_obtained = p_marks_obtained
          AND c.teacher_id = p_actor_user_id
    ) THEN
        RAISE EXCEPTION 'Graded submission is not owned by this teacher';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM public.audit_logs al
        WHERE al.action_type = 'MARKS_UPDATE'
          AND al.target_table = 'submissions'
          AND al.target_record_id = p_submission_id
          AND al.new_values ->> 'legacy_override' = 'true'
    ) THEN
        RAISE EXCEPTION 'Legacy grade override was already audited';
    END IF;

    INSERT INTO public.audit_logs (
        actor_user_id, action_type, target_table, target_record_id, new_values
    )
    VALUES (
        p_actor_user_id,
        'MARKS_UPDATE',
        'submissions',
        p_submission_id,
        jsonb_build_object(
            'marks_obtained', p_marks_obtained,
            'legacy_override', TRUE,
            'reason', p_reason
        )
    );
END;
$$;

REVOKE ALL ON FUNCTION public.audit_legacy_assignment_grade(INTEGER, INTEGER, NUMERIC, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.audit_legacy_assignment_grade(INTEGER, INTEGER, NUMERIC, TEXT)
    TO classoverflow_app;

COMMIT;
