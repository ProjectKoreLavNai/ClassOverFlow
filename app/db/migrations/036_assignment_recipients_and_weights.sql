-- 036_assignment_recipients_and_weights.sql
-- Assign work to selected students, weight assignments inside the gradebook's
-- assignment category, and allow a teacher to correct a grade.
-- Additive: existing assignments keep going to the whole class with equal weight,
-- and no existing gradebook mark changes until that student's marks are recalculated.
BEGIN;

ALTER TABLE public.assignments
    ADD COLUMN IF NOT EXISTS audience VARCHAR(10) NOT NULL DEFAULT 'ALL'
        CHECK (audience IN ('ALL', 'SELECTED')),
    ADD COLUMN IF NOT EXISTS weight NUMERIC(6,2) NOT NULL DEFAULT 1
        CHECK (weight >= 0);

CREATE TABLE IF NOT EXISTS public.assignment_recipients (
    assignment_id INT NOT NULL REFERENCES public.assignments(assignment_id) ON DELETE CASCADE,
    student_id INT NOT NULL REFERENCES public.students(student_id) ON DELETE CASCADE,
    PRIMARY KEY (assignment_id, student_id)
);
CREATE INDEX IF NOT EXISTS idx_assignment_recipients_student
    ON public.assignment_recipients(student_id);
ALTER TABLE public.assignment_recipients ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.assignment_recipients TO classoverflow_app;

-- ---------------------------------------------------------------------------
-- Visibility
-- ---------------------------------------------------------------------------

-- SECURITY DEFINER keeps the assignments and recipients policies from recursing.
CREATE OR REPLACE FUNCTION public.app_current_user_is_assignment_recipient(p_assignment_id INT)
RETURNS BOOLEAN
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.assignment_recipients r
        WHERE r.assignment_id = p_assignment_id
          AND r.student_id = public.current_app_user_id()
    );
