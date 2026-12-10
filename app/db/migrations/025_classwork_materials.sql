BEGIN;

ALTER TABLE public.class_materials
    ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
        CHECK (status IN ('DRAFT', 'PUBLISHED')),
    ADD COLUMN IF NOT EXISTS material_type VARCHAR(20) NOT NULL DEFAULT 'DOCUMENT'
        CHECK (material_type IN (
            'LECTURE_NOTES',
            'READING',
            'COURSE_OUTLINE',
            'DOCUMENT',
            'EXTERNAL_LINK'
        )),
    ADD COLUMN IF NOT EXISTS external_url TEXT,
    ADD COLUMN IF NOT EXISTS published_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS edited_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE public.class_materials
    DROP CONSTRAINT IF EXISTS chk_class_material_external_url,
    DROP CONSTRAINT IF EXISTS chk_class_material_publication;

ALTER TABLE public.class_materials
    ADD CONSTRAINT chk_class_material_external_url CHECK (
        (
            material_type = 'EXTERNAL_LINK'
            AND external_url IS NOT NULL
            AND char_length(external_url) <= 2048
            AND external_url ~ '^https?://[^[:space:]]+$'
        )
        OR
        (material_type <> 'EXTERNAL_LINK' AND external_url IS NULL)
    ),
    ADD CONSTRAINT chk_class_material_publication CHECK (
        (status = 'DRAFT' AND published_at IS NULL)
        OR
        (status = 'PUBLISHED' AND published_at IS NOT NULL)
    );

ALTER TABLE public.announcements
    ADD COLUMN IF NOT EXISTS material_id INT;

ALTER TABLE public.announcements
    DROP CONSTRAINT IF EXISTS announcements_material_id_fkey;

ALTER TABLE public.announcements
    ADD CONSTRAINT announcements_material_id_fkey
    FOREIGN KEY (material_id)
    REFERENCES public.class_materials(material_id)
    ON DELETE RESTRICT;

