import asyncio
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.class_material import MaterialCreate, MaterialUpdate
from app.services.class_material_service import ClassMaterialService


MIGRATION_PATH = (
    Path(__file__).parents[1] / "app" / "db" / "migrations" / "025_classwork_materials.sql"
)


def test_material_schema_rejects_protected_and_inconsistent_fields():
    with pytest.raises(ValidationError):
        MaterialCreate(
            title="Notes",
            material_type="RESOURCES",
            course_id=999,
            posted_by=999,
            status="PUBLISHED",
        )
    with pytest.raises(ValidationError):
        MaterialCreate(
            title="Slides",
            material_type="LECTURE_SLIDES",
            external_url="https://example.test",
        )
    resource = MaterialCreate(
        title="Resource",
        material_type="RESOURCES",
        external_url="https://example.test",
    )
    assert resource.external_url == "https://example.test"
    with pytest.raises(ValidationError):
        MaterialUpdate(status="PUBLISHED")


def test_migration_uses_existing_tables_and_minimal_lifecycle_columns():
    migration = MIGRATION_PATH.read_text(encoding="utf-8")

    assert "CREATE TABLE" not in migration.upper()
    assert "ADD COLUMN IF NOT EXISTS status" in migration
    assert "ADD COLUMN IF NOT EXISTS published_at" in migration
    assert "ADD COLUMN IF NOT EXISTS external_url" in migration
    assert "ALTER TABLE public.announcements" in migration
    assert "ADD COLUMN IF NOT EXISTS material_id" in migration
    assert "ON DELETE RESTRICT" in migration
    assert "uq_announcements_material_id" in migration
    assert "ON CONFLICT (material_id) WHERE material_id IS NOT NULL" in (
        Path(__file__).parents[1]
        / "app"
        / "repositories"
        / "class_material_repository.py"
    ).read_text(encoding="utf-8")


def test_announcement_repository_includes_material_file_metadata():
    repository = (
        Path(__file__).parents[1]
        / "app"
        / "repositories"
        / "announcement_repository.py"
    ).read_text(encoding="utf-8")

    assert "m.title AS material_title" in repository
    assert "jsonb_build_object" in repository
    assert "f.category = 'Class_material'" in repository


def test_material_file_url_separates_inline_preview_from_download():
    service = (
        Path(__file__).parents[1]
        / "app"
        / "services"
        / "class_material_service.py"
    ).read_text(encoding="utf-8")
    route = (
        Path(__file__).parents[1]
        / "app"
        / "api"
        / "v1"
        / "routes"
        / "class_materials.py"
    ).read_text(encoding="utf-8")

    assert "download_name=file_row[\"file_name\"] if download else None" in service
    assert "download: bool = False" in route


def test_material_file_download_uses_authorized_backend_blob_response():
    route = (
        Path(__file__).parents[1]
        / "app"
        / "api"
        / "v1"
        / "routes"
        / "class_materials.py"
    ).read_text(encoding="utf-8")
    service = (
        Path(__file__).parents[1]
        / "app"
        / "services"
        / "class_material_service.py"
    ).read_text(encoding="utf-8")

    assert "@material_router.get(\"/{material_id}/files/{file_id}/download\")" in route
    assert "SupabaseStorage.download_object" in service
    assert "Stored file size does not match" in service


def test_material_type_migration_preserves_existing_rows():
    migration = (
        Path(__file__).parents[1]
        / "app"
        / "db"
        / "migrations"
        / "026_material_type_tags.sql"
    ).read_text(encoding="utf-8")

    assert "WHEN 'LECTURE_NOTES' THEN 'LECTURE_SLIDES'" in migration
    assert "WHEN 'READING' THEN 'BOOKS'" in migration
    assert "WHEN 'DOCUMENT' THEN 'RESOURCES'" in migration
    assert "WHEN 'EXTERNAL_LINK' THEN 'RESOURCES'" in migration
    assert "CHECK (material_type IN ('LECTURE_SLIDES', 'BOOKS', 'COURSE_OUTLINE', 'RESOURCES'))" in migration


def test_migration_enforces_topic_course_and_publication_link_integrity():
    migration = MIGRATION_PATH.read_text(encoding="utf-8")

    assert "t.topic_id = NEW.topic_id" in migration
    assert "t.course_id = NEW.course_id" in migration
    assert "m.course_id = NEW.course_id" in migration
    assert "m.posted_by = NEW.posted_by" in migration
    assert "m.status = 'PUBLISHED'" in migration
    assert "A published material Stream reference cannot be deleted" in migration
    assert "Published materials cannot revert to draft" in migration


