#run: PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/Class_material_and_file_storage/test_class_material_service_cases.py
import asyncio
import io
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, UploadFile
from pydantic import ValidationError

from app.schemas.class_material import MaterialCreate, MaterialUpdate
from app.services.assignment_service import AssignmentService
from app.services.class_material_service import ClassMaterialService
from app.services.course_service import CourseService
from app.services.supabase_storage import SupabaseStorage


class FakeSession:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1

    async def execute(self, *args, **kwargs):
        return SimpleNamespace(
            mappings=lambda: SimpleNamespace(
                one=lambda: {
                    "announcement_id": 1,
                    "course_id": 1,
                    "posted_by": 1,
                    "title": "New material: Notes",
                    "content": "Notes was added to Classwork.",
                    "created_at": None,
                }
            )
        )


TEACHER = {"role": "teacher", "user_id": 1, "email": "teacher@example.edu"}
STUDENT = {"role": "student", "user_id": 10, "email": "student@example.edu"}
OTHER_TEACHER = {"role": "teacher", "user_id": 2, "email": "other@example.edu"}
ADMIN = {"role": "admin", "user_id": 99, "email": "admin@example.edu"}


def upload_file(name="notes.pdf", content=b"pdf"):
    return UploadFile(file=io.BytesIO(content), filename=name)


def material(material_id=10, course_id=1, status="DRAFT", **values):
    item = {
        "material_id": material_id,
        "course_id": course_id,
        "topic_id": None,
        "posted_by": 1,
        "title": "Notes",
        "description": "Lecture notes",
        "material_type": "LECTURE_SLIDES",
        "external_url": None,
        "status": status,
        "published_at": None,
        "created_at": None,
        "edited_at": None,
        "topic_name": None,
        "author_email": "teacher@example.edu",
    }
    item.update(values)
    return item


def test_cm01_material_create_payload_validation():
    valid = MaterialCreate(
        title="  Notes  ",
        description="Lecture",
        topic_id=1,
        material_type="RESOURCES",
        external_url="https://example.test/notes",
    )
    assert valid.title == "Notes"
    assert valid.external_url == "https://example.test/notes"

    invalid_payloads = (
        {},
        {"title": "", "material_type": "LECTURE_SLIDES"},
        {"title": "   ", "material_type": "LECTURE_SLIDES"},
        {"title": "x" * 201, "material_type": "LECTURE_SLIDES"},
        {"title": "Notes", "description": "x" * 20001, "material_type": "LECTURE_SLIDES"},
        {"title": "Notes", "topic_id": 0, "material_type": "LECTURE_SLIDES"},
        {"title": "Notes", "material_type": "INVALID"},
        {"title": "Notes", "material_type": "LECTURE_SLIDES", "unexpected": True},
        {"title": "Notes", "material_type": "LECTURE_SLIDES", "external_url": "ftp://example.test"},
        {"title": "Notes", "material_type": "LECTURE_SLIDES", "external_url": "https://example.test"},
    )
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            MaterialCreate(**payload)


def test_cm02_material_update_payload_validation():
    assert MaterialUpdate(title=" Updated ").title == "Updated"
    assert MaterialUpdate(description="Details").description == "Details"
    assert MaterialUpdate(material_type="RESOURCES", external_url="https://example.test").external_url

    invalid_payloads = (
        {"title": None},
        {"material_type": None},
        {"title": ""},
        {"topic_id": 0},
        {"external_url": "not-a-url"},
        {"unexpected": True},
        {"material_type": "LECTURE_SLIDES", "external_url": "https://example.test"},
    )
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            MaterialUpdate(**payload)


def test_cm03_database_unavailable_rejects_operations():
    operations = (
        lambda: ClassMaterialService.list_materials(1, TEACHER, None),
        lambda: ClassMaterialService.create_material(1, MaterialCreate(title="Notes", material_type="LECTURE_SLIDES"), TEACHER, None),
        lambda: ClassMaterialService.get_material(10, TEACHER, None),
        lambda: ClassMaterialService.update_material(10, MaterialUpdate(title="Updated"), TEACHER, None),
        lambda: ClassMaterialService.publish_material(10, TEACHER, None),
        lambda: ClassMaterialService.discard_draft(10, TEACHER, None),
    )
    for operation in operations:
        with pytest.raises(HTTPException) as error:
            asyncio.run(operation())
        assert error.value.status_code == 503


