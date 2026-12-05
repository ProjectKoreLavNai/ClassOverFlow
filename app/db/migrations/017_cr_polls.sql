-- 017_cr_polls.sql
-- CR Polls with database-enforced single vote per student (uq_cr_poll_single_vote),
-- anonymous aggregate vote counting via SECURITY DEFINER, RLS policies, and
-- POLL_CREATED streaming support.

BEGIN;

-- 1. Core tables
CREATE TABLE IF NOT EXISTS public.cr_polls (
    poll_id SERIAL PRIMARY KEY,
    course_id INT NOT NULL REFERENCES public.courses(course_id) ON DELETE CASCADE,
    created_by INT NOT NULL REFERENCES public.students(student_id) ON DELETE CASCADE,
    question TEXT NOT NULL CHECK (char_length(trim(question)) > 0 AND char_length(question) <= 300),
    options JSONB NOT NULL CHECK (
        jsonb_typeof(options) = 'array'
        AND jsonb_array_length(options) BETWEEN 2 AND 4
    ),
    status VARCHAR(16) NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'CLOSED')),
    closes_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_cr_polls_course_created
    ON public.cr_polls(course_id, created_at DESC);

CREATE TABLE IF NOT EXISTS public.cr_poll_votes (
    vote_id SERIAL PRIMARY KEY,
    poll_id INT NOT NULL REFERENCES public.cr_polls(poll_id) ON DELETE CASCADE,
    student_id INT NOT NULL REFERENCES public.students(student_id) ON DELETE CASCADE,
    option_index INT NOT NULL CHECK (option_index >= 0 AND option_index < 4),
    voted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_cr_poll_single_vote UNIQUE (poll_id, student_id)
);

CREATE INDEX IF NOT EXISTS idx_cr_poll_votes_poll
    ON public.cr_poll_votes(poll_id, option_index);

-- 2. Trigger enforcing valid option bounds and open poll window on vote insert
CREATE OR REPLACE FUNCTION public.guard_cr_poll_vote_insert()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_status TEXT;
    v_closes_at TIMESTAMPTZ;
    v_option_count INT;
BEGIN
    SELECT status, closes_at, jsonb_array_length(options)
    INTO v_status, v_closes_at, v_option_count
    FROM public.cr_polls
    WHERE poll_id = NEW.poll_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Poll not found' USING ERRCODE = '23503';
    END IF;
    IF v_status <> 'OPEN' OR (v_closes_at IS NOT NULL AND v_closes_at <= clock_timestamp()) THEN
        RAISE EXCEPTION 'Poll is closed for voting' USING ERRCODE = '42501';
    END IF;
    IF NEW.option_index < 0 OR NEW.option_index >= v_option_count THEN
        RAISE EXCEPTION 'Invalid poll option index' USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_cr_poll_vote_insert() FROM PUBLIC;

DROP TRIGGER IF EXISTS cr_poll_votes_guard_insert ON public.cr_poll_votes;
CREATE TRIGGER cr_poll_votes_guard_insert
    BEFORE INSERT ON public.cr_poll_votes
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_cr_poll_vote_insert();

-- 3. Trigger preventing mutation of immutable poll fields (CR may only transition OPEN -> CLOSED)
CREATE OR REPLACE FUNCTION public.guard_cr_poll_update()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF OLD.poll_id IS DISTINCT FROM NEW.poll_id
       OR OLD.course_id IS DISTINCT FROM NEW.course_id
       OR OLD.created_by IS DISTINCT FROM NEW.created_by
       OR OLD.question IS DISTINCT FROM NEW.question
       OR OLD.options IS DISTINCT FROM NEW.options
       OR OLD.closes_at IS DISTINCT FROM NEW.closes_at
       OR OLD.created_at IS DISTINCT FROM NEW.created_at
    THEN
        RAISE EXCEPTION 'Poll definition cannot be modified after creation'
            USING ERRCODE = '42501';
    END IF;
    IF OLD.status = 'CLOSED' AND NEW.status <> 'CLOSED' THEN
        RAISE EXCEPTION 'A closed poll cannot be reopened'
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_cr_poll_update() FROM PUBLIC;

DROP TRIGGER IF EXISTS cr_polls_guard_update ON public.cr_polls;
CREATE TRIGGER cr_polls_guard_update
    BEFORE UPDATE ON public.cr_polls
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_cr_poll_update();

