-- 015_quiz_streaming.sql
-- Allow QUIZ_PUBLISHED events in notification_queue so published MCQ quizzes
-- automatically stream (without answers or explanations) to Discord and Telegram.

ALTER TABLE public.notification_queue
    DROP CONSTRAINT IF EXISTS notification_queue_event_type_check;

ALTER TABLE public.notification_queue
    ADD CONSTRAINT notification_queue_event_type_check
    CHECK (
        event_type IN (
            'ANNOUNCEMENT',
            'ASSIGNMENT_PUBLISHED',
            'QUIZ_PUBLISHED',
            'SCHEDULE_UPDATE',
            'DEADLINE_ALERT'
        )
    );
