BEGIN;

ALTER TABLE public.audit_logs
    DROP CONSTRAINT IF EXISTS audit_logs_action_type_check;

ALTER TABLE public.audit_logs
    ADD CONSTRAINT audit_logs_action_type_check CHECK (
        action_type IN (
            'ROLE_CHANGE',
            'ACCOUNT_VERIFICATION',
            'CR_STATUS_CHANGE',
            'MARKS_INSERT',
            'MARKS_UPDATE',
            'MARKS_DELETE',
            'COURSE_DELETE',
            'SUBMISSION_HISTORY'
        )
    );

CREATE INDEX IF NOT EXISTS audit_logs_submission_history_idx
    ON public.audit_logs (target_record_id, created_at, audit_id)
    WHERE action_type = 'SUBMISSION_HISTORY'
      AND target_table = 'submissions';

-- A submission row can be resubmitted, so attempt_number does not encode every
-- historical version; backfill persisted versions by their server timestamp.
WITH snapshots AS (
    SELECT
        s.submission_id,
        s.assignment_id,
        s.student_id,
        s.submitted_at,
        s.marks_obtained,
        s.feedback,
        s.status,
        row_number() OVER (
            PARTITION BY s.assignment_id, s.student_id
            ORDER BY s.submitted_at, s.submission_id
        )::INTEGER AS version
    FROM public.submissions s
    WHERE s.status IN ('SUBMITTED', 'GRADED')
)
INSERT INTO public.audit_logs (
    actor_user_id, action_type, target_table, target_record_id,
    new_values, created_at
)
SELECT
    snapshot.student_id,
    'SUBMISSION_HISTORY',
    'submissions',
    snapshot.submission_id,
    jsonb_build_object(
        'event_type', 'SUBMITTED',
        'version', snapshot.version,
        'submitted_at', snapshot.submitted_at,
        'files', COALESCE((
            SELECT jsonb_agg(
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
            )
            FROM public.files f
            WHERE f.submission_id = snapshot.submission_id
              AND f.category = 'Assignment_submission'
        ), '[]'::jsonb),
        'legacy_snapshot', TRUE
    ),
    COALESCE(snapshot.submitted_at, clock_timestamp())
FROM snapshots snapshot;

WITH snapshots AS (
    SELECT
        s.submission_id,
        s.assignment_id,
        s.student_id,
        s.submitted_at,
        s.marks_obtained,
        s.feedback,
        row_number() OVER (
            PARTITION BY s.assignment_id, s.student_id
            ORDER BY s.submitted_at, s.submission_id
        )::INTEGER AS version
    FROM public.submissions s
    WHERE s.status = 'GRADED'
)
INSERT INTO public.audit_logs (
    actor_user_id, action_type, target_table, target_record_id,
    new_values, created_at
)
SELECT
    NULL,
    'SUBMISSION_HISTORY',
    'submissions',
    snapshot.submission_id,
    jsonb_build_object(
        'event_type', 'GRADED',
        'version', snapshot.version,
        'submitted_at', snapshot.submitted_at,
        'marks_obtained', snapshot.marks_obtained,
        'feedback', snapshot.feedback,
        'legacy_snapshot', TRUE
    ),
    clock_timestamp()
FROM snapshots snapshot;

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
           OR v_deadline IS NULL
           OR v_submitted_at > v_deadline THEN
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

CREATE OR REPLACE FUNCTION public.app_get_assignment_submission_history(
    p_submission_id INTEGER
) RETURNS JSONB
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
    v_status TEXT;
    v_current_version INTEGER;
    v_history JSONB;