def test_cm04_course_owner_creates_draft_material(monkeypatch):
    session = FakeSession()

    class Repository:
        def __init__(self, session):
            pass

        async def create(self, **values):
            return material(posted_by=values["posted_by"], title=values["title"], description=values["description"], topic_id=values["topic_id"], material_type=values["material_type"], external_url=values["external_url"])

    async def owner(course_id, user, session, require_active=True):
        return {"course_id": course_id, "teacher_id": 1, "is_active": True}

    async def topic_ok(course_id, topic_id, session):
        return None

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(owner))
    monkeypatch.setattr(ClassMaterialService, "_require_topic", staticmethod(topic_ok))

    result = asyncio.run(
        ClassMaterialService.create_material(
            1,
            MaterialCreate(title="Notes", description="Lecture", topic_id=3, material_type="LECTURE_SLIDES"),
            TEACHER,
            session,
        )
    )
    assert result["course_id"] == 1
    assert result["posted_by"] == 1
    assert result["title"] == "Notes"
    assert result["topic_id"] == 3
    assert result["status"] == "DRAFT"
    assert session.commits == 1


def test_cm05_unauthorized_users_cannot_create_material(monkeypatch):
    session = FakeSession()

    async def reject_owner(course_id, user, session, require_active=True):
        raise HTTPException(status_code=403, detail="Course owner access required")

    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(reject_owner))

    for denied_user in (STUDENT, OTHER_TEACHER, ADMIN):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                ClassMaterialService.create_material(
                    1,
                    MaterialCreate(title="Denied", material_type="LECTURE_SLIDES"),
                    denied_user,
                    session,
                )
            )
        assert error.value.status_code == 403
    assert session.commits == 0


def test_cm06_archived_course_and_invalid_topic_are_rejected(monkeypatch):
    session = FakeSession()

    async def reject_archived(course_id, user, session, require_active=True):
        raise HTTPException(status_code=409, detail="Archived course")

    async def reject_topic(course_id, topic_id, session):
        raise HTTPException(status_code=422, detail="topic_id must belong to the course")

    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(reject_archived))
    with pytest.raises(HTTPException) as archived_error:
        asyncio.run(
            ClassMaterialService.create_material(
                1,
                MaterialCreate(title="Notes", material_type="LECTURE_SLIDES"),
                TEACHER,
                session,
            )
        )
    assert archived_error.value.status_code == 409

    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(
        lambda course_id, user, session, require_active=True: asyncio.sleep(0, result={
            "course_id": course_id,
            "teacher_id": 1,
        })
    ))
    monkeypatch.setattr(ClassMaterialService, "_require_topic", staticmethod(reject_topic))
    with pytest.raises(HTTPException) as topic_error:
        asyncio.run(
            ClassMaterialService.create_material(
                1,
                MaterialCreate(title="Notes", topic_id=999, material_type="LECTURE_SLIDES"),
                TEACHER,
                session,
            )
        )
    assert topic_error.value.status_code == 422


def test_cm07_listing_requires_course_access(monkeypatch):
    session = FakeSession()

    class Repository:
        def __init__(self, session):
            pass

        async def list_for_course(self, course_id):
            return [material(course_id=course_id, status="PUBLISHED"), material(11, course_id)]

        async def list_files_by_material(self, material_ids):
            return {}

    async def allow_access(course_id, user, session):
        if user["role"] == "admin" or user["user_id"] == 11:
            raise HTTPException(status_code=403)

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(CourseService, "require_course_access", staticmethod(allow_access))

    assert len(asyncio.run(ClassMaterialService.list_materials(1, TEACHER, session))) == 2
    assert len(asyncio.run(ClassMaterialService.list_materials(1, STUDENT, session))) == 1
    for denied in ({"role": "student", "user_id": 11}, ADMIN):
        with pytest.raises(HTTPException) as error:
            asyncio.run(ClassMaterialService.list_materials(1, denied, session))
        assert error.value.status_code == 403


def test_cm08_retrieve_material_and_files(monkeypatch):
    session = FakeSession()

    class Repository:
        def __init__(self, session):
            pass

        async def get_by_id(self, material_id):
            return material(material_id, status="PUBLISHED") if material_id == 10 else None

        async def list_files(self, material_id):
            return [{"file_id": 1, "file_name": "notes.pdf"}]

    async def allow_access(course_id, user, session):
        return {"course_id": course_id}

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(CourseService, "require_course_access", staticmethod(allow_access))

    result = asyncio.run(ClassMaterialService.get_material(10, STUDENT, session))
    assert result["files"] == [{"file_id": 1, "file_name": "notes.pdf"}]
    with pytest.raises(HTTPException) as error:
        asyncio.run(ClassMaterialService.get_material(999, STUDENT, session))
    assert error.value.status_code == 404


