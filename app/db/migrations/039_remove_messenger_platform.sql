-- 039_remove_messenger_platform.sql
-- Messenger was never connectable, so no rows should use it. If any do, this fails and changes nothing.
BEGIN;

ALTER TABLE public.user_platforms
    DROP CONSTRAINT IF EXISTS user_platforms_platform_name_check;
ALTER TABLE public.user_platforms
    ADD CONSTRAINT user_platforms_platform_name_check
    CHECK (platform_name IN ('DISCORD', 'TELEGRAM', 'WHATSAPP', 'EMAIL'));

ALTER TABLE public.notification_queue
    DROP CONSTRAINT IF EXISTS notification_queue_target_platform_check;
ALTER TABLE public.notification_queue
    ADD CONSTRAINT notification_queue_target_platform_check
    CHECK (target_platform IN ('DISCORD', 'TELEGRAM', 'WHATSAPP', 'EMAIL'));

ALTER TABLE public.course_streaming_preferences
    DROP CONSTRAINT IF EXISTS course_streaming_preferences_platform_name_check;
ALTER TABLE public.course_streaming_preferences
    ADD CONSTRAINT course_streaming_preferences_platform_name_check
    CHECK (platform_name IN ('DISCORD', 'TELEGRAM', 'WHATSAPP', 'EMAIL'));

COMMIT;
