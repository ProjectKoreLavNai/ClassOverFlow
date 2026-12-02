-- 014_mcq_quiz_workflow.sql
-- AI-assisted MCQ authoring, immutable published questions, and timed attempts.

BEGIN;

DO $$
DECLARE
    unexpected_policies TEXT;
BEGIN
    SELECT string_agg(format('%I.%I:%I', schemaname, tablename, policyname), ', ')
    INTO unexpected_policies
    FROM pg_catalog.pg_policies
    WHERE schemaname = 'public'
      AND tablename IN ('quizzes', 'questions', 'quiz_attempts')
      AND NOT (
          (tablename = 'quizzes' AND policyname IN (
              'quizzes_select_policy', 'quizzes_teacher_write_policy',
              'quizzes_teacher_insert_policy', 'quizzes_teacher_update_policy',
              'quizzes_teacher_delete_policy'
          ))
          OR (tablename = 'questions' AND policyname IN ('questions_select_policy', 'questions_teacher_write_policy'))
          OR (tablename = 'quiz_attempts' AND policyname IN (
              'quiz_attempts_select_policy', 'quiz_attempts_insert_policy', 'quiz_attempts_update_policy'
          ))
      );

    IF unexpected_policies IS NOT NULL THEN
        RAISE EXCEPTION 'Review unrecognized quiz RLS policies before applying migration 014: %',
            unexpected_policies;
    END IF;
END;
$$;

ALTER TABLE public.quizzes
    ADD COLUMN IF NOT EXISTS question_count INT NOT NULL DEFAULT 1
        CHECK (question_count > 0);

-- The baseline has no question_count column, so 1 is the new-column default for legacy quizzes.
UPDATE public.quizzes q
SET question_count = GREATEST(
    1,
    (SELECT COUNT(*) FROM public.questions question WHERE question.quiz_id = q.quiz_id)
)
WHERE q.question_count = 1;

ALTER TABLE public.questions
    ADD COLUMN IF NOT EXISTS explanation TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS question_kind VARCHAR(20) NOT NULL DEFAULT 'FINALIZED',
    ADD COLUMN IF NOT EXISTS generation_id INT,
    ADD COLUMN IF NOT EXISTS generation_data JSONB,
    ADD COLUMN IF NOT EXISTS is_selected BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS question_fingerprint CHAR(64);

ALTER TABLE public.questions
    ALTER COLUMN question_text DROP NOT NULL,
    ALTER COLUMN option_a DROP NOT NULL,
    ALTER COLUMN option_b DROP NOT NULL,
    ALTER COLUMN option_c DROP NOT NULL,
    ALTER COLUMN option_d DROP NOT NULL,
    ALTER COLUMN correct_option DROP NOT NULL,
    ALTER COLUMN marks DROP NOT NULL,
    ALTER COLUMN explanation DROP NOT NULL,
    DROP CONSTRAINT IF EXISTS questions_correct_option_check,
    DROP CONSTRAINT IF EXISTS questions_marks_check,
    ADD CONSTRAINT chk_questions_record_shape CHECK (COALESCE(
        (question_kind = 'GENERATION'
         AND question_text IS NULL AND option_a IS NULL AND option_b IS NULL
         AND option_c IS NULL AND option_d IS NULL AND correct_option IS NULL
         AND marks IS NULL AND explanation IS NULL AND generation_id IS NULL
         AND question_fingerprint IS NULL AND NOT is_selected
         AND generation_data IS NOT NULL AND jsonb_typeof(generation_data) = 'object')
        OR
        (question_kind IN ('CANDIDATE', 'FINALIZED')
         AND correct_option IN ('A', 'B', 'C', 'D')
         AND marks > 0 AND generation_data IS NULL
         AND (question_fingerprint IS NULL OR (
             char_length(trim(question_text)) > 0
             AND char_length(trim(option_a)) > 0 AND char_length(trim(option_b)) > 0
             AND char_length(trim(option_c)) > 0 AND char_length(trim(option_d)) > 0
             AND lower(trim(option_a)) <> lower(trim(option_b))
             AND lower(trim(option_a)) <> lower(trim(option_c))
             AND lower(trim(option_a)) <> lower(trim(option_d))
             AND lower(trim(option_b)) <> lower(trim(option_c))
             AND lower(trim(option_b)) <> lower(trim(option_d))
             AND lower(trim(option_c)) <> lower(trim(option_d))
             AND char_length(trim(explanation)) > 0
             AND explanation !~ E'[\\n\\r]'
         ))
         AND (
             (question_kind = 'CANDIDATE' AND generation_id IS NOT NULL
              AND question_fingerprint IS NOT NULL)
             OR (question_kind = 'FINALIZED' AND NOT is_selected)
         )),
        FALSE
    )),
    ADD CONSTRAINT uq_questions_id_quiz UNIQUE (question_id, quiz_id),
    ADD CONSTRAINT fk_question_generation
        FOREIGN KEY (generation_id, quiz_id)
        REFERENCES public.questions(question_id, quiz_id)
        ON DELETE CASCADE;

