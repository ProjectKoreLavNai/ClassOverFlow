BEGIN;

CREATE TABLE public.calendar_notes (
    note_id BIGSERIAL PRIMARY KEY,
    user_id INT NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    note_date DATE NOT NULL,
    title VARCHAR(120) NOT NULL CHECK (char_length(trim(title)) > 0),
    body TEXT NOT NULL CHECK (char_length(trim(body)) > 0 AND char_length(body) <= 5000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_calendar_notes_user_date
    ON public.calendar_notes(user_id, note_date, note_id);

ALTER TABLE public.calendar_notes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.calendar_notes FORCE ROW LEVEL SECURITY;

CREATE POLICY calendar_notes_owner_policy ON public.calendar_notes FOR ALL
    USING (
        public.current_app_user_role() = 'STUDENT'
        AND user_id = public.current_app_user_id()
    )
    WITH CHECK (
        public.current_app_user_role() = 'STUDENT'
        AND user_id = public.current_app_user_id()
    );

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.calendar_notes TO classoverflow_app;
GRANT USAGE, SELECT ON SEQUENCE public.calendar_notes_note_id_seq TO classoverflow_app;

ALTER ROLE classoverflow_app NOBYPASSRLS;

COMMIT;
