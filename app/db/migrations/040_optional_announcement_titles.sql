BEGIN;

ALTER TABLE public.announcements
    ALTER COLUMN title DROP NOT NULL;

COMMIT;