def test_migration_isolates_drafts_and_material_files_with_rls():
    migration = MIGRATION_PATH.read_text(encoding="utf-8")

    assert "status = 'PUBLISHED'" in migration
    assert "public.app_current_user_enrolled_in_course(course_id)" in migration
    assert "m.status = 'PUBLISHED'" in migration
    assert "category = 'Class_material'" in migration
    assert "m.posted_by = public.current_app_user_id()" in migration
    assert "ALTER TABLE public.class_materials FORCE ROW LEVEL SECURITY" in migration
    assert "ALTER TABLE public.files FORCE ROW LEVEL SECURITY" in migration
    assert "ALTER TABLE public.announcements FORCE ROW LEVEL SECURITY" in migration
    assert "ALTER ROLE classoverflow_app NOBYPASSRLS" in migration


def test_migration_does_not_weaken_existing_file_access():
    migration = MIGRATION_PATH.read_text(encoding="utf-8")

    assert "category <> 'Class_material'" in migration
    assert "category IN ('Assignment_attachment', 'Announcement_attachment')" in migration
    assert "category = 'Assignment_submission'" in migration
    assert "AND public.app_course_is_active(course_id)" in migration


def test_publish_is_row_locked_and_announcement_creation_is_race_safe():
    repository_source = (
        Path(__file__).parents[1]
        / "app"
        / "repositories"
        / "class_material_repository.py"
    ).read_text(encoding="utf-8")

    assert 'locking = " FOR UPDATE OF m"' in repository_source
    assert "WHERE material_id = :material_id AND status = 'DRAFT'" in repository_source
    assert "ON CONFLICT (material_id) WHERE material_id IS NOT NULL DO NOTHING" in repository_source


def test_runtime_database_guard_has_explicit_bypass_opt_in():
    database_source = (
        Path(__file__).parents[1] / "app" / "db" / "database.py"
    ).read_text(encoding="utf-8")

    assert "if not settings.allow_bypassrls_database:" in database_source
    assert 'current_user != "classoverflow_app"' in database_source
    assert "bypasses_rls" in database_source
    assert "postgres/BYPASSRLS connections are forbidden" in database_source


def test_cross_course_material_idor_is_not_disclosed(monkeypatch):
    class MissingRepository:
        def __init__(self, session):
            self.session = session

        async def get_by_id(self, material_id, *, for_update=False):
            return None

    monkeypatch.setattr(
        "app.services.class_material_service.ClassMaterialRepository",
        MissingRepository,
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.get_material(
                999,
                {"role": "student", "user_id": 10},
                object(),
            )
        )

    assert error.value.status_code == 404


def test_published_material_cannot_be_discarded(monkeypatch):
    class PublishedRepository:
        def __init__(self, session):
            self.session = session

        async def get_by_id(self, material_id, *, for_update=False):
            return {
                "material_id": material_id,
                "course_id": 2,
                "status": "PUBLISHED",
            }

    async def require_owner(course_id, user, session):
        return {"course_id": course_id, "teacher_id": user["user_id"], "is_active": True}

    monkeypatch.setattr(
        "app.services.class_material_service.ClassMaterialRepository",
        PublishedRepository,
    )
    monkeypatch.setattr(
        ClassMaterialService,
        "_require_course_teacher",
        staticmethod(require_owner),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.discard_draft(
                10,
                {"role": "teacher", "user_id": 1},
                object(),
            )
        )

    assert error.value.status_code == 409


def test_student_cannot_use_teacher_mutation_operations(monkeypatch):
    class MaterialRepository:
        def __init__(self, session):
            self.session = session

        async def get_by_id(self, material_id, *, for_update=False):
            return {
                "material_id": material_id,
                "course_id": 2,
                "status": "DRAFT",
            }

    async def reject_teacher(*args, **kwargs):
        raise HTTPException(status_code=403, detail="Teacher access required")

    monkeypatch.setattr(
        ClassMaterialService,
        "_require_course_teacher",
        staticmethod(reject_teacher),
    )
    monkeypatch.setattr(
        "app.services.class_material_service.ClassMaterialRepository",
        MaterialRepository,
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.update_material(
                10,
                MaterialUpdate(title="Changed"),
                {"role": "student", "user_id": 10},
                object(),
            )
        )

    assert error.value.status_code == 403
