BEGIN;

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
              AND (a.deadline IS NULL OR clock_timestamp() <= a.deadline)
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
                  AND (a.deadline IS NULL OR clock_timestamp() <= a.deadline)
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
              AND (a.deadline IS NULL OR clock_timestamp() <= a.deadline)
        )
    )
    OR (
        current_app_user_role() = 'TEACHER'
        AND uploaded_by_teacher = current_app_user_id()
        AND category IN ('Assignment_attachment', 'Announcement_attachment')
        AND app_current_user_teaches_course(course_id)
    )
    OR (
        current_app_user_role() = 'TEACHER'
        AND uploaded_by_teacher = current_app_user_id()
        AND category = 'Class_material'
        AND app_current_user_teaches_course(course_id)
        AND app_course_is_active(course_id)
        AND EXISTS (
            SELECT 1
            FROM public.class_materials m
            WHERE m.material_id = files.material_id
              AND m.course_id = files.course_id
              AND m.posted_by = current_app_user_id()
        )
    )
);

CREATE OR REPLACE FUNCTION public.app_record_assignment_submission_history(
    p_submission_id INTEGER,
    p_event_type TEXT
) RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_actor_id INTEGER := public.current_app_user_id();
    v_role TEXT := public.current_app_user_role();
    v_assignment_id INTEGER;
    v_student_id INTEGER;
    v_course_id INTEGER;
    v_assignment_status TEXT;
    v_status TEXT;
    v_deadline TIMESTAMPTZ;
    v_submitted_at TIMESTAMPTZ;
    v_marks_obtained NUMERIC;
    v_feedback TEXT;
    v_version INTEGER;
    v_files JSONB;
    v_file_count INTEGER;
    v_invalid_file_count INTEGER;
BEGIN
    IF p_event_type IS NULL OR p_event_type NOT IN ('SUBMITTED', 'GRADED') THEN
        RAISE EXCEPTION 'Unsupported submission-history event';
    END IF;

    IF v_actor_id IS NULL THEN
        RAISE EXCEPTION 'Authenticated user is required';
    END IF;

    SELECT s.assignment_id, s.student_id, a.course_id, a.status, s.status, a.deadline,
           s.submitted_at, s.marks_obtained, s.feedback
    INTO v_assignment_id, v_student_id, v_course_id, v_assignment_status, v_status, v_deadline,
         v_submitted_at, v_marks_obtained, v_feedback
    FROM public.submissions s
    JOIN public.assignments a ON a.assignment_id = s.assignment_id
    WHERE s.submission_id = p_submission_id
    FOR UPDATE OF s;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Submission not found';
    END IF;

    IF p_event_type = 'SUBMITTED' THEN
        IF v_role IS NULL
           OR v_role NOT IN ('STUDENT', 'CR')
           OR v_student_id IS DISTINCT FROM v_actor_id
           OR v_assignment_status <> 'PUBLISHED'
           OR v_status <> 'SUBMITTED'
           OR v_submitted_at IS NULL
           OR (v_deadline IS NOT NULL AND v_submitted_at > v_deadline) THEN
            RAISE EXCEPTION 'Submission is not eligible for history recording';
        END IF;

        SELECT count(*)::INTEGER,
               count(*) FILTER (
                   WHERE f.uploaded_by_student IS DISTINCT FROM v_student_id
                      OR f.sha256_hash IS NULL
                      OR lower(btrim(f.sha256_hash)) !~ '^[0-9a-f]{64}$'
               )::INTEGER,
               COALESCE(
                   jsonb_agg(
                       jsonb_build_object(
                           'source_file_id', f.file_id,
                           'file_name', f.file_name,
                           'file_size', f.file_size,
                           'mime_type', f.mime_type,
                           'sha256_hash', lower(btrim(f.sha256_hash)),
                           'storage_bucket', f.storage_bucket,
                           'object_path', f.storage_url
                       )
                       ORDER BY f.file_id
                   ),
                   '[]'::jsonb
               )
        INTO v_file_count, v_invalid_file_count, v_files
        FROM public.files f
        WHERE f.submission_id = p_submission_id
          AND f.category = 'Assignment_submission';

        IF v_file_count = 0 OR v_invalid_file_count > 0 THEN
            RAISE EXCEPTION 'Submission files do not have valid integrity hashes';
        END IF;

        PERFORM pg_advisory_xact_lock(v_assignment_id, v_student_id);

        IF EXISTS (
            SELECT 1
            FROM public.audit_logs log
            WHERE log.action_type = 'SUBMISSION_HISTORY'
              AND log.target_table = 'submissions'
              AND log.target_record_id = p_submission_id
              AND log.new_values ->> 'event_type' = 'SUBMITTED'
              AND (log.new_values ->> 'submitted_at')::TIMESTAMPTZ = v_submitted_at
        ) THEN
            RAISE EXCEPTION 'This submission version is already recorded';
        END IF;

        SELECT COALESCE(MAX((log.new_values ->> 'version')::INTEGER), 0) + 1
        INTO v_version
        FROM public.audit_logs log
        JOIN public.submissions prior ON prior.submission_id = log.target_record_id
        WHERE log.action_type = 'SUBMISSION_HISTORY'
          AND log.target_table = 'submissions'
          AND log.new_values ->> 'event_type' = 'SUBMITTED'
          AND prior.assignment_id = v_assignment_id
          AND prior.student_id = v_student_id;

        INSERT INTO public.audit_logs (
            actor_user_id, action_type, target_table, target_record_id, new_values, created_at
        )
        VALUES (
            v_actor_id,
            'SUBMISSION_HISTORY',
            'submissions',
            p_submission_id,
            jsonb_build_object(
                'event_type', 'SUBMITTED',
                'version', v_version,
                'submitted_at', v_submitted_at,
                'files', v_files
            ),
            clock_timestamp()
        );
        RETURN;
    END IF;

    IF v_role IS DISTINCT FROM 'TEACHER'
       OR NOT public.app_current_user_teaches_course(v_course_id)
       OR v_status <> 'GRADED'
       OR v_marks_obtained IS NULL THEN
        RAISE EXCEPTION 'Teacher is not authorized to record this grade';
    END IF;

    SELECT MAX((log.new_values ->> 'version')::INTEGER)
    INTO v_version
    FROM public.audit_logs log
    WHERE log.action_type = 'SUBMISSION_HISTORY'
      AND log.target_table = 'submissions'
      AND log.target_record_id = p_submission_id
      AND log.new_values ->> 'event_type' = 'SUBMITTED';

    IF v_version IS NULL THEN
        RAISE EXCEPTION 'Submission history is unavailable';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.audit_logs log
        WHERE log.action_type = 'SUBMISSION_HISTORY'
          AND log.target_table = 'submissions'
          AND log.target_record_id = p_submission_id
          AND log.new_values ->> 'event_type' = 'GRADED'
          AND (log.new_values ->> 'version')::INTEGER = v_version
    ) THEN
        RAISE EXCEPTION 'Grade history is already recorded';
    END IF;

    INSERT INTO public.audit_logs (
        actor_user_id, action_type, target_table, target_record_id,
        old_values, new_values, created_at
    )
    VALUES (
        v_actor_id,
        'SUBMISSION_HISTORY',
        'submissions',
        p_submission_id,
        NULL,
        jsonb_build_object(
            'event_type', 'GRADED',
            'version', v_version,
            'submitted_at', v_submitted_at,
            'marks_obtained', v_marks_obtained,
            'feedback', v_feedback
        ),
        clock_timestamp()
    );
END;
$$;

COMMIT;
