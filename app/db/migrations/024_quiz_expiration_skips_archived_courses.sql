BEGIN;

CREATE OR REPLACE FUNCTION public.finalize_expired_quiz_attempts()
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    finalized_count INTEGER;
BEGIN
    PERFORM set_config('app.quiz_server_grading', 'true', TRUE);

    WITH expired AS MATERIALIZED (
        SELECT a.attempt_id, a.quiz_id
        FROM public.quiz_attempts a
        JOIN public.quizzes q ON q.quiz_id = a.quiz_id
        JOIN public.courses c ON c.course_id = q.course_id
        WHERE a.submitted_at IS NULL
          AND a.expires_at IS NOT NULL
          AND a.expires_at <= clock_timestamp()
          AND c.is_active
        ORDER BY a.expires_at
        LIMIT 100
        FOR UPDATE OF a SKIP LOCKED
    ),
    answer_totals AS (
        SELECT expired.attempt_id,
               COALESCE(SUM(
                   CASE
                       WHEN question.question_id IS NOT NULL
                        AND attempt.answers ->> question.question_id::text = question.correct_option
                       THEN question.marks
                       ELSE 0
                   END
               ), 0) AS score
        FROM expired
        JOIN public.quiz_attempts attempt ON attempt.attempt_id = expired.attempt_id
        LEFT JOIN public.questions question
          ON question.quiz_id = expired.quiz_id
         AND question.question_kind = 'FINALIZED'
        GROUP BY expired.attempt_id
    ),
    updated_attempts AS (
        UPDATE public.quiz_attempts attempt
        SET score = COALESCE(answer_totals.score, 0),
            submitted_at = clock_timestamp(),
            attempt_status = 'TIMED_OUT'
        FROM expired
        LEFT JOIN answer_totals ON answer_totals.attempt_id = expired.attempt_id
        WHERE attempt.attempt_id = expired.attempt_id
          AND attempt.submitted_at IS NULL
        RETURNING attempt.attempt_id
    )
    SELECT COUNT(*) INTO finalized_count FROM updated_attempts;

    PERFORM set_config('app.quiz_server_grading', 'false', TRUE);

    RETURN COALESCE(finalized_count, 0);
END;
$$;

REVOKE ALL ON FUNCTION public.finalize_expired_quiz_attempts() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.finalize_expired_quiz_attempts() TO classoverflow_app;

COMMIT;