-- 4. Anonymous vote-count aggregator (keeps individual classmates' votes private under RLS)
CREATE OR REPLACE FUNCTION public.app_get_poll_vote_counts(p_poll_ids INT[])
RETURNS TABLE (
    poll_id INT,
    option_index INT,
    vote_count INT
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT v.poll_id, v.option_index, COUNT(*)::INT AS vote_count
    FROM public.cr_poll_votes v
    JOIN public.cr_polls p ON p.poll_id = v.poll_id
    WHERE v.poll_id = ANY(p_poll_ids)
      AND (
          public.current_app_user_role() = 'ADMIN'
          OR public.app_current_user_teaches_course(p.course_id)
          OR public.app_current_user_enrolled_in_course(p.course_id)
      )
    GROUP BY v.poll_id, v.option_index;
$$;

REVOKE ALL ON FUNCTION public.app_get_poll_vote_counts(INT[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_get_poll_vote_counts(INT[]) TO classoverflow_app;

-- 5. Enable RLS & policies
ALTER TABLE public.cr_polls ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.cr_poll_votes ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS cr_polls_select_policy ON public.cr_polls;
CREATE POLICY cr_polls_select_policy ON public.cr_polls FOR SELECT
    USING (
        public.current_app_user_role() = 'ADMIN'
        OR public.app_current_user_teaches_course(course_id)
        OR public.app_current_user_enrolled_in_course(course_id)
    );

DROP POLICY IF EXISTS cr_polls_cr_insert_policy ON public.cr_polls;
CREATE POLICY cr_polls_cr_insert_policy ON public.cr_polls FOR INSERT
    WITH CHECK (
        public.current_app_user_role() IN ('STUDENT', 'CR')
        AND created_by = public.current_app_user_id()
        AND status = 'OPEN'
        AND public.app_current_user_enrolled_in_course(course_id)
        AND EXISTS (
            SELECT 1 FROM public.students s
            WHERE s.student_id = public.current_app_user_id()
              AND s.cr_status = TRUE
        )
    );

DROP POLICY IF EXISTS cr_polls_cr_update_policy ON public.cr_polls;
CREATE POLICY cr_polls_cr_update_policy ON public.cr_polls FOR UPDATE
    USING (
        public.current_app_user_role() IN ('STUDENT', 'CR')
        AND created_by = public.current_app_user_id()
        AND public.app_current_user_enrolled_in_course(course_id)
        AND EXISTS (
            SELECT 1 FROM public.students s
            WHERE s.student_id = public.current_app_user_id()
              AND s.cr_status = TRUE
        )
    )
    WITH CHECK (
        public.current_app_user_role() IN ('STUDENT', 'CR')
        AND created_by = public.current_app_user_id()
        AND status IN ('OPEN', 'CLOSED')
    );

DROP POLICY IF EXISTS cr_poll_votes_select_policy ON public.cr_poll_votes;
CREATE POLICY cr_poll_votes_select_policy ON public.cr_poll_votes FOR SELECT
    USING (
        public.current_app_user_role() = 'ADMIN'
        OR student_id = public.current_app_user_id()
        OR EXISTS (
            SELECT 1 FROM public.cr_polls p
            WHERE p.poll_id = cr_poll_votes.poll_id
              AND public.app_current_user_teaches_course(p.course_id)
        )
    );

DROP POLICY IF EXISTS cr_poll_votes_insert_policy ON public.cr_poll_votes;
CREATE POLICY cr_poll_votes_insert_policy ON public.cr_poll_votes FOR INSERT
    WITH CHECK (
        public.current_app_user_role() IN ('STUDENT', 'CR')
        AND student_id = public.current_app_user_id()
        AND EXISTS (
            SELECT 1 FROM public.cr_polls p
            WHERE p.poll_id = cr_poll_votes.poll_id
              AND p.status = 'OPEN'
              AND (p.closes_at IS NULL OR p.closes_at > clock_timestamp())
              AND public.app_current_user_enrolled_in_course(p.course_id)
        )
    );

-- 6. Table & sequence grants for application role
GRANT SELECT, INSERT, UPDATE ON public.cr_polls TO classoverflow_app;
GRANT SELECT, INSERT ON public.cr_poll_votes TO classoverflow_app;
GRANT USAGE, SELECT ON SEQUENCE public.cr_polls_poll_id_seq TO classoverflow_app;
GRANT USAGE, SELECT ON SEQUENCE public.cr_poll_votes_vote_id_seq TO classoverflow_app;

-- 7. Allow POLL_CREATED in notification_queue constraint & CR RLS policy
ALTER TABLE public.notification_queue
    DROP CONSTRAINT IF EXISTS notification_queue_event_type_check;

ALTER TABLE public.notification_queue
    ADD CONSTRAINT notification_queue_event_type_check
    CHECK (
        event_type IN (
            'ANNOUNCEMENT',
            'ASSIGNMENT_PUBLISHED',
            'QUIZ_PUBLISHED',
            'POLL_CREATED',
            'SCHEDULE_UPDATE',
            'DEADLINE_ALERT'
        )
    );

DROP POLICY IF EXISTS notification_queue_rls_policy ON public.notification_queue;
CREATE POLICY notification_queue_rls_policy ON public.notification_queue FOR ALL
    USING (
        current_app_user_role() = 'ADMIN'
        OR EXISTS (
            SELECT 1 FROM public.courses c
            WHERE c.course_id = notification_queue.course_id AND c.teacher_id = current_app_user_id()
        )
        OR (
            current_app_user_role() IN ('STUDENT', 'CR')
            AND triggered_by_user = current_app_user_id()
            AND EXISTS (
                SELECT 1 FROM public.enrollments e
                JOIN public.students s ON s.student_id = e.student_id
                WHERE e.course_id = notification_queue.course_id
                  AND s.student_id = current_app_user_id()
                  AND s.cr_status = TRUE
            )
        )
    )
    WITH CHECK (
        current_app_user_role() = 'ADMIN'
        OR EXISTS (
            SELECT 1 FROM public.courses c
            WHERE c.course_id = notification_queue.course_id AND c.teacher_id = current_app_user_id()
        )
        OR (
            current_app_user_role() IN ('STUDENT', 'CR')
            AND triggered_by_user = current_app_user_id()
            AND event_type IN ('ANNOUNCEMENT', 'SCHEDULE_UPDATE', 'DEADLINE_ALERT', 'POLL_CREATED')
            AND EXISTS (
                SELECT 1 FROM public.enrollments e
                JOIN public.students s ON s.student_id = e.student_id
                WHERE e.course_id = notification_queue.course_id
                  AND s.student_id = current_app_user_id()
                  AND s.cr_status = TRUE
            )
        )
    );

COMMIT;
