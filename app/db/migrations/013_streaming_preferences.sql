-- 013_streaming_preferences.sql
-- Milestone 2.4: Per-course student streaming preferences, encrypted destination storage,
-- assignment-published event support, and future-proof platform constraints.

-- 1. Widen destination_id to TEXT so Fernet-encrypted webhooks/tokens never truncate
ALTER TABLE public.user_platforms
    ALTER COLUMN destination_id TYPE TEXT;

ALTER TABLE public.notification_queue
    ALTER COLUMN destination_id TYPE TEXT;

-- 2. Expand supported platforms to include Telegram and WhatsApp alongside Discord/Messenger/Email
ALTER TABLE public.user_platforms
    DROP CONSTRAINT IF EXISTS user_platforms_platform_name_check;
ALTER TABLE public.user_platforms
    ADD CONSTRAINT user_platforms_platform_name_check
    CHECK (platform_name IN ('DISCORD', 'TELEGRAM', 'WHATSAPP', 'MESSENGER', 'EMAIL'));

ALTER TABLE public.notification_queue
    DROP CONSTRAINT IF EXISTS notification_queue_target_platform_check;
ALTER TABLE public.notification_queue
    ADD CONSTRAINT notification_queue_target_platform_check
    CHECK (target_platform IN ('DISCORD', 'TELEGRAM', 'WHATSAPP', 'MESSENGER', 'EMAIL'));

-- 3. Allow ASSIGNMENT_PUBLISHED in notification_queue.event_type
ALTER TABLE public.notification_queue
    DROP CONSTRAINT IF EXISTS notification_queue_event_type_check;
ALTER TABLE public.notification_queue
    ADD CONSTRAINT notification_queue_event_type_check
    CHECK (event_type IN ('ANNOUNCEMENT', 'ASSIGNMENT_PUBLISHED', 'SCHEDULE_UPDATE', 'DEADLINE_ALERT'));

-- 4. Allow enrolled CRs to enqueue ANNOUNCEMENT notifications alongside teachers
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
            AND event_type IN ('ANNOUNCEMENT', 'SCHEDULE_UPDATE', 'DEADLINE_ALERT')
            AND EXISTS (
                SELECT 1 FROM public.enrollments e
                JOIN public.students s ON s.student_id = e.student_id
                WHERE e.course_id = notification_queue.course_id
                  AND s.student_id = current_app_user_id()
                  AND s.cr_status = TRUE
            )
        )
    );

-- 5. Per-course streaming preferences for students
CREATE TABLE IF NOT EXISTS public.course_streaming_preferences (
    preference_id SERIAL PRIMARY KEY,
    course_id INT NOT NULL REFERENCES public.courses(course_id) ON DELETE CASCADE,
    student_id INT NOT NULL REFERENCES public.students(student_id) ON DELETE CASCADE,
    platform_name VARCHAR(50) NOT NULL CHECK (platform_name IN ('DISCORD', 'TELEGRAM', 'WHATSAPP', 'MESSENGER', 'EMAIL')),
    is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_course_student_platform UNIQUE (course_id, student_id, platform_name)
);

CREATE INDEX IF NOT EXISTS idx_course_streaming_prefs_lookup
    ON public.course_streaming_preferences(course_id, platform_name, is_enabled);

ALTER TABLE public.course_streaming_preferences ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS course_streaming_prefs_select_policy ON public.course_streaming_preferences;
CREATE POLICY course_streaming_prefs_select_policy ON public.course_streaming_preferences FOR SELECT
    USING (
        student_id = current_app_user_id()
        OR current_app_user_role() IN ('TEACHER', 'ADMIN')
    );

DROP POLICY IF EXISTS course_streaming_prefs_write_policy ON public.course_streaming_preferences;
CREATE POLICY course_streaming_prefs_write_policy ON public.course_streaming_preferences FOR ALL
    USING (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND student_id = current_app_user_id()
        AND public.app_current_user_enrolled_in_course(course_id)
    )
    WITH CHECK (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND student_id = current_app_user_id()
        AND public.app_current_user_enrolled_in_course(course_id)
    );

-- Also ensure CR role (when JWT role is 'CR' or 'STUDENT') can manage user_platforms
DROP POLICY IF EXISTS user_platforms_write_policy ON public.user_platforms;
CREATE POLICY user_platforms_write_policy ON public.user_platforms FOR ALL
    USING (current_app_user_role() IN ('STUDENT', 'CR') AND student_id = current_app_user_id())
    WITH CHECK (current_app_user_role() IN ('STUDENT', 'CR') AND student_id = current_app_user_id());