CREATE INDEX IF NOT EXISTS idx_questions_generation
    ON public.questions(quiz_id, generation_id, question_id)
    WHERE question_kind IN ('CANDIDATE', 'FINALIZED');
CREATE UNIQUE INDEX IF NOT EXISTS uq_questions_quiz_fingerprint
    ON public.questions(quiz_id, question_fingerprint)
    WHERE question_fingerprint IS NOT NULL;

ALTER TABLE public.quiz_attempts
    ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS attempt_status VARCHAR(20) NOT NULL DEFAULT 'IN_PROGRESS';

UPDATE public.quiz_attempts
SET attempt_status = CASE WHEN submitted_at IS NULL THEN 'IN_PROGRESS' ELSE 'SUBMITTED' END
WHERE attempt_status = 'IN_PROGRESS' AND submitted_at IS NOT NULL;

UPDATE public.quizzes
SET status = 'CLOSED'
WHERE status = 'PUBLISHED'
  AND (duration_minutes IS NULL OR duration_minutes <= 0);

UPDATE public.quiz_attempts a
SET expires_at = LEAST(
    a.started_at + (q.duration_minutes * INTERVAL '1 minute'),
    COALESCE(q.end_time, 'infinity'::timestamptz)
)
FROM public.quizzes q
WHERE q.quiz_id = a.quiz_id
  AND a.expires_at IS NULL
  AND a.submitted_at IS NULL
  AND q.duration_minutes IS NOT NULL
  AND q.duration_minutes > 0;

UPDATE public.quiz_attempts a
SET expires_at = clock_timestamp()
FROM public.quizzes q
WHERE q.quiz_id = a.quiz_id
  AND a.submitted_at IS NULL
  AND (q.duration_minutes IS NULL OR q.duration_minutes <= 0);

UPDATE public.quiz_attempts
SET expires_at = clock_timestamp()
WHERE submitted_at IS NULL AND expires_at IS NULL;

ALTER TABLE public.quiz_attempts
    ADD CONSTRAINT chk_quiz_attempt_status
        CHECK (attempt_status IN ('IN_PROGRESS', 'SUBMITTED', 'TIMED_OUT'));

ALTER TABLE public.quizzes
    ADD CONSTRAINT chk_published_quiz_duration
        CHECK (
            status <> 'PUBLISHED'
            OR (duration_minutes IS NOT NULL AND duration_minutes > 0)
        );

ALTER TABLE public.quiz_attempts
    ADD CONSTRAINT chk_active_quiz_attempt_expiry
        CHECK (
            submitted_at IS NOT NULL
            OR (expires_at IS NOT NULL AND isfinite(expires_at))
        );

CREATE INDEX IF NOT EXISTS idx_quiz_attempts_expiration
    ON public.quiz_attempts(expires_at)
    WHERE submitted_at IS NULL;
ALTER TABLE public.quizzes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.quiz_attempts ENABLE ROW LEVEL SECURITY;

CREATE OR REPLACE FUNCTION public.quiz_answer_review_released(p_quiz_id INT)
RETURNS BOOLEAN
LANGUAGE SQL
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.quizzes q
        WHERE q.quiz_id = p_quiz_id
          AND (
              q.status = 'CLOSED'
              OR (q.end_time IS NOT NULL AND q.end_time <= clock_timestamp())
          )
          AND NOT EXISTS (
              SELECT 1
              FROM public.quiz_attempts a
              WHERE a.quiz_id = q.quiz_id
                AND a.submitted_at IS NULL
                AND (a.expires_at IS NULL OR a.expires_at > clock_timestamp())
          )
    );
$$;