$$;
REVOKE ALL ON FUNCTION public.app_current_user_is_assignment_recipient(INT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_current_user_is_assignment_recipient(INT) TO classoverflow_app;

-- Submission and attachment policies look assignments up through this policy,
-- so they inherit the recipient check.
DROP POLICY IF EXISTS assignments_select_policy ON public.assignments;
CREATE POLICY assignments_select_policy ON public.assignments FOR SELECT USING (
    (
        current_app_user_role() = 'TEACHER'
        AND app_current_user_teaches_course(course_id)
        AND (status <> 'DRAFT' OR created_by = current_app_user_id())
    )
    OR (
        current_app_user_role() = 'ADMIN'
        AND status <> 'DRAFT'
    )
    OR (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND status IN ('PUBLISHED', 'CLOSED')
        AND app_current_user_enrolled_in_course(course_id)
        AND (audience = 'ALL' OR app_current_user_is_assignment_recipient(assignment_id))
    )
);

DROP POLICY IF EXISTS assignment_recipients_select_policy ON public.assignment_recipients;
CREATE POLICY assignment_recipients_select_policy ON public.assignment_recipients FOR SELECT
    USING (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND student_id = current_app_user_id()
    );

DROP POLICY IF EXISTS assignment_recipients_teacher_policy ON public.assignment_recipients;
CREATE POLICY assignment_recipients_teacher_policy ON public.assignment_recipients FOR ALL
    USING (
        current_app_user_role() = 'TEACHER'
        AND EXISTS (
            SELECT 1 FROM public.assignments a
            WHERE a.assignment_id = assignment_recipients.assignment_id
              AND app_current_user_teaches_course(a.course_id)
        )
    )
    WITH CHECK (
        current_app_user_role() = 'TEACHER'
        AND EXISTS (
            SELECT 1 FROM public.assignments a
            JOIN public.enrollments e ON e.course_id = a.course_id
            WHERE a.assignment_id = assignment_recipients.assignment_id
              AND e.student_id = assignment_recipients.student_id
              AND app_current_user_teaches_course(a.course_id)
        )
    );

-- ---------------------------------------------------------------------------
-- Unsubmitting and regrading
-- ---------------------------------------------------------------------------

-- Restores unsubmit from migration 012, which 032 dropped, and lets the course
-- teacher update work that is already graded.
DROP POLICY IF EXISTS submissions_update_policy ON public.submissions;
CREATE POLICY submissions_update_policy ON public.submissions FOR UPDATE
    USING (
        (current_app_user_role() IN ('STUDENT', 'CR')
            AND student_id = current_app_user_id()
            AND status IN ('UNSUBMITTED', 'SUBMITTED'))
        OR (
            current_app_user_role() = 'TEACHER'
            AND status IN ('SUBMITTED', 'GRADED')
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

-- Same as migration 032, except a version may now have several GRADED events.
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

-- Same as migration 011, except a corrected legacy grade is audited again.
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

-- ---------------------------------------------------------------------------
-- Gradebook sync, following the quiz-to-CT sync in migration 025
-- ---------------------------------------------------------------------------

-- The one category whose name starts with "assignment". No row when several match:
-- then the teacher keeps a column per assignment and types those marks.
CREATE OR REPLACE FUNCTION public.assignment_mark_category(p_distribution JSONB)
RETURNS TABLE (name TEXT, total_marks NUMERIC)
LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog, public
AS $$
    SELECT min(btrim(item.value->>'name')), min((item.value->>'total_marks')::NUMERIC)
    FROM jsonb_array_elements(p_distribution) AS item(value)
    WHERE lower(btrim(item.value->>'name')) LIKE 'assignment%'
    HAVING count(*) = 1;
$$;

-- Writes the weighted average of a student's graded assignments into that category.
-- p_excluded_assignment_id: an assignment about to be deleted.
-- p_clear_when_empty: remove the mark when nothing weighted is left to average.
CREATE OR REPLACE FUNCTION public.sync_assignment_mark_for_student(
    p_course_id INTEGER,
    p_student_id INTEGER,
    p_excluded_assignment_id INTEGER DEFAULT NULL,
    p_clear_when_empty BOOLEAN DEFAULT FALSE
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    category_name TEXT;
    category_total NUMERIC;
    category_score NUMERIC;
    existing_mark_id INTEGER;
BEGIN
    SELECT category.name, category.total_marks
    INTO category_name, category_total
    FROM public.courses course
    CROSS JOIN LATERAL public.assignment_mark_category(course.marks_distribution) category
    WHERE course.course_id = p_course_id;

    IF category_total IS NULL OR category_total <= 0 THEN
        RETURN;
    END IF;

    -- Same key as GradebookRepository.save_mark.
    PERFORM pg_advisory_xact_lock(
        hashtext(format('mark:%s:%s:%s', p_course_id, p_student_id, lower(category_name)))
    );

    SELECT round(
        sum(a.weight * latest.marks_obtained / a.total_marks)
            / NULLIF(sum(a.weight), 0) * category_total,
        2
    )
    INTO category_score
    FROM public.assignments a
    JOIN LATERAL (
        SELECT s.status, s.marks_obtained
        FROM public.submissions s
        WHERE s.assignment_id = a.assignment_id
          AND s.student_id = p_student_id
        ORDER BY s.attempt_number DESC, s.submission_id DESC
        LIMIT 1
    ) latest ON latest.status = 'GRADED'
    WHERE a.course_id = p_course_id
      AND a.assignment_id IS DISTINCT FROM p_excluded_assignment_id;

    SELECT mark_id
    INTO existing_mark_id
    FROM public.marks
    WHERE course_id = p_course_id
      AND student_id = p_student_id
      AND lower(btrim(assessment_name)) = lower(category_name)
    ORDER BY mark_id
    LIMIT 1
    FOR UPDATE;

    IF category_score IS NULL THEN
        IF p_clear_when_empty THEN
            DELETE FROM public.marks WHERE mark_id = existing_mark_id;
        END IF;
    ELSIF existing_mark_id IS NULL THEN
        INSERT INTO public.marks (
            course_id, student_id, assessment_name, marks_obtained, total_marks
        )
        VALUES (
            p_course_id, p_student_id, category_name, category_score, category_total
        );
    ELSE
        UPDATE public.marks
        SET assessment_name = category_name,
            marks_obtained = category_score,
            total_marks = category_total,
            recorded_at = CURRENT_TIMESTAMP
        WHERE mark_id = existing_mark_id;
    END IF;
END;
$$;
REVOKE ALL ON FUNCTION public.sync_assignment_mark_for_student(INTEGER, INTEGER, INTEGER, BOOLEAN)
    FROM PUBLIC;
-- Supabase grants new functions to its public API roles by default; only triggers may call this.
DO $$
DECLARE
    api_role TEXT;
BEGIN
    FOR api_role IN
        SELECT rolname FROM pg_catalog.pg_roles WHERE rolname IN ('anon', 'authenticated')
    LOOP
        EXECUTE format(
            'REVOKE ALL ON FUNCTION public.sync_assignment_mark_for_student(INTEGER, INTEGER, INTEGER, BOOLEAN) FROM %I',
            api_role
        );
    END LOOP;
END;
$$;

CREATE OR REPLACE FUNCTION public.sync_assignment_marks_after_grade()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    PERFORM public.sync_assignment_mark_for_student(a.course_id, NEW.student_id)
    FROM public.assignments a
    WHERE a.assignment_id = NEW.assignment_id;
    RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.sync_assignment_marks_after_grade() FROM PUBLIC;

DROP TRIGGER IF EXISTS submission_assignment_gradebook_sync ON public.submissions;
CREATE TRIGGER submission_assignment_gradebook_sync
AFTER UPDATE OF status, marks_obtained ON public.submissions
FOR EACH ROW
WHEN (
    NEW.status = 'GRADED'
    AND (OLD.status, OLD.marks_obtained) IS DISTINCT FROM (NEW.status, NEW.marks_obtained)
)
EXECUTE FUNCTION public.sync_assignment_marks_after_grade();

-- Shared by weight/total changes (AFTER UPDATE) and deletion (BEFORE DELETE,
-- while the graded submissions still say which students are affected).
CREATE OR REPLACE FUNCTION public.sync_assignment_marks_after_assignment_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    PERFORM public.sync_assignment_mark_for_student(
        OLD.course_id,
        graded.student_id,
        CASE WHEN TG_OP = 'DELETE' THEN OLD.assignment_id END,
        OLD.weight > 0
    )
    FROM (
        SELECT DISTINCT s.student_id
        FROM public.submissions s
        WHERE s.assignment_id = OLD.assignment_id AND s.status = 'GRADED'
        ORDER BY s.student_id
    ) graded;
    RETURN OLD;
END;
$$;
REVOKE ALL ON FUNCTION public.sync_assignment_marks_after_assignment_change() FROM PUBLIC;

DROP TRIGGER IF EXISTS assignment_gradebook_sync ON public.assignments;
CREATE TRIGGER assignment_gradebook_sync
AFTER UPDATE OF weight, total_marks ON public.assignments
FOR EACH ROW
WHEN ((OLD.weight, OLD.total_marks) IS DISTINCT FROM (NEW.weight, NEW.total_marks))
EXECUTE FUNCTION public.sync_assignment_marks_after_assignment_change();

DROP TRIGGER IF EXISTS assignment_delete_gradebook_sync ON public.assignments;
CREATE TRIGGER assignment_delete_gradebook_sync
BEFORE DELETE ON public.assignments
FOR EACH ROW
EXECUTE FUNCTION public.sync_assignment_marks_after_assignment_change();

CREATE OR REPLACE FUNCTION public.sync_assignment_marks_after_course_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    old_name TEXT;
    new_name TEXT;
BEGIN
    SELECT category.name INTO old_name
    FROM public.assignment_mark_category(OLD.marks_distribution) category;
    SELECT category.name INTO new_name
    FROM public.assignment_mark_category(NEW.marks_distribution) category;

    -- A renamed category keeps its marks; otherwise the old rows would be counted twice.
    IF lower(old_name) <> lower(new_name) THEN
        UPDATE public.marks renamed
        SET assessment_name = new_name
        WHERE renamed.course_id = NEW.course_id
          AND lower(btrim(renamed.assessment_name)) = lower(old_name)
          AND NOT EXISTS (
              SELECT 1 FROM public.marks existing
              WHERE existing.course_id = renamed.course_id
                AND existing.student_id = renamed.student_id
                AND lower(btrim(existing.assessment_name)) = lower(new_name)
          );
    END IF;

    PERFORM public.sync_assignment_mark_for_student(NEW.course_id, graded.student_id)
    FROM (
        SELECT DISTINCT s.student_id
        FROM public.submissions s
        JOIN public.assignments a ON a.assignment_id = s.assignment_id
        WHERE a.course_id = NEW.course_id AND s.status = 'GRADED'
        ORDER BY s.student_id
    ) graded;
    RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.sync_assignment_marks_after_course_change() FROM PUBLIC;

DROP TRIGGER IF EXISTS course_assignment_gradebook_sync ON public.courses;
CREATE TRIGGER course_assignment_gradebook_sync
AFTER UPDATE OF marks_distribution ON public.courses
FOR EACH ROW
WHEN (OLD.marks_distribution IS DISTINCT FROM NEW.marks_distribution)
EXECUTE FUNCTION public.sync_assignment_marks_after_course_change();

COMMIT;
