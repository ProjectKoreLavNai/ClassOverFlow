CREATE OR REPLACE FUNCTION public.app_register_user(
    p_role text,
    p_full_name text,
    p_username text,
    p_email text,
    p_password_hash text,
    p_phone text
)
RETURNS TABLE (
    user_id integer,
    role varchar,
    full_name varchar,
    username varchar,
    email varchar,
    phone varchar
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    new_user_id integer;
    normalized_role text := upper(p_role);
BEGIN
    IF normalized_role IS NULL OR normalized_role NOT IN ('STUDENT', 'TEACHER')
        OR p_full_name IS NULL OR p_username IS NULL OR p_email IS NULL
        OR p_password_hash IS NULL OR (p_phone IS NOT NULL AND char_length(p_phone) > 20) THEN
        RAISE EXCEPTION 'Invalid registration data' USING ERRCODE = '22023';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtext('email:' || lower(p_email)));
    PERFORM pg_advisory_xact_lock(hashtext('username:' || lower(p_username)));
    IF EXISTS (
        SELECT 1 FROM public.students s
        WHERE lower(s.email) = lower(p_email) OR lower(s.username) = lower(p_username)
        UNION ALL
        SELECT 1 FROM public.teachers t
        WHERE lower(t.email) = lower(p_email) OR lower(t.username) = lower(p_username)
        UNION ALL
        SELECT 1 FROM public.admins a
        WHERE lower(a.email) = lower(p_email) OR lower(a.username) = lower(p_username)
    ) THEN
        RAISE EXCEPTION 'Email or username already exists' USING ERRCODE = '23505';
    END IF;

    INSERT INTO public.users (role) VALUES (normalized_role)
    RETURNING public.users.user_id INTO new_user_id;

    IF normalized_role = 'STUDENT' THEN
        INSERT INTO public.students (
            student_id, full_name, username, email, password_hash, phone, email_verified, is_verified
        ) VALUES (
            new_user_id, p_full_name, p_username, lower(p_email), p_password_hash, p_phone, false, false
        );
    ELSE
        INSERT INTO public.teachers (
            teacher_id, full_name, username, email, password_hash, phone, email_verified, is_verified
        ) VALUES (
            new_user_id, p_full_name, p_username, lower(p_email), p_password_hash, p_phone, false, false
        );
    END IF;

    RETURN QUERY
    SELECT new_user_id, normalized_role::varchar, p_full_name::varchar,
           p_username::varchar, lower(p_email)::varchar, p_phone::varchar;
END;
$$;

CREATE OR REPLACE FUNCTION public.app_email_is_verified(p_email text)
RETURNS boolean
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.students s
        WHERE lower(s.email) = lower(p_email) AND s.email_verified AND s.is_verified
        UNION ALL
        SELECT 1 FROM public.teachers t
        WHERE lower(t.email) = lower(p_email) AND t.email_verified AND t.is_verified
        UNION ALL
        SELECT 1 FROM public.admins a
        WHERE lower(a.email) = lower(p_email) AND a.email_verified AND a.is_verified
    );
$$;

CREATE OR REPLACE FUNCTION public.app_verify_email_otp(p_email text, p_code_digest text)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF NOT public.app_consume_email_challenge(p_email, 'registration', p_code_digest) THEN
        RETURN false;
    END IF;

    UPDATE public.students
    SET email_verified = true, is_verified = true
    WHERE lower(email) = lower(p_email);
    IF FOUND THEN
        RETURN true;
    END IF;

    UPDATE public.teachers
    SET email_verified = true, is_verified = true
    WHERE lower(email) = lower(p_email);
    IF FOUND THEN
        RETURN true;
    END IF;

    UPDATE public.admins
    SET email_verified = true, is_verified = true
    WHERE lower(email) = lower(p_email);
    RETURN FOUND;
END;
$$;

REVOKE ALL ON FUNCTION public.app_register_user(text, text, text, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.app_email_is_verified(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.app_verify_email_otp(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_register_user(text, text, text, text, text, text)
    TO classoverflow_app;
GRANT EXECUTE ON FUNCTION public.app_email_is_verified(text) TO classoverflow_app;
GRANT EXECUTE ON FUNCTION public.app_verify_email_otp(text, text) TO classoverflow_app;

DO $$
DECLARE
    application_role text;
BEGIN
    FOR application_role IN
        SELECT rolname FROM pg_catalog.pg_roles
        WHERE rolname IN ('anon', 'authenticated')
    LOOP
        EXECUTE format(
            'REVOKE ALL ON FUNCTION public.app_register_user(text, text, text, text, text, text) FROM %I',
            application_role
        );
        EXECUTE format(
            'REVOKE ALL ON FUNCTION public.app_email_is_verified(text) FROM %I',
            application_role
        );
        EXECUTE format(
            'REVOKE ALL ON FUNCTION public.app_verify_email_otp(text, text) FROM %I',
            application_role
        );
    END LOOP;
END;
$$;
