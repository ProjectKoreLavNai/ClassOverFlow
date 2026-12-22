import asyncio
import hashlib
import io

import pytest
from fastapi import HTTPException, UploadFile

from app.services.assignment_service import AssignmentService
from app.services.announcement_service import AnnouncementService
from app.services.course_service import CourseService
from app.services.storage import StorageService


TEACHER = {"user_id": 4, "role": "teacher", "email": "teacher@example.edu"}
STUDENT = {"user_id": 8, "role": "student", "email": "student@example.edu"}
ANNOUNCEMENT = {
    "announcement_id": 12,
    "course_id": 3,
    "posted_by": 4,
    "material_id": None,
}


class FakeSession:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


class FakeAnnouncementRepository:
    announcement = ANNOUNCEMENT
    attachments = []
    attachment = None
    referenced = False
    inserted = []
    deleted = []

    def __init__(self, session):
        self.session = session

    async def get_by_id(self, announcement_id, *, for_update=False):
        return self.announcement if announcement_id == ANNOUNCEMENT["announcement_id"] else None

    async def list_attachments(self, announcement_id):
        return list(self.attachments)

    async def insert_attachment(self, **values):
        row = {"file_id": len(self.inserted) + 1, **values}
        self.inserted.append(row)
        return {
            "file_id": row["file_id"],
            "file_name": row["file_name"],
            "file_size": row["file_size"],
            "mime_type": row["mime_type"],
            "sha256_hash": row["sha256_hash"],
        }

    async def get_attachment(self, announcement_id, file_id, course_id, *, for_update=False):
        if self.attachment and announcement_id == ANNOUNCEMENT["announcement_id"]:
            if file_id == self.attachment["file_id"] and course_id == self.attachment["course_id"]:
                return dict(self.attachment)
        return None

    async def has_other_storage_references(self, *args, **kwargs):
        return self.referenced

    async def delete_attachment(self, announcement_id, file_id):
        self.deleted.append((announcement_id, file_id))


def _reset_repository():
    FakeAnnouncementRepository.announcement = ANNOUNCEMENT
    FakeAnnouncementRepository.attachments = []
    FakeAnnouncementRepository.attachment = None
    FakeAnnouncementRepository.referenced = False
    FakeAnnouncementRepository.inserted = []
    FakeAnnouncementRepository.deleted = []


def _install_repository(monkeypatch):
    _reset_repository()
    monkeypatch.setattr(
        "app.services.announcement_service.AnnouncementRepository",
        FakeAnnouncementRepository,
    )


def _upload_file(name="notes.pdf"):
    return UploadFile(filename=name, file=io.BytesIO(b"upload"))


async def _validated(files, existing_count=0, existing_size=0):
    return [
        {
            "file_name": file.filename,
            "mime_type": "application/pdf",
            "file_size": 6,
            "content": b"upload",
            "sha256_hash": hashlib.sha256(b"upload").hexdigest(),
        }
        for file in files
    ]


def test_uploads_multiple_private_files_with_generated_paths_and_hashes(monkeypatch):
    _install_repository(monkeypatch)
    session = FakeSession()
    uploaded = []

    async def require_owner(course_id, user, session):
        assert course_id == 3

    async def upload_staged(files, uploaded_objects):
        for item in files:
            item["storage_bucket"] = "private-course-files"
            uploaded_objects.append({"bucket": item["storage_bucket"], "object_key": item["object_key"]})
            uploaded.append(item["object_key"])

    monkeypatch.setattr(CourseService, "require_course_owner", staticmethod(require_owner))
    monkeypatch.setattr(AssignmentService, "validate_assignment_uploads", staticmethod(_validated))
    monkeypatch.setattr(AssignmentService, "upload_staged_objects", staticmethod(upload_staged))

    result = asyncio.run(
        AnnouncementService.upload_attachments(
            12,
            [_upload_file("first.pdf"), _upload_file("second.pdf")],
            TEACHER,
            session,
        )
    )

    assert len(result) == 2
    assert len(set(uploaded)) == 2
    assert all(path.startswith("announcements/3/12/") for path in uploaded)
    assert all(item["sha256_hash"] == hashlib.sha256(b"upload").hexdigest() for item in result)
    assert len(FakeAnnouncementRepository.inserted) == 2
    assert session.commits == 1