def test_cm08b_draft_visibility_is_published_only_for_students_and_creator_only_for_teachers(monkeypatch):
    session = FakeSession()

    class Repository:
        def __init__(self, session):
            pass

        async def get_by_id(self, material_id, for_update=False):
            if material_id == 10:
                return material(status="DRAFT", posted_by=1)
            if material_id == 11:
                return material(status="PUBLISHED", posted_by=1)
            return None

        async def list_files(self, material_id):
            return []

    async def allow_access(course_id, user, session):
        return {"course_id": course_id}

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(CourseService, "require_course_access", staticmethod(allow_access))

    for user in (STUDENT, OTHER_TEACHER):
        with pytest.raises(HTTPException) as error:
            asyncio.run(ClassMaterialService.get_material(10, user, session))
        assert error.value.status_code == 404

    owner_result = asyncio.run(ClassMaterialService.get_material(10, TEACHER, session))
    assert owner_result["status"] == "DRAFT"

    published_result = asyncio.run(ClassMaterialService.get_material(11, STUDENT, session))
    assert published_result["status"] == "PUBLISHED"


def test_cm09_owner_updates_material_and_preserves_omitted_fields(monkeypatch):
    session = FakeSession()
    original = material(title="Original", description="Keep")

    class Repository:
        def __init__(self, session):
            pass

        async def get_by_id(self, material_id, for_update=False):
            return original if material_id == 10 else None

        async def update(self, material_id, values):
            original.update(values)
            return original

        async def update_published_announcement(self, material_id, title, content):
            pass

    async def owner(course_id, user, session, require_active=True):
        return {"course_id": course_id, "teacher_id": 1}

    async def topic_ok(course_id, topic_id, session):
        return None

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(owner))
    monkeypatch.setattr(ClassMaterialService, "_require_topic", staticmethod(topic_ok))

    updated = asyncio.run(
        ClassMaterialService.update_material(10, MaterialUpdate(title="Updated"), TEACHER, session)
    )
    assert updated["title"] == "Updated"
    assert updated["description"] == "Keep"
    with pytest.raises(HTTPException) as error:
        asyncio.run(ClassMaterialService.update_material(999, MaterialUpdate(title="Missing"), TEACHER, session))
    assert error.value.status_code == 404


def test_cm10_update_rejects_unauthorized_and_inconsistent_requests(monkeypatch):
    session = FakeSession()

    class Repository:
        def __init__(self, session):
            pass

        async def get_by_id(self, material_id, for_update=False):
            return material() if material_id == 10 else None

    async def reject_owner(course_id, user, session, require_active=True):
        raise HTTPException(status_code=403)

    async def reject_topic(course_id, topic_id, session):
        raise HTTPException(status_code=422)

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(reject_owner))

    for denied in (STUDENT, OTHER_TEACHER, ADMIN):
        with pytest.raises(HTTPException) as error:
            asyncio.run(ClassMaterialService.update_material(10, MaterialUpdate(title="Denied"), denied, session))
        assert error.value.status_code == 403

    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(
        lambda course_id, user, session, require_active=True: asyncio.sleep(0, result={"teacher_id": 1})
    ))
    monkeypatch.setattr(ClassMaterialService, "_require_topic", staticmethod(reject_topic))
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.update_material(
                10,
                MaterialUpdate(topic_id=999),
                TEACHER,
                session,
            )
        )
    assert error.value.status_code == 422


def test_cm11_publish_creates_one_announcement_and_is_idempotent(monkeypatch):
    session = FakeSession()
    draft = material(status="DRAFT")
    published = material(status="PUBLISHED")

    class Repository:
        def __init__(self, session):
            self.session = session

        async def get_by_id(self, material_id, for_update=False):
            return draft if draft["status"] == "DRAFT" else published

        async def publish(self, material_id, title, content):
            draft["status"] = "PUBLISHED"
            return published, True

        async def list_files(self, material_id):
            return []

    async def owner(course_id, user, session, require_active=True):
        return {"course_id": course_id, "teacher_id": 1}

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(owner))
    monkeypatch.setattr("app.core.background.spawn_background", lambda coroutine: coroutine.close())

    first = asyncio.run(ClassMaterialService.publish_material(10, TEACHER, session))
    assert first["status"] == "PUBLISHED"
    assert session.commits == 1
    assert asyncio.run(ClassMaterialService.publish_material(10, TEACHER, session))["status"] == "PUBLISHED"


