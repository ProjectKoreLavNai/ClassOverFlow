-- Allow students to edit their own turned-in submission before turning it in again.
ALTER POLICY submissions_update_policy ON public.submissions
    USING (
        (current_app_user_role() IN ('STUDENT', 'CR')
            AND student_id = current_app_user_id()
            AND status IN ('UNSUBMITTED', 'SUBMITTED'))
        OR (
            current_app_user_role() = 'TEACHER'
            AND status = 'SUBMITTED'
            AND EXISTS (
                SELECT 1 FROM public.assignments a
                JOIN public.courses c ON c.course_id = a.course_id
                WHERE a.assignment_id = submissions.assignment_id
                  AND c.teacher_id = current_app_user_id()
            )
        )
    );
