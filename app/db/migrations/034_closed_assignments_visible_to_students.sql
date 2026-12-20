BEGIN;

DROP POLICY IF EXISTS assignments_select_policy ON public.assignments;
CREATE POLICY assignments_select_policy ON public.assignments FOR SELECT USING (
    (
        current_app_user_role() = 'TEACHER'
        AND app_current_user_teaches_course(course_id)
        AND (status <> 'DRAFT' OR created_by = current_app_user_id())
    )
    OR (
        current_app_user_role() = 'ADMIN'
        AND status <> 'DRAFT'
    )
    OR (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND status IN ('PUBLISHED', 'CLOSED')
        AND app_current_user_enrolled_in_course(course_id)
    )
);

COMMIT;