REVOKE ALL ON FUNCTION public.quiz_answer_review_released(INT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.quiz_answer_review_released(INT) TO classoverflow_app;

CREATE OR REPLACE FUNCTION public.guard_student_quiz_attempt_update()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF public.current_app_user_role() IN ('STUDENT', 'CR')
       AND current_setting('app.quiz_server_grading', TRUE) IS DISTINCT FROM 'true'
       AND (
           NEW.attempt_id IS DISTINCT FROM OLD.attempt_id
           OR NEW.quiz_id IS DISTINCT FROM OLD.quiz_id
           OR NEW.student_id IS DISTINCT FROM OLD.student_id
           OR NEW.score IS DISTINCT FROM OLD.score
           OR NEW.started_at IS DISTINCT FROM OLD.started_at
           OR NEW.expires_at IS DISTINCT FROM OLD.expires_at
           OR NEW.submitted_at IS DISTINCT FROM OLD.submitted_at
           OR NEW.attempt_status IS DISTINCT FROM OLD.attempt_status
       )
    THEN
        RAISE EXCEPTION 'Students may only update saved quiz answers'
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_student_quiz_attempt_update() FROM PUBLIC;

CREATE OR REPLACE FUNCTION public.set_student_quiz_attempt_timing()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    quiz_duration INTEGER;
    quiz_end_time TIMESTAMPTZ;
BEGIN
    IF public.current_app_user_role() IN ('STUDENT', 'CR') THEN
        SELECT duration_minutes, end_time
        INTO quiz_duration, quiz_end_time
        FROM public.quizzes
        WHERE quiz_id = NEW.quiz_id;

        IF NOT FOUND OR quiz_duration IS NULL OR quiz_duration <= 0 THEN
            RAISE EXCEPTION 'A positive quiz duration is required to start an attempt'
                USING ERRCODE = '23514';
        END IF;

        NEW.started_at := clock_timestamp();
        NEW.expires_at := LEAST(
            NEW.started_at + (quiz_duration * INTERVAL '1 minute'),
            COALESCE(quiz_end_time, 'infinity'::timestamptz)
        );
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.set_student_quiz_attempt_timing() FROM PUBLIC;

CREATE OR REPLACE FUNCTION public.guard_question_workflow()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    parent_kind TEXT;
    parent_status TEXT;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.question_kind = 'FINALIZED' AND pg_trigger_depth() <= 1 THEN
            RAISE EXCEPTION 'Finalized quiz questions cannot be deleted'
                USING ERRCODE = '42501';
        END IF;
        RETURN OLD;
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.question_kind = 'FINALIZED' THEN
            RAISE EXCEPTION 'Questions must be finalized from selected candidates'
                USING ERRCODE = '42501';
        END IF;
        IF NEW.question_kind = 'GENERATION' THEN
            IF NEW.generation_data->>'status' IS DISTINCT FROM 'PENDING'
               OR NEW.generation_data->>'requested_by'
                  IS DISTINCT FROM public.current_app_user_id()::text
            THEN
                RAISE EXCEPTION 'A generation must start pending for its requesting teacher'
                    USING ERRCODE = '42501';
            END IF;
        ELSIF NEW.question_kind = 'CANDIDATE' THEN
            SELECT question_kind, generation_data->>'status'
            INTO parent_kind, parent_status
            FROM public.questions
            WHERE question_id = NEW.generation_id
              AND quiz_id = NEW.quiz_id;
            IF parent_kind IS DISTINCT FROM 'GENERATION'
               OR parent_status IS DISTINCT FROM 'PENDING'
            THEN
                RAISE EXCEPTION 'Candidate questions must be inserted into a pending generation'
                    USING ERRCODE = '23514';
            END IF;
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.question_kind = 'GENERATION' THEN
        IF NEW.question_kind IS DISTINCT FROM 'GENERATION'
           OR (to_jsonb(OLD) - ARRAY['generation_data']) IS DISTINCT FROM
              (to_jsonb(NEW) - ARRAY['generation_data'])
           OR OLD.generation_data->>'status' IS DISTINCT FROM 'PENDING'
           OR (NEW.generation_data->>'status' IS DISTINCT FROM 'COMPLETED'
               AND NEW.generation_data->>'status' IS DISTINCT FROM 'FAILED')
           OR (OLD.generation_data - ARRAY['status', 'failure_reason', 'completed_at'])
              IS DISTINCT FROM
              (NEW.generation_data - ARRAY['status', 'failure_reason', 'completed_at'])
        THEN
            RAISE EXCEPTION 'Generation metadata may only transition from pending to completed or failed'
                USING ERRCODE = '42501';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.question_kind = 'CANDIDATE' THEN
        SELECT generation_data->>'status' INTO parent_status
        FROM public.questions
        WHERE question_id = OLD.generation_id
          AND quiz_id = OLD.quiz_id
          AND question_kind = 'GENERATION';
        IF parent_status IS DISTINCT FROM 'COMPLETED' THEN
            RAISE EXCEPTION 'Only completed generations may be selected or finalized'
                USING ERRCODE = '42501';
        END IF;

        IF NEW.question_kind = 'CANDIDATE' THEN
            IF (to_jsonb(OLD) - ARRAY['is_selected']) IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY['is_selected'])
            THEN
                RAISE EXCEPTION 'Candidate question content is immutable'
                    USING ERRCODE = '42501';
            END IF;
        ELSIF NEW.question_kind = 'FINALIZED' THEN
            IF OLD.is_selected IS DISTINCT FROM TRUE
               OR NEW.is_selected IS DISTINCT FROM FALSE
               OR (to_jsonb(OLD) - ARRAY['question_kind', 'marks', 'is_selected'])
                  IS DISTINCT FROM
                  (to_jsonb(NEW) - ARRAY['question_kind', 'marks', 'is_selected'])
            THEN
                RAISE EXCEPTION 'Only selected candidates may be finalized without content changes'
                    USING ERRCODE = '42501';
            END IF;
        ELSE
            RAISE EXCEPTION 'Candidate question state cannot be changed'
                USING ERRCODE = '42501';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.question_kind = 'FINALIZED' AND OLD IS DISTINCT FROM NEW THEN
        RAISE EXCEPTION 'Finalized quiz questions are immutable'
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_question_workflow() FROM PUBLIC;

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
       OR OLD.duration_minutes IS DISTINCT FROM NEW.duration_minutes
       OR OLD.start_time IS DISTINCT FROM NEW.start_time
       OR OLD.end_time IS DISTINCT FROM NEW.end_time
       OR OLD.created_at IS DISTINCT FROM NEW.created_at
    THEN
        RAISE EXCEPTION 'Published quiz configuration is immutable'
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

