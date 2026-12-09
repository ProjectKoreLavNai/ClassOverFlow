BEGIN;

CREATE OR REPLACE FUNCTION public.app_issue_email_challenge(
    p_email text,
    p_purpose text,
    p_code_digest text
)
RETURNS TABLE (user_id integer, email text, full_name text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    target_user_id integer;
    target_email text;
    target_name text;
    target_verified boolean;
BEGIN
    IF p_purpose IS NULL
       OR p_purpose NOT IN ('registration', 'password_reset')
       OR p_code_digest IS NULL
       OR p_code_digest !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'Invalid email challenge' USING ERRCODE = '22023';
    END IF;

    SELECT profile.user_id, profile.email, profile.full_name, profile.email_verified
    INTO target_user_id, target_email, target_name, target_verified
    FROM (
        SELECT s.student_id AS user_id, s.email, s.full_name, s.email_verified
        FROM public.students s
        UNION ALL
        SELECT t.teacher_id, t.email, t.full_name, t.email_verified
        FROM public.teachers t
        UNION ALL
        SELECT a.admin_id, a.email, a.full_name, a.email_verified
        FROM public.admins a
    ) AS profile
    WHERE lower(profile.email) = lower(p_email);

    IF target_user_id IS NULL
       OR (p_purpose = 'registration' AND target_verified IS TRUE) THEN
        RETURN;
    END IF;

    INSERT INTO public.email_otp_challenges (
        user_id, purpose, code_digest, expires_at, attempts
    )
    VALUES (target_user_id, p_purpose, p_code_digest, now() + interval '5 minutes', 0)
    ON CONFLICT ON CONSTRAINT uq_email_otp_user_purpose DO UPDATE
    SET code_digest = EXCLUDED.code_digest,
        created_at = now(),
        expires_at = EXCLUDED.expires_at,
        attempts = 0;

    RETURN QUERY SELECT target_user_id, target_email, target_name;
END;
$$;

CREATE OR REPLACE FUNCTION public.app_reset_password(
    p_email text,
    p_code_digest text,
    p_password_hash text
) RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF p_email IS NULL OR p_password_hash IS NULL OR p_password_hash = '' THEN
        RETURN false;
    END IF;

    IF NOT public.app_consume_email_challenge(
        p_email,
        'password_reset',
        p_code_digest
    ) THEN
        RETURN false;
    END IF;

    UPDATE public.students
    SET password_hash = p_password_hash,
        email_verified = true,
        is_verified = true
    WHERE lower(email) = lower(p_email);
    IF FOUND THEN
        RETURN true;
    END IF;

    UPDATE public.teachers
    SET password_hash = p_password_hash,
        email_verified = true,
        is_verified = true
    WHERE lower(email) = lower(p_email);
    IF FOUND THEN
        RETURN true;
    END IF;

    UPDATE public.admins
    SET password_hash = p_password_hash,
        email_verified = true,
        is_verified = true
    WHERE lower(email) = lower(p_email);
    RETURN FOUND;
END;
$$;

REVOKE ALL ON FUNCTION public.app_issue_email_challenge(text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_issue_email_challenge(text, text, text)
    TO classoverflow_app;
REVOKE ALL ON FUNCTION public.app_reset_password(text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_reset_password(text, text, text)
    TO classoverflow_app;

COMMIT;
