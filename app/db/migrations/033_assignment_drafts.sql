BEGIN;

ALTER TABLE public.assignments
    ADD COLUMN IF NOT EXISTS created_by INTEGER;

UPDATE public.assignments a
SET created_by = c.teacher_id
FROM public.courses c
WHERE c.course_id = a.course_id
  AND a.created_by IS NULL;

ALTER TABLE public.assignments
    ALTER COLUMN created_by SET NOT NULL;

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
        AND status = 'PUBLISHED'
        AND app_current_user_enrolled_in_course(course_id)
    )
);

DROP POLICY IF EXISTS assignments_teacher_write_policy ON public.assignments;
CREATE POLICY assignments_teacher_write_policy ON public.assignments FOR ALL
    USING (
        current_app_user_role() = 'TEACHER'
        AND app_current_user_teaches_course(course_id)
        AND (status <> 'DRAFT' OR created_by = current_app_user_id())
    )
    WITH CHECK (
        current_app_user_role() = 'TEACHER'
        AND app_current_user_teaches_course(course_id)
        AND (status <> 'DRAFT' OR created_by = current_app_user_id())
    );

DROP POLICY IF EXISTS files_select_policy ON public.files;
CREATE POLICY files_select_policy ON public.files FOR SELECT USING (
    (
        category <> 'Assignment_attachment'
        OR EXISTS (
            SELECT 1
            FROM public.assignments a
            WHERE a.assignment_id = files.assignment_id
              AND a.course_id = files.course_id
              AND (
                  a.status <> 'DRAFT'
                  OR (
                      current_app_user_role() = 'TEACHER'
                      AND a.created_by = current_app_user_id()
                  )
              )
        )
    )
    AND (
        (
            category <> 'Class_material'
            AND (
                uploaded_by_student = current_app_user_id()
                OR uploaded_by_teacher = current_app_user_id()
                OR (
                    current_app_user_role() = 'ADMIN'
                    AND category <> 'Assignment_submission'
                )
                OR (
                    current_app_user_role() = 'TEACHER'
                    AND app_current_user_teaches_course(course_id)
                )
                OR (
                    current_app_user_role() IN ('STUDENT', 'CR')
                    AND category IN ('Assignment_attachment', 'Announcement_attachment')
                    AND app_current_user_enrolled_in_course(course_id)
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
                          current_app_user_role() = 'TEACHER'
                          AND m.posted_by = current_app_user_id()
                          AND app_current_user_teaches_course(m.course_id)
                      )
                      OR (
                          current_app_user_role() IN ('STUDENT', 'CR')
                          AND m.status = 'PUBLISHED'
                          AND app_current_user_enrolled_in_course(m.course_id)
                      )
                  )
            )
        )
    )
);

DROP POLICY IF EXISTS files_insert_policy ON public.files;
CREATE POLICY files_insert_policy ON public.files FOR INSERT WITH CHECK (
    (
        current_app_user_role() IN ('STUDENT', 'CR')
        AND uploaded_by_student = current_app_user_id()
        AND category = 'Assignment_submission'
        AND EXISTS (
            SELECT 1 FROM public.submissions s
            JOIN public.assignments a ON a.assignment_id = s.assignment_id
            JOIN public.enrollments e ON e.course_id = a.course_id
            WHERE s.submission_id = files.submission_id
              AND s.student_id = current_app_user_id()
              AND s.status = 'UNSUBMITTED'
              AND e.student_id = current_app_user_id()
              AND a.status = 'PUBLISHED'
              AND (a.deadline IS NULL OR clock_timestamp() <= a.deadline)
        )
    )
    OR (
        current_app_user_role() = 'TEACHER'
        AND uploaded_by_teacher = current_app_user_id()
        AND category IN ('Assignment_attachment', 'Announcement_attachment')
        AND app_current_user_teaches_course(course_id)
        AND (
            category <> 'Assignment_attachment'
            OR EXISTS (
                SELECT 1
                FROM public.assignments a
                WHERE a.assignment_id = files.assignment_id
                  AND a.course_id = files.course_id
                  AND (a.status <> 'DRAFT' OR a.created_by = current_app_user_id())
            )
        )
    )
    OR (
        current_app_user_role() = 'TEACHER'
        AND uploaded_by_teacher = current_app_user_id()
        AND category = 'Class_material'
        AND app_current_user_teaches_course(course_id)
        AND app_course_is_active(course_id)
        AND EXISTS (
            SELECT 1
            FROM public.class_materials m
            WHERE m.material_id = files.material_id
              AND m.course_id = files.course_id
              AND m.posted_by = current_app_user_id()
        )
    )
);

DROP POLICY IF EXISTS files_delete_policy ON public.files;
CREATE POLICY files_delete_policy ON public.files FOR DELETE USING (
    (
        category <> 'Assignment_attachment'
        OR EXISTS (
            SELECT 1
            FROM public.assignments a
            WHERE a.assignment_id = files.assignment_id
              AND a.course_id = files.course_id
              AND (
                  a.status <> 'DRAFT'
                  OR (
                      current_app_user_role() = 'TEACHER'
                      AND a.created_by = current_app_user_id()
                  )
              )
        )
    )
    AND (
        (
            current_app_user_role() = 'ADMIN'
            AND category <> 'Class_material'
        )
        OR (
            current_app_user_role() = 'TEACHER'
            AND category <> 'Class_material'
            AND uploaded_by_teacher = current_app_user_id()
        )
        OR (
            current_app_user_role() IN ('STUDENT', 'CR')
            AND uploaded_by_student = current_app_user_id()
            AND EXISTS (
                SELECT 1
                FROM public.submissions s
                WHERE s.submission_id = files.submission_id
                  AND s.student_id = current_app_user_id()
                  AND s.status = 'UNSUBMITTED'
            )
        )
        OR (
            current_app_user_role() = 'TEACHER'
            AND category = 'Class_material'
            AND uploaded_by_teacher = current_app_user_id()
            AND app_current_user_teaches_course(course_id)
            AND app_course_is_active(course_id)
            AND EXISTS (
                SELECT 1
                FROM public.class_materials m
                WHERE m.material_id = files.material_id
                  AND m.course_id = files.course_id
                  AND m.posted_by = current_app_user_id()
            )
        )
    )
);

COMMIT;