def test_upload_rejects_non_teacher_and_invalid_or_oversized_files(monkeypatch):
    _install_repository(monkeypatch)
    session = FakeSession()

    with pytest.raises(HTTPException) as unauthorized:
        asyncio.run(AnnouncementService.upload_attachments(12, [_upload_file()], STUDENT, session))
    assert unauthorized.value.status_code == 403

    async def require_owner(course_id, user, session):
        return None

    async def reject_upload(files, existing_count=0, existing_size=0):
        raise HTTPException(status_code=413, detail="Upload exceeds configured limits")

    monkeypatch.setattr(CourseService, "require_course_owner", staticmethod(require_owner))
    monkeypatch.setattr(AssignmentService, "validate_assignment_uploads", staticmethod(reject_upload))
    with pytest.raises(HTTPException) as invalid:
        asyncio.run(AnnouncementService.upload_attachments(12, [_upload_file()], TEACHER, session))
    assert invalid.value.status_code == 413
    assert not FakeAnnouncementRepository.inserted


def test_failed_storage_upload_cleans_objects_and_rolls_back(monkeypatch):
    _install_repository(monkeypatch)
    session = FakeSession()
    cleaned = []

    async def require_owner(course_id, user, session):
        return None

    async def upload_staged(files, uploaded_objects):
        uploaded_objects.append({"bucket": "private-course-files", "object_key": "announcements/3/12/staged.pdf"})
        raise HTTPException(status_code=503, detail="Storage unavailable")

    async def delete_object(bucket, key):
        cleaned.append((bucket, key))

    monkeypatch.setattr(CourseService, "require_course_owner", staticmethod(require_owner))
    monkeypatch.setattr(AssignmentService, "validate_assignment_uploads", staticmethod(_validated))
    monkeypatch.setattr(AssignmentService, "upload_staged_objects", staticmethod(upload_staged))
    monkeypatch.setattr(StorageService, "delete_object", staticmethod(delete_object))

    with pytest.raises(HTTPException) as error:
        asyncio.run(AnnouncementService.upload_attachments(12, [_upload_file()], TEACHER, session))

    assert error.value.status_code == 503
    assert cleaned == [("private-course-files", "announcements/3/12/staged.pdf")]
    assert session.rollbacks == 1


def test_preview_and_download_urls_require_membership_and_verify_hash(monkeypatch):
    _install_repository(monkeypatch)
    FakeAnnouncementRepository.attachment = {
        "file_id": 21,
        "announcement_id": 12,
        "course_id": 3,
        "uploaded_by_teacher": 4,
        "file_name": "notes.pdf",
        "storage_bucket": "private-course-files",
        "storage_url": "announcements/3/12/random.pdf",
        "mime_type": "application/pdf",
        "file_size": 7,
        "sha256_hash": hashlib.sha256(b"payload").hexdigest(),
    }
    signed = []

    async def require_access(course_id, user, session):
        assert course_id == 3

    async def read_private_file(file_row):
        return b"payload"

    async def create_signed_url(bucket, key, *, expires_in, download_name=None):
        signed.append(download_name)
        return "https://storage.example/signed"

    monkeypatch.setattr(CourseService, "require_course_access", staticmethod(require_access))
    monkeypatch.setattr(AssignmentService, "read_private_file", staticmethod(read_private_file))
    monkeypatch.setattr(StorageService, "create_signed_url", staticmethod(create_signed_url))

    preview = asyncio.run(AnnouncementService.get_attachment_url(12, 21, STUDENT, FakeSession()))
    download = asyncio.run(
        AnnouncementService.get_attachment_url(12, 21, TEACHER, FakeSession(), download=True)
    )

    assert preview["url"] == download["url"] == "https://storage.example/signed"
    assert preview["expires_in"] == 300
    assert signed == [None, "notes.pdf"]


def test_attachment_url_denies_users_without_course_access(monkeypatch):
    _install_repository(monkeypatch)

    async def deny_access(course_id, user, session):
        raise HTTPException(status_code=403, detail="Course enrollment required")

    monkeypatch.setattr(CourseService, "require_course_access", staticmethod(deny_access))
    with pytest.raises(HTTPException) as error:
        asyncio.run(AnnouncementService.get_attachment_url(12, 21, STUDENT, FakeSession()))

    assert error.value.status_code == 403
    assert FakeAnnouncementRepository.attachment is None