def test_cm12_published_material_update_updates_linked_announcement(monkeypatch):
    session = FakeSession()
    published = material(status="PUBLISHED", title="Original")
    calls = []

    class Repository:
        def __init__(self, session):
            pass

        async def get_by_id(self, material_id, for_update=False):
            return published

        async def update(self, material_id, values):
            published.update(values)
            return published

        async def update_published_announcement(self, material_id, title, content):
            calls.append((material_id, title, content))

    async def owner(course_id, user, session, require_active=True):
        return {"course_id": course_id, "teacher_id": 1}

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(owner))
    asyncio.run(ClassMaterialService.update_material(10, MaterialUpdate(title="Changed"), TEACHER, session))
    assert calls == [(10, "New material: Changed", "Changed was added to Classwork. Open it to view the material.")]


def test_cm13_discard_only_draft_material(monkeypatch):
    session = FakeSession()

    class Repository:
        def __init__(self, session):
            pass

        async def get_by_id(self, material_id, for_update=False):
            return material(status="DRAFT")

        async def list_files(self, material_id):
            return []

        async def delete_draft(self, material_id):
            return True

    async def owner(course_id, user, session, require_active=True):
        return {"course_id": course_id, "teacher_id": 1}

    async def no_delete(bucket, object_key):
        return None

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(owner))
    monkeypatch.setattr(SupabaseStorage, "delete_object", staticmethod(no_delete))
    asyncio.run(ClassMaterialService.discard_draft(10, TEACHER, session))

    class PublishedRepository(Repository):
        async def get_by_id(self, material_id, for_update=False):
            return material(status="PUBLISHED")

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", PublishedRepository)
    with pytest.raises(HTTPException) as error:
        asyncio.run(ClassMaterialService.discard_draft(10, TEACHER, session))
    assert error.value.status_code == 409


def test_cm14_upload_files_with_course_owner(monkeypatch):
    session = FakeSession()
    inserted = []

    class Repository:
        def __init__(self, session):
            pass

        async def get_by_id(self, material_id, for_update=False):
            return material()

        async def list_files(self, material_id):
            return []

        async def insert_file(self, **values):
            row = {"file_id": 1, **values}
            inserted.append(row)
            return row

    async def owner(course_id, user, session, require_active=True):
        return {"course_id": course_id, "teacher_id": 1}

    async def validate(files, existing_count=0, existing_size=0):
        return [{
            "file_name": "notes.pdf",
            "mime_type": "application/pdf",
            "file_size": 100,
            "content": b"pdf",
        }]

    async def upload(bucket, key, content, mime_type):
        return None

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(owner))
    monkeypatch.setattr(AssignmentService, "validate_assignment_uploads", staticmethod(validate))
    monkeypatch.setattr(SupabaseStorage, "upload_object", staticmethod(upload))

    file = upload_file()
    result = asyncio.run(ClassMaterialService.upload_files(10, [file], TEACHER, session))
    assert result[0]["file_name"] == "notes.pdf"
    assert result[0]["mime_type"] == "application/pdf"
    assert session.commits == 1


def test_cm15_file_count_and_size_limits(monkeypatch):
    session = FakeSession()

    class Repository:
        def __init__(self, session):
            pass

        async def get_by_id(self, material_id, for_update=False):
            return material()

        async def list_files(self, material_id):
            return [{"file_size": 1}] * 10

    async def owner(course_id, user, session, require_active=True):
        return {"course_id": course_id, "teacher_id": 1}

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(owner))

    with pytest.raises(HTTPException) as empty_error:
        asyncio.run(ClassMaterialService.upload_files(10, [], TEACHER, session))
    assert empty_error.value.status_code == 422

    file = upload_file()
    with pytest.raises(HTTPException) as count_error:
        asyncio.run(ClassMaterialService.upload_files(10, [file], TEACHER, session))
    assert count_error.value.status_code == 413

    class SmallLimitRepository:
        def __init__(self, session):
            pass

        async def get_by_id(self, material_id, for_update=False):
            return material()

        async def list_files(self, material_id):
            return [{"file_size": 8 * 1024 * 1024}]

    async def reject_size(files, existing_count=0, existing_size=0):
        raise HTTPException(status_code=413, detail="A material exceeds the configured file or total size limit")

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", SmallLimitRepository)
    monkeypatch.setattr(AssignmentService, "validate_assignment_uploads", staticmethod(reject_size))
    with pytest.raises(HTTPException) as size_error:
        asyncio.run(ClassMaterialService.upload_files(10, [upload_file()], TEACHER, session))
    assert size_error.value.status_code == 413