REVOKE ALL ON FUNCTION public.guard_published_quiz_mutation() FROM PUBLIC;

DROP TRIGGER IF EXISTS quiz_attempts_guard_student_update ON public.quiz_attempts;
CREATE TRIGGER quiz_attempts_guard_student_update
    BEFORE UPDATE ON public.quiz_attempts
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_student_quiz_attempt_update();

DROP TRIGGER IF EXISTS quiz_attempts_set_student_timing ON public.quiz_attempts;
CREATE TRIGGER quiz_attempts_set_student_timing
    BEFORE INSERT ON public.quiz_attempts
    FOR EACH ROW
    EXECUTE FUNCTION public.set_student_quiz_attempt_timing();

DROP TRIGGER IF EXISTS questions_guard_workflow ON public.questions;
CREATE TRIGGER questions_guard_workflow
    BEFORE INSERT OR UPDATE OR DELETE ON public.questions
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_question_workflow();

DROP TRIGGER IF EXISTS quizzes_guard_published_mutation ON public.quizzes;
CREATE TRIGGER quizzes_guard_published_mutation
    BEFORE UPDATE OR DELETE ON public.quizzes
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_published_quiz_mutation();

DROP POLICY IF EXISTS quizzes_select_policy ON public.quizzes;
CREATE POLICY quizzes_select_policy ON public.quizzes FOR SELECT
    USING (
        (current_app_user_role() = 'TEACHER'
         AND public.app_current_user_teaches_course(course_id))
        OR (
            current_app_user_role() IN ('STUDENT', 'CR')
            AND status IN ('PUBLISHED', 'CLOSED')
            AND public.app_current_user_enrolled_in_course(course_id)
        )
    );

DROP POLICY IF EXISTS quizzes_teacher_write_policy ON public.quizzes;
DROP POLICY IF EXISTS quizzes_teacher_insert_policy ON public.quizzes;
CREATE POLICY quizzes_teacher_insert_policy ON public.quizzes FOR INSERT
    WITH CHECK (
        current_app_user_role() = 'TEACHER'
        AND created_by = current_app_user_id()
        AND status = 'DRAFT'
        AND public.app_current_user_teaches_course(course_id)
    );

