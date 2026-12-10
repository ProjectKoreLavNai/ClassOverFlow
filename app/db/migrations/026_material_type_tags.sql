BEGIN;

ALTER TABLE public.class_materials
    DROP CONSTRAINT IF EXISTS class_materials_material_type_check,
    DROP CONSTRAINT IF EXISTS chk_class_material_external_url;

UPDATE public.class_materials
SET material_type = CASE material_type
    WHEN 'LECTURE_NOTES' THEN 'LECTURE_SLIDES'
    WHEN 'READING' THEN 'BOOKS'
    WHEN 'DOCUMENT' THEN 'RESOURCES'
    WHEN 'EXTERNAL_LINK' THEN 'RESOURCES'
    ELSE material_type
END;

ALTER TABLE public.class_materials
    ALTER COLUMN material_type SET DEFAULT 'RESOURCES',
    ADD CONSTRAINT class_materials_material_type_check
        CHECK (material_type IN ('LECTURE_SLIDES', 'BOOKS', 'COURSE_OUTLINE', 'RESOURCES')),
    ADD CONSTRAINT chk_class_material_external_url CHECK (
        (
            material_type = 'RESOURCES'
            AND (
                external_url IS NULL
                OR (
                    char_length(external_url) <= 2048
                    AND external_url ~ '^https?://[^[:space:]]+$'
                )
            )
        )
        OR
        (material_type <> 'RESOURCES' AND external_url IS NULL)
    );

COMMIT;