BEGIN
    SELECT s.assignment_id, s.student_id, a.course_id, s.status
    INTO v_assignment_id, v_student_id, v_course_id, v_status
    FROM public.submissions s
    JOIN public.assignments a ON a.assignment_id = s.assignment_id
    WHERE s.submission_id = p_submission_id;

    IF NOT FOUND THEN
        RETURN '[]'::jsonb;
    END IF;

    IF v_role IN ('STUDENT', 'CR') THEN
        IF v_student_id IS DISTINCT FROM v_actor_id THEN
            RETURN '[]'::jsonb;
        END IF;
    ELSIF v_role = 'TEACHER' THEN
        IF NOT public.app_current_user_teaches_course(v_course_id)
           OR v_status NOT IN ('SUBMITTED', 'GRADED') THEN
            RETURN '[]'::jsonb;
        END IF;
    ELSE
        RETURN '[]'::jsonb;
    END IF;

    SELECT MAX((log.new_values ->> 'version')::INTEGER)
    INTO v_current_version
    FROM public.audit_logs log
    JOIN public.submissions event_submission
      ON event_submission.submission_id = log.target_record_id
    WHERE log.action_type = 'SUBMISSION_HISTORY'
      AND log.target_table = 'submissions'
      AND log.new_values ->> 'event_type' = 'SUBMITTED'
      AND event_submission.assignment_id = v_assignment_id
      AND event_submission.student_id = v_student_id;

    SELECT COALESCE(
        jsonb_agg(
            jsonb_build_object(
                'version', (log.new_values ->> 'version')::INTEGER,
                'event_type', log.new_values ->> 'event_type',
                'event_at', CASE
                    WHEN log.new_values ->> 'event_type' = 'GRADED'
                         AND log.new_values ->> 'legacy_snapshot' = 'true'
                    THEN NULL
                    ELSE to_jsonb(log.created_at)
                END,
                'submitted_at', log.new_values -> 'submitted_at',
                'marks_obtained', log.new_values -> 'marks_obtained',
                'feedback', log.new_values -> 'feedback',
                'is_current', (
                    log.new_values ->> 'event_type' = 'SUBMITTED'
                    AND (log.new_values ->> 'version')::INTEGER = v_current_version
                ),
                'files', COALESCE((
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'file_name', history_file.value ->> 'file_name',
                            'file_size', (history_file.value ->> 'file_size')::BIGINT,
                            'mime_type', history_file.value ->> 'mime_type',
                            'file_index', history_file.ordinality::INTEGER - 1
                        )
                        ORDER BY history_file.ordinality
                    )
                    FROM jsonb_array_elements(
                        COALESCE(log.new_values -> 'files', '[]'::jsonb)
                    ) WITH ORDINALITY AS history_file(value, ordinality)
                ), '[]'::jsonb)
            )
            ORDER BY
                (log.new_values ->> 'version')::INTEGER,
                log.created_at,
                log.audit_id
        ),
        '[]'::jsonb
    )
    INTO v_history
    FROM public.audit_logs log
    JOIN public.submissions event_submission
      ON event_submission.submission_id = log.target_record_id
    WHERE log.action_type = 'SUBMISSION_HISTORY'
      AND log.target_table = 'submissions'
      AND log.new_values ->> 'event_type' IN ('SUBMITTED', 'GRADED')
      AND event_submission.assignment_id = v_assignment_id
      AND event_submission.student_id = v_student_id;

    RETURN v_history;
END;
$$;

CREATE OR REPLACE FUNCTION public.app_get_assignment_submission_history_file(
    p_submission_id INTEGER,
    p_version INTEGER,
    p_file_index INTEGER
) RETURNS JSONB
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
    v_status TEXT;
    v_file JSONB;