DROP POLICY IF EXISTS quizzes_teacher_update_policy ON public.quizzes;
CREATE POLICY quizzes_teacher_update_policy ON public.quizzes FOR UPDATE
    USING (
        current_app_user_role() = 'TEACHER'
        AND created_by = current_app_user_id()
        AND status IN ('DRAFT', 'PUBLISHED')
        AND public.app_current_user_teaches_course(course_id)
    )
    WITH CHECK (
        current_app_user_role() = 'TEACHER'
        AND created_by = current_app_user_id()
        AND status IN ('DRAFT', 'PUBLISHED', 'CLOSED')
        AND public.app_current_user_teaches_course(course_id)
    );

DROP POLICY IF EXISTS quizzes_teacher_delete_policy ON public.quizzes;
CREATE POLICY quizzes_teacher_delete_policy ON public.quizzes FOR DELETE
    USING (
        current_app_user_role() = 'TEACHER'
        AND created_by = current_app_user_id()
        AND status = 'DRAFT'
        AND public.app_current_user_teaches_course(course_id)
    );

DROP POLICY IF EXISTS questions_select_policy ON public.questions;
CREATE POLICY questions_select_policy ON public.questions FOR SELECT
    USING (
        (current_app_user_role() = 'TEACHER' AND EXISTS (
            SELECT 1
            FROM public.quizzes q
            WHERE q.quiz_id = questions.quiz_id
              AND public.app_current_user_teaches_course(q.course_id)
        ))
        OR (
            current_app_user_role() IN ('STUDENT', 'CR')
            AND EXISTS (
                SELECT 1 FROM public.quizzes q
                WHERE q.quiz_id = questions.quiz_id
                  AND public.app_current_user_enrolled_in_course(q.course_id)
                  AND (
                      (questions.question_kind = 'FINALIZED'
                       AND q.status = 'PUBLISHED'
                       AND (q.start_time IS NULL OR clock_timestamp() >= q.start_time)
                       AND (q.end_time IS NULL OR clock_timestamp() < q.end_time))
                      OR EXISTS (
                          SELECT 1 FROM public.quiz_attempts a
                          WHERE a.quiz_id = q.quiz_id
                            AND questions.question_kind = 'FINALIZED'
                            AND a.student_id = current_app_user_id()
                            AND a.submitted_at IS NOT NULL
                            AND public.quiz_answer_review_released(q.quiz_id)
                      )
                  )
            )
        )
    );

DROP POLICY IF EXISTS questions_teacher_write_policy ON public.questions;
CREATE POLICY questions_teacher_write_policy ON public.questions FOR ALL
    USING (
        current_app_user_role() = 'TEACHER'
        AND EXISTS (
            SELECT 1 FROM public.quizzes q
            WHERE q.quiz_id = questions.quiz_id
              AND public.app_current_user_teaches_course(q.course_id)
              AND q.status = 'DRAFT'
        )
    )
    WITH CHECK (
        current_app_user_role() = 'TEACHER'
        AND EXISTS (
            SELECT 1 FROM public.quizzes q
            WHERE q.quiz_id = questions.quiz_id
              AND public.app_current_user_teaches_course(q.course_id)
              AND q.status = 'DRAFT'
        )
    );

DROP POLICY IF EXISTS quiz_attempts_select_policy ON public.quiz_attempts;
CREATE POLICY quiz_attempts_select_policy ON public.quiz_attempts FOR SELECT
    USING (
        (current_app_user_role() IN ('STUDENT', 'CR')
         AND student_id = current_app_user_id()
         AND public.app_current_user_enrolled_in_course(
             (SELECT q.course_id FROM public.quizzes q WHERE q.quiz_id = quiz_attempts.quiz_id)
         ))
        OR (current_app_user_role() = 'TEACHER' AND EXISTS (
            SELECT 1 FROM public.quizzes q
            WHERE q.quiz_id = quiz_attempts.quiz_id
              AND public.app_current_user_teaches_course(q.course_id)
        ))
    );

