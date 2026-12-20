BEGIN;

CREATE INDEX IF NOT EXISTS idx_assignments_course_created
    ON public.assignments(course_id, created_at DESC, assignment_id DESC);

CREATE INDEX IF NOT EXISTS idx_quizzes_course_created
    ON public.quizzes(course_id, created_at DESC, quiz_id DESC);

CREATE INDEX IF NOT EXISTS idx_class_materials_course_created
    ON public.class_materials(course_id, created_at DESC, material_id DESC);

COMMIT;