def test_cm16_failed_upload_or_insert_cleans_staged_objects(monkeypatch):
    session = FakeSession()

    class Repository:
        def __init__(self, session):
            pass

        async def get_by_id(self, material_id, for_update=False):
            return material()

        async def list_files(self, material_id):
            return []

        async def insert_file(self, **values):
            raise RuntimeError("insert failed")

    async def owner(course_id, user, session, require_active=True):
        return {"course_id": course_id, "teacher_id": 1}

    async def validate(files, existing_count=0, existing_size=0):
        return [{"file_name": "notes.pdf", "mime_type": "application/pdf", "file_size": 100, "content": b"pdf"}]

    uploaded = []
    deleted = []

    async def upload(bucket, key, content, mime_type):
        uploaded.append(key)

    async def delete(bucket, key):
        deleted.append(key)

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(owner))
    monkeypatch.setattr(AssignmentService, "validate_assignment_uploads", staticmethod(validate))
    monkeypatch.setattr(SupabaseStorage, "upload_object", staticmethod(upload))
    monkeypatch.setattr(SupabaseStorage, "delete_object", staticmethod(delete))

    with pytest.raises(RuntimeError):
        asyncio.run(ClassMaterialService.upload_files(10, [upload_file()], TEACHER, session))
    assert uploaded
    assert deleted == uploaded
    assert session.rollbacks == 1


def test_cm17_delete_material_file(monkeypatch):
    session = FakeSession()
    row = {
        "file_id": 1,
        "storage_bucket": "private-course-files",
        "storage_url": "materials/1/10/notes.pdf",
        "file_name": "notes.pdf",
    }

    class Repository:
        def __init__(self, session):
            pass

        async def get_by_id(self, material_id, for_update=False):
            return material()

        async def get_file(self, material_id, file_id, for_update=False):
            return row if file_id == 1 else None

        async def delete_file(self, file_id):
            return None

    async def owner(course_id, user, session, require_active=True):
        return {"course_id": course_id, "teacher_id": 1}

    async def delete(bucket, key):
        return None

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(owner))
    monkeypatch.setattr(SupabaseStorage, "delete_object", staticmethod(delete))

    assert asyncio.run(ClassMaterialService.delete_file(10, 1, TEACHER, session)) == {"deleted": True, "file_id": 1}
    with pytest.raises(HTTPException) as missing_error:
        asyncio.run(ClassMaterialService.delete_file(10, 999, TEACHER, session))
    assert missing_error.value.status_code == 404


def test_cm18_preview_download_urls_and_download_validation(monkeypatch):
    session = FakeSession()
    row = {
        "file_id": 1,
        "storage_bucket": "private-course-files",
        "storage_url": "materials/1/10/notes.pdf",
        "file_name": "notes.pdf",
        "mime_type": "application/pdf",
        "file_size": 3,
    }

    class Repository:
        def __init__(self, session):
            pass

        async def get_by_id(self, material_id):
            return material(status="PUBLISHED") if material_id == 10 else None

        async def get_file(self, material_id, file_id):
            return row if file_id == 1 else None

    async def allow_access(course_id, user, session):
        if user["role"] == "admin":
            raise HTTPException(status_code=403)
        return {"course_id": course_id}

    async def signed_url(bucket, key, expires_in=300, download_name=None):
        return "https://storage.example/signed"

    async def download(bucket, key, max_bytes):
        return b"PDF"

    monkeypatch.setattr("app.services.class_material_service.ClassMaterialRepository", Repository)
    monkeypatch.setattr(CourseService, "require_course_access", staticmethod(allow_access))
    monkeypatch.setattr(SupabaseStorage, "create_signed_url", staticmethod(signed_url))
    monkeypatch.setattr(SupabaseStorage, "download_object", staticmethod(download))

    preview = asyncio.run(ClassMaterialService.get_file_url(10, 1, STUDENT, session))
    download_url = asyncio.run(ClassMaterialService.get_file_url(10, 1, STUDENT, session, download=True))
    assert preview["expires_in"] == 300
    assert download_url["url"].startswith("https://")

    response = asyncio.run(ClassMaterialService.download_file(10, 1, STUDENT, session))
    assert response.body == b"PDF"
    assert response.media_type == "application/pdf"

    with pytest.raises(HTTPException) as admin_error:
        asyncio.run(ClassMaterialService.get_file_url(10, 1, ADMIN, session))
    assert admin_error.value.status_code == 403
