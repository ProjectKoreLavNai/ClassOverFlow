ALTER TABLE public.students
    ADD COLUMN IF NOT EXISTS email_verified boolean NOT NULL DEFAULT true;
ALTER TABLE public.teachers
    ADD COLUMN IF NOT EXISTS email_verified boolean NOT NULL DEFAULT true;
ALTER TABLE public.admins
    ADD COLUMN IF NOT EXISTS email_verified boolean NOT NULL DEFAULT true;

CREATE TABLE IF NOT EXISTS public.email_otp_challenges (
    challenge_id bigserial PRIMARY KEY,
    user_id integer NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    purpose text NOT NULL CHECK (purpose IN ('registration', 'password_reset')),
    code_digest varchar(64) NOT NULL CHECK (code_digest ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
    CONSTRAINT uq_email_otp_user_purpose UNIQUE (user_id, purpose)
);

ALTER TABLE public.email_otp_challenges ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.email_otp_challenges FROM PUBLIC, classoverflow_app;

CREATE OR REPLACE FUNCTION public.app_valid_email_domains(p_domains text[])
RETURNS boolean
LANGUAGE sql
IMMUTABLE
SET search_path = pg_catalog
AS $$
    SELECT cardinality(p_domains) <= 10
       AND NOT EXISTS (
           SELECT 1
           FROM unnest(p_domains) AS d(email_domain)
           WHERE email_domain IS NULL
              OR char_length(email_domain) > 253
              OR email_domain !~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$'
       )
       AND cardinality(p_domains) = (
           SELECT count(DISTINCT email_domain)
           FROM unnest(p_domains) AS d(email_domain)
       );
$$;

ALTER TABLE public.courses
    ADD COLUMN IF NOT EXISTS email_domain_restriction_enabled boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS allowed_email_domains text[] NOT NULL DEFAULT '{}';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_constraint
        WHERE conrelid = 'public.courses'::regclass
          AND conname = 'courses_valid_email_domains'
    ) THEN
        ALTER TABLE public.courses
            ADD CONSTRAINT courses_valid_email_domains
            CHECK (
                public.app_valid_email_domains(allowed_email_domains)
                AND (NOT email_domain_restriction_enabled OR cardinality(allowed_email_domains) > 0)
            );
    END IF;
END;
$$;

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
            student_id, full_name, username, email, password_hash, phone, email_verified
        ) VALUES (
            new_user_id, p_full_name, p_username, lower(p_email), p_password_hash, p_phone, false
        );
    ELSE
        INSERT INTO public.teachers (
            teacher_id, full_name, username, email, password_hash, phone, email_verified
        ) VALUES (
            new_user_id, p_full_name, p_username, lower(p_email), p_password_hash, p_phone, false
        );
    END IF;

    RETURN QUERY SELECT * FROM public.app_get_user_profile(new_user_id);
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
        WHERE lower(s.email) = lower(p_email) AND s.email_verified
        UNION ALL
        SELECT 1 FROM public.teachers t
        WHERE lower(t.email) = lower(p_email) AND t.email_verified
        UNION ALL
        SELECT 1 FROM public.admins a
        WHERE lower(a.email) = lower(p_email) AND a.email_verified
    );
$$;

CREATE OR REPLACE FUNCTION public.app_email_verification_for_user(p_user_id integer)
RETURNS TABLE (email text, email_verified boolean)
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT s.email::text, s.email_verified
    FROM public.students s
    WHERE s.student_id = p_user_id AND p_user_id = public.current_app_user_id()
    UNION ALL
    SELECT t.email::text, t.email_verified
    FROM public.teachers t
    WHERE t.teacher_id = p_user_id AND p_user_id = public.current_app_user_id()
    UNION ALL
    SELECT a.email::text, a.email_verified
    FROM public.admins a
    WHERE a.admin_id = p_user_id AND p_user_id = public.current_app_user_id();
$$;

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
       OR (p_purpose = 'registration' AND target_verified IS TRUE)
       OR (p_purpose = 'password_reset' AND target_verified IS NOT TRUE) THEN
        RETURN;
    END IF;

    INSERT INTO public.email_otp_challenges (user_id, purpose, code_digest, expires_at, attempts)
    VALUES (target_user_id, p_purpose, p_code_digest, now() + interval '5 minutes', 0)
    ON CONFLICT (user_id, purpose) DO UPDATE
    SET code_digest = EXCLUDED.code_digest,
        created_at = now(),
        expires_at = EXCLUDED.expires_at,
        attempts = 0;

    RETURN QUERY SELECT target_user_id, target_email, target_name;
END;
$$;

