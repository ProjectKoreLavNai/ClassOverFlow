BEGIN;

CREATE OR REPLACE FUNCTION public.app_email_address_is_verified(p_email text)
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

REVOKE ALL ON FUNCTION public.app_email_address_is_verified(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_email_address_is_verified(text) TO classoverflow_app;

COMMIT;
