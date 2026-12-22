BEGIN;

CREATE OR REPLACE FUNCTION public.file_storage_object_has_references(
    p_storage_bucket TEXT,
    p_storage_url TEXT,
    p_exclude_file_id INT DEFAULT NULL,
    p_exclude_announcement_id INT DEFAULT NULL
)
RETURNS BOOLEAN
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.files f
        WHERE COALESCE(f.storage_bucket, p_storage_bucket) = p_storage_bucket
          AND f.storage_url = p_storage_url
          AND (
              p_exclude_file_id IS NULL
              OR f.file_id <> p_exclude_file_id
          )
          AND (
              p_exclude_announcement_id IS NULL
              OR f.announcement_id IS DISTINCT FROM p_exclude_announcement_id
          )
    );
$$;

REVOKE ALL ON FUNCTION public.file_storage_object_has_references(TEXT, TEXT, INT, INT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.file_storage_object_has_references(TEXT, TEXT, INT, INT) TO classoverflow_app;

COMMIT;