def test_attachment_url_rejects_wrong_parent_and_bad_integrity(monkeypatch):
    _install_repository(monkeypatch)
    FakeAnnouncementRepository.attachment = None

    async def require_access(course_id, user, session):
        return None

    monkeypatch.setattr(CourseService, "require_course_access", staticmethod(require_access))
    with pytest.raises(HTTPException) as not_found:
        asyncio.run(AnnouncementService.get_attachment_url(12, 999, STUDENT, FakeSession()))
    assert not_found.value.status_code == 404

    FakeAnnouncementRepository.attachment = {
        "file_id": 21,
        "announcement_id": 12,
        "course_id": 99,
    }
    with pytest.raises(HTTPException) as cross_course:
        asyncio.run(AnnouncementService.get_attachment_url(12, 21, STUDENT, FakeSession()))
    assert cross_course.value.status_code == 404

    FakeAnnouncementRepository.attachment = {
        "file_id": 21,
        "announcement_id": 12,
        "course_id": 3,
        "uploaded_by_teacher": 4,
        "file_name": "notes.pdf",
        "storage_bucket": "private-course-files",
        "storage_url": "announcements/3/12/random.pdf",
        "mime_type": "application/pdf",
        "file_size": 7,
        "sha256_hash": hashlib.sha256(b"payload").hexdigest(),
    }
    monkeypatch.setattr(AssignmentService, "read_private_file", staticmethod(lambda row: asyncio.sleep(0, result=b"tampered")))
    with pytest.raises(HTTPException) as integrity:
        asyncio.run(AnnouncementService.get_attachment_url(12, 21, STUDENT, FakeSession()))
    assert integrity.value.status_code == 409


def test_removing_attachment_preserves_shared_storage_objects(monkeypatch):
    _install_repository(monkeypatch)
    FakeAnnouncementRepository.attachment = {
        "file_id": 21,
        "announcement_id": 12,
        "course_id": 3,
        "uploaded_by_teacher": 4,
        "file_name": "notes.pdf",
        "storage_bucket": "private-course-files",
        "storage_url": "shared/object.pdf",
    }
    FakeAnnouncementRepository.referenced = True
    session = FakeSession()
    removed_objects = []

    async def require_owner(course_id, user, session):
        return None

    async def delete_object(bucket, key):
        removed_objects.append((bucket, key))

    monkeypatch.setattr(CourseService, "require_course_owner", staticmethod(require_owner))
    monkeypatch.setattr(StorageService, "delete_object", staticmethod(delete_object))

    result = asyncio.run(AnnouncementService.delete_attachment(12, 21, TEACHER, session))

    assert result == {"deleted": True, "file_id": 21}
    assert FakeAnnouncementRepository.deleted == [(12, 21)]
    assert not removed_objects
    assert session.commits == 1


def test_storage_delete_failure_retains_attachment_record(monkeypatch):
    _install_repository(monkeypatch)
    FakeAnnouncementRepository.attachment = {
        "file_id": 21,
        "announcement_id": 12,
        "course_id": 3,
        "uploaded_by_teacher": 4,
        "file_name": "notes.pdf",
        "storage_bucket": "private-course-files",
        "storage_url": "announcements/3/12/object.pdf",
    }
    session = FakeSession()

    async def require_owner(course_id, user, session):
        return None

    async def fail_delete(bucket, key):
        raise HTTPException(status_code=503, detail="Storage unavailable")

    monkeypatch.setattr(CourseService, "require_course_owner", staticmethod(require_owner))
    monkeypatch.setattr(StorageService, "delete_object", staticmethod(fail_delete))

    with pytest.raises(HTTPException) as error:
        asyncio.run(AnnouncementService.delete_attachment(12, 21, TEACHER, session))

    assert error.value.status_code == 502
    assert "record was retained" in error.value.detail
    assert not FakeAnnouncementRepository.deleted
    assert session.commits == 0
    assert session.rollbacks == 1