CREATE OR REPLACE FUNCTION public.app_consume_email_challenge(
    p_email text,
    p_purpose text,
    p_code_digest text
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    target_user_id integer;
    target_challenge_id bigint;
    expected_digest text;
    attempt_count integer;
    challenge_expiry timestamptz;
BEGIN
    IF p_email IS NULL
       OR p_purpose IS NULL
       OR p_purpose NOT IN ('registration', 'password_reset')
       OR p_code_digest IS NULL
       OR p_code_digest !~ '^[0-9a-f]{64}$' THEN
        RETURN false;
    END IF;

    SELECT profile.user_id INTO target_user_id
    FROM (
        SELECT s.student_id AS user_id, s.email FROM public.students s
        UNION ALL SELECT t.teacher_id, t.email FROM public.teachers t
        UNION ALL SELECT a.admin_id, a.email FROM public.admins a
    ) AS profile
    WHERE lower(profile.email) = lower(p_email);
    IF target_user_id IS NULL THEN
        RETURN false;
    END IF;

    SELECT c.challenge_id, c.code_digest, c.attempts, c.expires_at
    INTO target_challenge_id, expected_digest, attempt_count, challenge_expiry
    FROM public.email_otp_challenges c
    WHERE c.user_id = target_user_id AND c.purpose = p_purpose
    FOR UPDATE;
    IF target_challenge_id IS NULL OR challenge_expiry <= now() OR attempt_count >= 5 THEN
        RETURN false;
    END IF;

    UPDATE public.email_otp_challenges
    SET attempts = attempts + 1
    WHERE challenge_id = target_challenge_id;

    IF expected_digest <> p_code_digest THEN
        RETURN false;
    END IF;

    DELETE FROM public.email_otp_challenges WHERE challenge_id = target_challenge_id;
    RETURN true;
END;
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
    UPDATE public.students SET email_verified = true WHERE lower(email) = lower(p_email);
    IF NOT FOUND THEN
        UPDATE public.teachers SET email_verified = true WHERE lower(email) = lower(p_email);
        IF NOT FOUND THEN
            UPDATE public.admins SET email_verified = true WHERE lower(email) = lower(p_email);
            IF NOT FOUND THEN
                RETURN false;
            END IF;
        END IF;
    END IF;
    RETURN true;
END;
$$;

REVOKE ALL ON FUNCTION public.app_valid_email_domains(text[]) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.app_email_is_verified(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.app_email_verification_for_user(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.app_issue_email_challenge(text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.app_consume_email_challenge(text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.app_verify_email_otp(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_email_is_verified(text) TO classoverflow_app;
GRANT EXECUTE ON FUNCTION public.app_email_verification_for_user(integer) TO classoverflow_app;
GRANT EXECUTE ON FUNCTION public.app_valid_email_domains(text[]) TO classoverflow_app;
GRANT EXECUTE ON FUNCTION public.app_issue_email_challenge(text, text, text) TO classoverflow_app;
GRANT EXECUTE ON FUNCTION public.app_consume_email_challenge(text, text, text) TO classoverflow_app;
GRANT EXECUTE ON FUNCTION public.app_verify_email_otp(text, text) TO classoverflow_app;
REVOKE ALL ON FUNCTION public.app_register_user(text, text, text, text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_register_user(text, text, text, text, text, text) TO classoverflow_app;

DO $$
DECLARE
    application_role text;
    function_signature text;
    privileged_functions text[] := ARRAY[
        'public.app_register_user(text,text,text,text,text,text)',
        'public.app_email_is_verified(text)',
        'public.app_email_verification_for_user(integer)',
        'public.app_issue_email_challenge(text,text,text)',
        'public.app_consume_email_challenge(text,text,text)',
        'public.app_verify_email_otp(text,text)'
    ];
BEGIN
    FOR application_role IN
        SELECT rolname FROM pg_catalog.pg_roles
        WHERE rolname IN ('anon', 'authenticated')
    LOOP
        FOREACH function_signature IN ARRAY privileged_functions
        LOOP
            EXECUTE format(
                'REVOKE ALL ON FUNCTION %s FROM %I',
                function_signature,
                application_role
            );
        END LOOP;
    END LOOP;
END;
$$;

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
            student_id, full_name, username, email, password_hash, phone, email_verified
        ) VALUES (
            new_user_id, p_full_name, p_username, lower(p_email), p_password_hash, p_phone, false
        );
    ELSE
        INSERT INTO public.teachers (
            teacher_id, full_name, username, email, password_hash, phone, email_verified
        ) VALUES (
            new_user_id, p_full_name, p_username, lower(p_email), p_password_hash, p_phone, false
        );
    END IF;

    RETURN QUERY
    SELECT new_user_id, normalized_role::varchar, p_full_name::varchar,
           p_username::varchar, lower(p_email)::varchar, p_phone::varchar;
END;
$$;

REVOKE ALL ON FUNCTION public.app_register_user(text, text, text, text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_register_user(text, text, text, text, text, text)
    TO classoverflow_app;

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
    END LOOP;
END;
$$;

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
       OR (p_purpose = 'registration' AND target_verified IS TRUE)
       OR (p_purpose = 'password_reset' AND target_verified IS NOT TRUE) THEN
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

REVOKE ALL ON FUNCTION public.app_issue_email_challenge(text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_issue_email_challenge(text, text, text)
    TO classoverflow_app;

DO $$
DECLARE
    application_role text;
BEGIN
    FOR application_role IN
        SELECT rolname FROM pg_catalog.pg_roles
        WHERE rolname IN ('anon', 'authenticated')
    LOOP
        EXECUTE format(
            'REVOKE ALL ON FUNCTION public.app_issue_email_challenge(text, text, text) FROM %I',
            application_role
        );
    END LOOP;
END;
$$;