BEGIN
    IF p_version IS NULL OR p_version < 1 OR p_file_index IS NULL OR p_file_index < 0 THEN
        RETURN NULL;
    END IF;

    SELECT s.assignment_id, s.student_id, a.course_id, s.status
    INTO v_assignment_id, v_student_id, v_course_id, v_status
    FROM public.submissions s
    JOIN public.assignments a ON a.assignment_id = s.assignment_id
    WHERE s.submission_id = p_submission_id;

    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    IF v_role IN ('STUDENT', 'CR') THEN
        IF v_student_id IS DISTINCT FROM v_actor_id THEN
            RETURN NULL;
        END IF;
    ELSIF v_role = 'TEACHER' THEN
        IF NOT public.app_current_user_teaches_course(v_course_id)
           OR v_status NOT IN ('SUBMITTED', 'GRADED') THEN
            RETURN NULL;
        END IF;
    ELSE
        RETURN NULL;
    END IF;

    SELECT jsonb_build_object(
               'file_name', snapshot_file.value ->> 'file_name',
               'file_size', (snapshot_file.value ->> 'file_size')::BIGINT,
               'mime_type', snapshot_file.value ->> 'mime_type',
               'sha256_hash', snapshot_file.value ->> 'sha256_hash',
               'storage_bucket', snapshot_file.value ->> 'storage_bucket',
               'object_path', snapshot_file.value ->> 'object_path'
           )
    INTO v_file
    FROM public.audit_logs log
    JOIN public.submissions event_submission
      ON event_submission.submission_id = log.target_record_id
    CROSS JOIN LATERAL jsonb_array_elements(
        COALESCE(log.new_values -> 'files', '[]'::jsonb)
    ) WITH ORDINALITY AS snapshot_file(value, ordinality)
    WHERE log.action_type = 'SUBMISSION_HISTORY'
      AND log.target_table = 'submissions'
      AND log.new_values ->> 'event_type' = 'SUBMITTED'
      AND (log.new_values ->> 'version')::INTEGER = p_version
      AND event_submission.assignment_id = v_assignment_id
      AND event_submission.student_id = v_student_id
      AND snapshot_file.ordinality = p_file_index + 1
      AND lower(btrim(snapshot_file.value ->> 'sha256_hash')) ~ '^[0-9a-f]{64}$'
    ORDER BY log.created_at, log.audit_id
    LIMIT 1;

    RETURN v_file;
END;
$$;

CREATE OR REPLACE FUNCTION public.app_submission_file_is_historical(
    p_file_id INTEGER
) RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_student_id INTEGER;
    v_submission_status TEXT;
BEGIN
    IF public.current_app_user_role() IS NULL
       OR public.current_app_user_role() NOT IN ('STUDENT', 'CR') THEN
        RAISE EXCEPTION 'Student access is required';
    END IF;

    SELECT s.student_id, s.status
    INTO v_student_id, v_submission_status
    FROM public.files f
    JOIN public.submissions s ON s.submission_id = f.submission_id
    WHERE f.file_id = p_file_id
      AND f.category = 'Assignment_submission';

    IF NOT FOUND
       OR v_student_id IS DISTINCT FROM public.current_app_user_id()
       OR v_submission_status <> 'UNSUBMITTED' THEN
        RAISE EXCEPTION 'Submission file cannot be checked for history';
    END IF;

    RETURN EXISTS (
        SELECT 1
        FROM public.audit_logs log
        CROSS JOIN LATERAL jsonb_array_elements(
            COALESCE(log.new_values -> 'files', '[]'::jsonb)
        ) AS historical_file(value)
        WHERE log.action_type = 'SUBMISSION_HISTORY'
          AND log.target_table = 'submissions'
          AND historical_file.value ->> 'source_file_id' = p_file_id::TEXT
    );
END;
$$;

REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.audit_logs FROM classoverflow_app;

REVOKE ALL ON FUNCTION public.app_record_assignment_submission_history(INTEGER, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.app_get_assignment_submission_history(INTEGER) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.app_get_assignment_submission_history_file(INTEGER, INTEGER, INTEGER) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.app_submission_file_is_historical(INTEGER) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.app_record_assignment_submission_history(INTEGER, TEXT)
    TO classoverflow_app;
GRANT EXECUTE ON FUNCTION public.app_get_assignment_submission_history(INTEGER)
    TO classoverflow_app;
GRANT EXECUTE ON FUNCTION public.app_get_assignment_submission_history_file(INTEGER, INTEGER, INTEGER)
    TO classoverflow_app;
GRANT EXECUTE ON FUNCTION public.app_submission_file_is_historical(INTEGER)
    TO classoverflow_app;

COMMIT;
