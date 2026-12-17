BEGIN;

ALTER TABLE public.lecture_plans
    ADD COLUMN IF NOT EXISTS draft_json JSONB NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE public.lecture_plans ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.lecture_plans FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS lecture_plans_teacher_policy ON public.lecture_plans;
CREATE POLICY lecture_plans_teacher_policy ON public.lecture_plans FOR ALL
    USING (
        public.current_app_user_role() = 'TEACHER'
        AND created_by = public.current_app_user_id()
        AND EXISTS (
            SELECT 1
            FROM public.courses c
            WHERE c.course_id = lecture_plans.course_id
              AND c.teacher_id = public.current_app_user_id()
              AND c.is_active
        )
    )
    WITH CHECK (
        public.current_app_user_role() = 'TEACHER'
        AND created_by = public.current_app_user_id()
        AND EXISTS (
            SELECT 1
            FROM public.courses c
            WHERE c.course_id = lecture_plans.course_id
              AND c.teacher_id = public.current_app_user_id()
              AND c.is_active
        )
        AND plan_status = 'DRAFT'
        AND (
            topic_id IS NULL
            OR EXISTS (
                SELECT 1
                FROM public.topics t
                WHERE t.topic_id = lecture_plans.topic_id
                  AND t.course_id = lecture_plans.course_id
            )
        )
    );

CREATE INDEX IF NOT EXISTS idx_lecture_plans_course_owner
    ON public.lecture_plans(course_id, created_by, created_at DESC);

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.lecture_plans TO classoverflow_app;

COMMIT;