DROP POLICY IF EXISTS quiz_attempts_insert_policy ON public.quiz_attempts;
CREATE POLICY quiz_attempts_insert_policy ON public.quiz_attempts FOR INSERT
    WITH CHECK (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND student_id = current_app_user_id()
        AND submitted_at IS NULL
        AND score IS NULL
        AND attempt_status = 'IN_PROGRESS'
        AND answers = '{}'::jsonb
        AND EXISTS (
            SELECT 1 FROM public.quizzes q
            WHERE q.quiz_id = quiz_attempts.quiz_id
              AND public.app_current_user_enrolled_in_course(q.course_id)
              AND q.status = 'PUBLISHED'
              AND q.duration_minutes IS NOT NULL
              AND q.duration_minutes > 0
              AND (q.start_time IS NULL OR clock_timestamp() >= q.start_time)
              AND (q.end_time IS NULL OR clock_timestamp() < q.end_time)
              AND quiz_attempts.started_at <= clock_timestamp()
              AND quiz_attempts.started_at >= clock_timestamp() - INTERVAL '5 seconds'
              AND quiz_attempts.expires_at > quiz_attempts.started_at
              AND quiz_attempts.expires_at = LEAST(
                  quiz_attempts.started_at + (q.duration_minutes * INTERVAL '1 minute'),
                  COALESCE(q.end_time, 'infinity'::timestamptz)
              )
              AND quiz_attempts.expires_at IS NOT NULL
              AND isfinite(quiz_attempts.expires_at)
        )
    );

DROP POLICY IF EXISTS quiz_attempts_update_policy ON public.quiz_attempts;
CREATE POLICY quiz_attempts_update_policy ON public.quiz_attempts FOR UPDATE
    USING (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND student_id = current_app_user_id()
        AND submitted_at IS NULL
        AND expires_at IS NOT NULL
        AND expires_at > clock_timestamp()
        AND EXISTS (
            SELECT 1
            FROM public.quizzes q
            WHERE q.quiz_id = quiz_attempts.quiz_id
              AND q.status = 'PUBLISHED'
              AND public.app_current_user_enrolled_in_course(q.course_id)
              AND (q.start_time IS NULL OR clock_timestamp() >= q.start_time)
              AND (q.end_time IS NULL OR clock_timestamp() < q.end_time)
        )
    )
    WITH CHECK (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND student_id = current_app_user_id()
        AND expires_at IS NOT NULL
        AND isfinite(expires_at)
        AND (
            current_setting('app.quiz_server_grading', TRUE) = 'true'
            OR (
                expires_at > clock_timestamp()
                AND EXISTS (
                    SELECT 1 FROM public.quizzes q
                    WHERE q.quiz_id = quiz_attempts.quiz_id
                      AND q.status = 'PUBLISHED'
                      AND public.app_current_user_enrolled_in_course(q.course_id)
                      AND (q.start_time IS NULL OR clock_timestamp() >= q.start_time)
                      AND (q.end_time IS NULL OR clock_timestamp() < q.end_time)
                )
            )
        )
    );

CREATE OR REPLACE FUNCTION public.finalize_expired_quiz_attempts()
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    finalized_count INTEGER;
BEGIN
    PERFORM set_config('app.quiz_server_grading', 'true', TRUE);

    WITH expired AS MATERIALIZED (
        SELECT a.attempt_id, a.quiz_id
        FROM public.quiz_attempts a
        WHERE a.submitted_at IS NULL
          AND a.expires_at IS NOT NULL
          AND a.expires_at <= clock_timestamp()
        ORDER BY a.expires_at
        LIMIT 100
        FOR UPDATE OF a SKIP LOCKED
    ),
    answer_totals AS (
        SELECT expired.attempt_id,
               COALESCE(SUM(
                   CASE
                       WHEN question.question_id IS NOT NULL
                        AND attempt.answers ->> question.question_id::text = question.correct_option
                       THEN question.marks
                       ELSE 0
                   END
               ), 0) AS score
        FROM expired
        JOIN public.quiz_attempts attempt ON attempt.attempt_id = expired.attempt_id
        LEFT JOIN public.questions question
          ON question.quiz_id = expired.quiz_id
         AND question.question_kind = 'FINALIZED'
        GROUP BY expired.attempt_id
    ),
    updated_attempts AS (
        UPDATE public.quiz_attempts attempt
        SET score = COALESCE(answer_totals.score, 0),
            submitted_at = clock_timestamp(),
            attempt_status = 'TIMED_OUT'
        FROM expired
        LEFT JOIN answer_totals ON answer_totals.attempt_id = expired.attempt_id
        WHERE attempt.attempt_id = expired.attempt_id
          AND attempt.submitted_at IS NULL
        RETURNING attempt.attempt_id
    )
    SELECT COUNT(*) INTO finalized_count FROM updated_attempts;

    PERFORM set_config('app.quiz_server_grading', 'false', TRUE);

    RETURN COALESCE(finalized_count, 0);
END;
$$;

REVOKE ALL ON FUNCTION public.finalize_expired_quiz_attempts() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.finalize_expired_quiz_attempts() TO classoverflow_app;

COMMIT;