CREATE UNIQUE INDEX IF NOT EXISTS uq_announcements_material_id
    ON public.announcements(material_id)
    WHERE material_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_class_materials_course_status
    ON public.class_materials(course_id, status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_class_materials_topic
    ON public.class_materials(topic_id);

CREATE INDEX IF NOT EXISTS idx_files_material_category
    ON public.files(material_id, category)
    WHERE material_id IS NOT NULL;

CREATE OR REPLACE FUNCTION public.guard_class_material_topic()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF NEW.topic_id IS NOT NULL AND NOT EXISTS (
        SELECT 1
        FROM public.topics t
        WHERE t.topic_id = NEW.topic_id
          AND t.course_id = NEW.course_id
    ) THEN
        RAISE EXCEPTION 'Material topic must belong to the same course';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS guard_class_material_topic ON public.class_materials;
CREATE TRIGGER guard_class_material_topic
BEFORE INSERT OR UPDATE OF course_id, topic_id ON public.class_materials
FOR EACH ROW EXECUTE FUNCTION public.guard_class_material_topic();

CREATE OR REPLACE FUNCTION public.guard_class_material_lifecycle()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF OLD.status = 'PUBLISHED'
       AND (NEW.status <> 'PUBLISHED' OR NEW.published_at IS DISTINCT FROM OLD.published_at) THEN
        RAISE EXCEPTION 'Published materials cannot revert to draft or change publication time';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS guard_class_material_lifecycle ON public.class_materials;
CREATE TRIGGER guard_class_material_lifecycle
BEFORE UPDATE OF status, published_at ON public.class_materials
FOR EACH ROW EXECUTE FUNCTION public.guard_class_material_lifecycle();

CREATE OR REPLACE FUNCTION public.guard_material_announcement()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.material_id IS NOT NULL THEN
            RAISE EXCEPTION 'A published material Stream reference cannot be deleted';
        END IF;
        RETURN OLD;
    END IF;

    IF NEW.material_id IS NOT NULL AND NOT EXISTS (
        SELECT 1
        FROM public.class_materials m
        WHERE m.material_id = NEW.material_id
          AND m.course_id = NEW.course_id
          AND m.posted_by = NEW.posted_by
          AND m.status = 'PUBLISHED'
    ) THEN
        RAISE EXCEPTION 'Material announcement must reference its published material and course';
    END IF;

    IF TG_OP = 'UPDATE'
       AND OLD.material_id IS NOT NULL
       AND (
           NEW.material_id IS DISTINCT FROM OLD.material_id
           OR NEW.course_id IS DISTINCT FROM OLD.course_id
           OR NEW.posted_by IS DISTINCT FROM OLD.posted_by
       ) THEN
        RAISE EXCEPTION 'A material Stream reference cannot be reassigned';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS guard_material_announcement ON public.announcements;
CREATE TRIGGER guard_material_announcement
BEFORE INSERT OR UPDATE OR DELETE ON public.announcements
FOR EACH ROW EXECUTE FUNCTION public.guard_material_announcement();

ALTER TABLE public.class_materials ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.class_materials FORCE ROW LEVEL SECURITY;
ALTER TABLE public.files ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.files FORCE ROW LEVEL SECURITY;
ALTER TABLE public.announcements ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.announcements FORCE ROW LEVEL SECURITY;
ALTER TABLE public.topics ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.topics FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS class_materials_select_policy ON public.class_materials;
CREATE POLICY class_materials_select_policy ON public.class_materials FOR SELECT
    USING (
        (
            public.current_app_user_role() = 'TEACHER'
            AND posted_by = public.current_app_user_id()
            AND public.app_current_user_teaches_course(course_id)
        )
        OR (
            public.current_app_user_role() IN ('STUDENT', 'CR')
            AND status = 'PUBLISHED'
            AND public.app_current_user_enrolled_in_course(course_id)
        )
    );

DROP POLICY IF EXISTS class_materials_teacher_write_policy ON public.class_materials;
CREATE POLICY class_materials_teacher_write_policy ON public.class_materials FOR ALL
    USING (
        public.current_app_user_role() = 'TEACHER'
        AND posted_by = public.current_app_user_id()
        AND public.app_current_user_teaches_course(course_id)
        AND public.app_course_is_active(course_id)
    )
    WITH CHECK (
        public.current_app_user_role() = 'TEACHER'
        AND posted_by = public.current_app_user_id()
        AND public.app_current_user_teaches_course(course_id)
        AND public.app_course_is_active(course_id)
    );

DROP POLICY IF EXISTS files_select_policy ON public.files;
CREATE POLICY files_select_policy ON public.files FOR SELECT USING (
    (
        category <> 'Class_material'
        AND (
            uploaded_by_student = public.current_app_user_id()
            OR uploaded_by_teacher = public.current_app_user_id()
            OR (
                public.current_app_user_role() = 'ADMIN'
                AND category <> 'Assignment_submission'
            )
            OR (
                public.current_app_user_role() = 'TEACHER'
                AND public.app_current_user_teaches_course(course_id)
            )
            OR (
                public.current_app_user_role() IN ('STUDENT', 'CR')
                AND category IN ('Assignment_attachment', 'Announcement_attachment')
                AND public.app_current_user_enrolled_in_course(course_id)
            )
        )
    )
    OR (
        category = 'Class_material'
        AND EXISTS (
            SELECT 1
            FROM public.class_materials m
            WHERE m.material_id = files.material_id
              AND m.course_id = files.course_id
              AND (
                  (
                      public.current_app_user_role() = 'TEACHER'
                      AND m.posted_by = public.current_app_user_id()
                      AND public.app_current_user_teaches_course(m.course_id)
                  )
                  OR (
                      public.current_app_user_role() IN ('STUDENT', 'CR')
                      AND m.status = 'PUBLISHED'
                      AND public.app_current_user_enrolled_in_course(m.course_id)
                  )
              )
        )
    )
);

DROP POLICY IF EXISTS files_insert_policy ON public.files;
CREATE POLICY files_insert_policy ON public.files FOR INSERT WITH CHECK (
    (
        public.current_app_user_role() IN ('STUDENT', 'CR')
        AND uploaded_by_student = public.current_app_user_id()
        AND category = 'Assignment_submission'
        AND EXISTS (
            SELECT 1
            FROM public.submissions s
            JOIN public.assignments a ON a.assignment_id = s.assignment_id
            JOIN public.enrollments e ON e.course_id = a.course_id
            WHERE s.submission_id = files.submission_id
              AND s.student_id = public.current_app_user_id()
              AND s.status = 'UNSUBMITTED'
              AND e.student_id = public.current_app_user_id()
              AND a.status = 'PUBLISHED'
              AND a.deadline IS NOT NULL
              AND clock_timestamp() <= a.deadline
        )
    )
    OR (
        public.current_app_user_role() = 'TEACHER'
        AND uploaded_by_teacher = public.current_app_user_id()
        AND category IN ('Assignment_attachment', 'Announcement_attachment')
        AND public.app_current_user_teaches_course(course_id)
    )
    OR (
        public.current_app_user_role() = 'TEACHER'
        AND uploaded_by_teacher = public.current_app_user_id()
        AND category = 'Class_material'
        AND public.app_current_user_teaches_course(course_id)
        AND public.app_course_is_active(course_id)
        AND EXISTS (
            SELECT 1
            FROM public.class_materials m
            WHERE m.material_id = files.material_id
              AND m.course_id = files.course_id
              AND m.posted_by = public.current_app_user_id()
        )
    )
);

DROP POLICY IF EXISTS files_delete_policy ON public.files;
CREATE POLICY files_delete_policy ON public.files FOR DELETE USING (
    (
        public.current_app_user_role() = 'ADMIN'
        AND category <> 'Class_material'
    )
    OR (
        public.current_app_user_role() = 'TEACHER'
        AND category <> 'Class_material'
        AND uploaded_by_teacher = public.current_app_user_id()
    )
    OR (
        public.current_app_user_role() IN ('STUDENT', 'CR')
        AND uploaded_by_student = public.current_app_user_id()
        AND EXISTS (
            SELECT 1
            FROM public.submissions s
            WHERE s.submission_id = files.submission_id
              AND s.student_id = public.current_app_user_id()
              AND s.status = 'UNSUBMITTED'
        )
    )
    OR (
        public.current_app_user_role() = 'TEACHER'
        AND category = 'Class_material'
        AND uploaded_by_teacher = public.current_app_user_id()
        AND public.app_current_user_teaches_course(course_id)
        AND public.app_course_is_active(course_id)
        AND EXISTS (
            SELECT 1
            FROM public.class_materials m
            WHERE m.material_id = files.material_id
              AND m.course_id = files.course_id
              AND m.posted_by = public.current_app_user_id()
        )
    )
);

DROP POLICY IF EXISTS announcements_select_policy ON public.announcements;
CREATE POLICY announcements_select_policy ON public.announcements FOR SELECT
    USING (
        public.app_current_user_teaches_course(course_id)
        OR public.app_current_user_enrolled_in_course(course_id)
    );

DROP POLICY IF EXISTS announcements_teacher_write_policy ON public.announcements;
CREATE POLICY announcements_teacher_write_policy ON public.announcements FOR ALL
    USING (
        public.current_app_user_role() = 'TEACHER'
        AND posted_by = public.current_app_user_id()
        AND public.app_current_user_teaches_course(course_id)
    )
    WITH CHECK (
        public.current_app_user_role() = 'TEACHER'
        AND posted_by = public.current_app_user_id()
        AND public.app_current_user_teaches_course(course_id)
    );

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.class_materials TO classoverflow_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.announcements TO classoverflow_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.files TO classoverflow_app;
GRANT USAGE, SELECT ON SEQUENCE public.class_materials_material_id_seq TO classoverflow_app;
GRANT USAGE, SELECT ON SEQUENCE public.announcements_announcement_id_seq TO classoverflow_app;
GRANT USAGE, SELECT ON SEQUENCE public.files_file_id_seq TO classoverflow_app;

REVOKE ALL ON FUNCTION public.guard_class_material_topic() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.guard_class_material_lifecycle() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.guard_material_announcement() FROM PUBLIC;

ALTER ROLE classoverflow_app NOBYPASSRLS;

COMMIT;
