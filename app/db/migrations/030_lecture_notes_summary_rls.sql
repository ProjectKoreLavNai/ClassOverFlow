BEGIN;

ALTER TABLE public.lecture_notes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.lecture_notes FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS lecture_notes_select_policy ON public.lecture_notes;
CREATE POLICY lecture_notes_select_policy ON public.lecture_notes FOR SELECT
    USING (
        public.current_app_user_role() = 'STUDENT'
        AND created_by = public.current_app_user_id()
        AND public.app_current_user_enrolled_in_course(course_id)
    );

DROP POLICY IF EXISTS lecture_notes_student_write_policy ON public.lecture_notes;
CREATE POLICY lecture_notes_student_write_policy ON public.lecture_notes FOR ALL
    USING (
        public.current_app_user_role() = 'STUDENT'
        AND created_by = public.current_app_user_id()
        AND public.app_current_user_enrolled_in_course(course_id)
    )
    WITH CHECK (
        public.current_app_user_role() = 'STUDENT'
        AND created_by = public.current_app_user_id()
        AND public.app_current_user_enrolled_in_course(course_id)
        AND (
            source_file_id IS NULL
            OR EXISTS (
                SELECT 1
                FROM public.files f
                JOIN public.class_materials m ON m.material_id = f.material_id
                WHERE f.file_id = lecture_notes.source_file_id
                  AND f.category = 'Class_material'
                  AND f.course_id = lecture_notes.course_id
                  AND m.course_id = lecture_notes.course_id
                  AND m.status = 'PUBLISHED'
            )
        )
        AND (
            topic_id IS NULL
            OR EXISTS (
                SELECT 1
                FROM public.topics t
                WHERE t.topic_id = lecture_notes.topic_id
                  AND t.course_id = lecture_notes.course_id
            )
        )
    );

CREATE UNIQUE INDEX IF NOT EXISTS uq_lecture_notes_student_source_file
    ON public.lecture_notes(created_by, source_file_id)
    WHERE source_file_id IS NOT NULL;

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.lecture_notes TO classoverflow_app;


COMMIT;
