#PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/Assignments/test_assignment_service_cases.py
import asyncio
import hashlib
import io
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException, UploadFile
from pydantic import ValidationError
from pypdf import PdfWriter

import app.services.assignment_service as assignment_module
from app.schemas.assignment import AssignmentCreate, AssignmentUpdate, SubmissionUpdate
from app.services.assignment_service import (
    AssignmentService,
    BaseSubmissionProcessor,
    WaxSealVerificationDecorator,
    get_submission_state,
)
from app.services.course_service import CourseService
from app.services.supabase_storage import SupabaseStorage


class FakeResult:
    def __init__(self, value):
        self.value = value

    def mappings(self):
        return self

    def one_or_none(self):
        return self.value

    def first(self):
        return self.value

    def one(self):
        return self.value

    def all(self):
        return self.value

    def scalars(self):
        return self

    def scalar_one(self):
        return self.value

    def scalar_one_or_none(self):
        return self.value


class FakeSession:
    def __init__(self, *results):
        self.results = list(results)
        self.executed = []
        self.commits = 0
        self.rollbacks = 0

    async def execute(self, query, parameters=None):
        self.executed.append((str(query), parameters))
        return self.results.pop(0)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


def future_time():
    return datetime.now(timezone.utc) + timedelta(days=2)


def assignment_row(**values):
    row = {
        "assignment_id": 7,
        "course_id": 3,
        "title": "Essay",
        "description": "Write an essay",
        "deadline": future_time(),
        "total_marks": Decimal("20"),
        "status": "PUBLISHED",
        "created_at": None,
        "edited_at": None,
        "marks_obtained": None,
        "submission_id": None,
        "submission_status": None,
        "submitted_at": None,
        "wax_seal_token": None,
        "sha256_hash": None,
        "feedback": None,
    }
    row.update(values)
    return row


def test_as01_validate_assignment_and_submission_payloads():
    deadline = future_time()
    assert AssignmentCreate(title="Essay", deadline=deadline).title == "Essay"
    assert AssignmentUpdate(title="Updated").model_dump(exclude_unset=True) == {
        "title": "Updated"
    }
    assert AssignmentUpdate(deadline=None).model_dump(exclude_unset=True) == {
        "deadline": None
    }
    assert SubmissionUpdate(action="submit").action == "submit"

    invalid_payloads = (
        (AssignmentCreate, {"title": "  ", "deadline": deadline}),
        (AssignmentCreate, {"title": "x" * 201, "deadline": deadline}),
        (AssignmentCreate, {"title": "Essay", "deadline": deadline, "total_marks": 0}),
        (AssignmentCreate, {"title": "Essay", "status": "CLOSED"}),
        (AssignmentUpdate, {"title": None}),
        (AssignmentUpdate, {"status": "INVALID"}),
        (SubmissionUpdate, {"unexpected": True}),
        (SubmissionUpdate, {"action": "submit", "marks_obtained": 1}),
        (SubmissionUpdate, {"legacy_override": True}),
    )
    for schema, payload in invalid_payloads:
        with pytest.raises(ValidationError):
            schema(**payload)


def test_as02_course_teacher_can_create_and_publish_assignment(monkeypatch):
    now = datetime.now(timezone.utc)
    saved = assignment_row()
    session = FakeSession(FakeResult(saved))

    async def allow_teacher(*args, **kwargs):
        return {"course_id": 3}

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow_teacher)
    monkeypatch.setattr(assignment_module, "utc_now", lambda: now)
    monkeypatch.setattr(
        assignment_module,
        "spawn_background",
        lambda coroutine: coroutine.close(),
    )

    result = asyncio.run(
        AssignmentService.create_assignment(
            3,
            AssignmentCreate(
                title="Essay",
                description="Write an essay",
                deadline=now + timedelta(days=1),
                total_marks=Decimal("20"),
            ),
            {"user_id": 11, "role": "teacher", "email": "teacher@example.edu"},
            session,
        )
    )

    assert result["assignment_id"] == 7
    assert result["status"] == "PUBLISHED"
    assert result["total_marks"] == 20.0
    assert session.commits == 1
    assert session.executed[0][1]["course_id"] == 3
    assert session.executed[0][1]["status"] == "PUBLISHED"
    assert session.executed[0][1]["created_by"] == 11


def test_as02a_teacher_can_save_draft_without_publishing(monkeypatch):
    saved = assignment_row(status="DRAFT", created_by=11)
    session = FakeSession(FakeResult(saved))
    spawned = []

    async def allow_teacher(*args, **kwargs):
        return {"course_id": 3}

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow_teacher)
    monkeypatch.setattr(assignment_module, "spawn_background", lambda coroutine: spawned.append(coroutine))

    result = asyncio.run(
        AssignmentService.create_assignment(
            3,
            AssignmentCreate(title="Draft assignment", status="DRAFT"),
            {"user_id": 11, "role": "teacher"},
            session,
        )
    )

    assert result["status"] == "DRAFT"
    assert "created_by" not in result
    assert session.executed[0][1]["status"] == "DRAFT"
    assert session.executed[0][1]["created_by"] == 11
    assert session.commits == 1
    assert spawned == []


def test_as02b_course_teacher_can_create_without_a_deadline(monkeypatch):
    saved = assignment_row(deadline=None)
    session = FakeSession(FakeResult(saved))

    async def allow_teacher(*args, **kwargs):
        return {"course_id": 3}

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow_teacher)
    monkeypatch.setattr(
        assignment_module,
        "spawn_background",
        lambda coroutine: coroutine.close(),
    )

    result = asyncio.run(
        AssignmentService.create_assignment(
            3,
            AssignmentCreate(title="Open assignment", deadline=None),
            {"user_id": 11, "role": "teacher"},
            session,
        )
    )

    assert result["deadline"] is None
    assert session.executed[0][1]["deadline"] is None
    assert session.commits == 1


def test_as02c_course_teacher_can_publish_saved_draft(monkeypatch):
    original = assignment_row(status="DRAFT", created_by=11)
    published = assignment_row(status="PUBLISHED", created_by=11)
    session = FakeSession(FakeResult(original), FakeResult(published))
    spawned = []

    async def allow_teacher(*args, **kwargs):
        return {"course_id": 3}

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow_teacher)
    monkeypatch.setattr(assignment_module, "spawn_background", lambda coroutine: spawned.append(coroutine))

    result = asyncio.run(
        AssignmentService.update_assignment(
            7,
            AssignmentUpdate(status="PUBLISHED"),
            {"user_id": 11, "role": "teacher"},
            session,
        )
    )

    assert result["status"] == "PUBLISHED"
    assert session.executed[1][1] == {"status": "PUBLISHED", "assignment_id": 7}
    assert session.commits == 1
    assert len(spawned) == 1
    spawned[0].close()


def test_as03_reject_unauthorized_and_past_deadline_assignment_creation(monkeypatch):
    deadline = future_time()
    session = FakeSession()

    async def deny_teacher(*args, **kwargs):
        raise HTTPException(status_code=403, detail="Course teacher required")

    monkeypatch.setattr(AssignmentService, "require_course_teacher", deny_teacher)
    with pytest.raises(HTTPException) as unauthorized:
        asyncio.run(
            AssignmentService.create_assignment(
                3,
                AssignmentCreate(title="Essay", deadline=deadline),
                {"user_id": 15, "role": "student"},
                session,
            )
        )
    assert unauthorized.value.status_code == 403
    assert not session.executed

    async def allow_teacher(*args, **kwargs):
        return {"course_id": 3}

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow_teacher)
    monkeypatch.setattr(
        assignment_module,
        "utc_now",
        lambda: datetime.now(timezone.utc),
    )
    with pytest.raises(HTTPException) as expired:
        asyncio.run(
            AssignmentService.create_assignment(
                3,
                AssignmentCreate(
                    title="Essay",
                    deadline=datetime.now(timezone.utc) - timedelta(seconds=1),
                ),
                {"user_id": 11, "role": "teacher"},
                session,
            )
        )
    assert expired.value.status_code == 422
    assert not session.executed


def test_as04_update_assignment_fields_and_protect_awarded_marks(monkeypatch):
    original = assignment_row()
    updated = assignment_row(title="Updated essay")

    async def allow_teacher(*args, **kwargs):
        return {"course_id": 3}

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow_teacher)
    session = FakeSession(FakeResult(original), FakeResult(updated))
    result = asyncio.run(
        AssignmentService.update_assignment(
            7,
            AssignmentUpdate(title="Updated essay"),
            {"user_id": 11, "role": "teacher"},
            session,
        )
    )
    assert result["title"] == "Updated essay"
    assert session.executed[1][1] == {
        "title": "Updated essay",
        "assignment_id": 7,
    }
    assert session.commits == 1

    clear_deadline_session = FakeSession(
        FakeResult(original),
        FakeResult(assignment_row(deadline=None)),
    )
    cleared_deadline = asyncio.run(
        AssignmentService.update_assignment(
            7,
            AssignmentUpdate(deadline=None),
            {"user_id": 11, "role": "teacher"},
            clear_deadline_session,
        )
    )
    assert cleared_deadline["deadline"] is None
    assert clear_deadline_session.executed[1][1]["deadline"] is None

    marks_session = FakeSession(
        FakeResult(original),
        FakeResult([Decimal("18")]),
    )
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            AssignmentService.update_assignment(
                7,
                AssignmentUpdate(total_marks=Decimal("17")),
                {"user_id": 11, "role": "teacher"},
                marks_session,
            )
        )
    assert error.value.status_code == 409
    assert marks_session.commits == 0

    with pytest.raises(HTTPException) as missing:
        asyncio.run(
            AssignmentService.update_assignment(
                999,
                AssignmentUpdate(title="Updated essay"),
                {"user_id": 11, "role": "teacher"},
                FakeSession(FakeResult(None)),
            )
        )
    assert missing.value.status_code == 404


def test_as05_list_assignments_enforces_student_visibility_and_pagination(monkeypatch):
    async def allow_access(*args, **kwargs):
        return {"course_id": 3}

    async def skip_resources(assignments, session):
        return assignments

    monkeypatch.setattr(AssignmentService, "require_course_access", allow_access)
    monkeypatch.setattr(AssignmentService, "attach_assignment_resources", skip_resources)
    first = assignment_row(assignment_id=7, submission_id=20, submission_status="SUBMITTED")
    second = assignment_row(assignment_id=8, submission_id=21, submission_status="UNSUBMITTED")
    session = FakeSession(FakeResult([first, second]))

    assignments, has_more = asyncio.run(
        AssignmentService.list_assignments_page(
            3,
            {"user_id": 15, "role": "student"},
            session,
            limit=1,
            offset=0,
        )
    )

    assert [item["assignment_id"] for item in assignments] == [7]
    assert assignments[0]["submission"]["status"] == "SUBMITTED"
    assert has_more is True
    assert "a.status = 'PUBLISHED'" in session.executed[0][0]
    assert session.executed[0][1]["fetch_limit"] == 2


    teacher_session = FakeSession(
        FakeResult([assignment_row(assignment_id=7), assignment_row(assignment_id=8)]),
        FakeResult([
            {
                "assignment_id": 7,
                "total_students": 5,
                "submitted": 2,
                "graded": 1,
            },
            {
                "assignment_id": 8,
                "total_students": 5,
                "submitted": 0,
                "graded": 0,
            },
        ]),
    )
    teacher_assignments, teacher_has_more = asyncio.run(
        AssignmentService.list_assignments_page(
            3,
            {"user_id": 11, "role": "teacher"},
            teacher_session,
        )
    )
    assert teacher_has_more is False
    assert teacher_assignments[0]["submission_summary"] == {
        "total_students": 5,
        "submitted": 2,
        "graded": 1,
        "unsubmitted": 2,
    }


def test_as06_upload_valid_submission_file_and_validate_metadata(monkeypatch):
    content = b"\xff\xd8\xffsample"
    file = UploadFile(filename="work.jpg", file=io.BytesIO(content))
    validated = asyncio.run(AssignmentService.validate_assignment_uploads([file]))

    assert validated[0]["file_name"] == "work.jpg"
    assert validated[0]["mime_type"] == "image/jpeg"
    assert validated[0]["file_size"] == len(content)
    assert validated[0]["sha256_hash"] == hashlib.sha256(content).hexdigest()

    writer = PdfWriter()
    for _ in range(11):
        writer.add_blank_page(width=200, height=200)
    pdf_content = io.BytesIO()
    writer.write(pdf_content)
    pdf = UploadFile(filename="many-pages.pdf", file=io.BytesIO(pdf_content.getvalue()))
    pdf_validated = asyncio.run(AssignmentService.validate_assignment_uploads([pdf]))
    assert pdf_validated[0]["page_count"] == 11

    invalid = UploadFile(filename="work.exe", file=io.BytesIO(b"content"))
    with pytest.raises(HTTPException) as error:
        asyncio.run(AssignmentService.validate_assignment_uploads([invalid]))
    assert error.value.status_code == 415

    empty = UploadFile(filename="empty.jpg", file=io.BytesIO(b""))
    with pytest.raises(HTTPException) as empty_error:
        asyncio.run(AssignmentService.validate_assignment_uploads([empty]))
    assert empty_error.value.status_code == 422

    malformed = UploadFile(filename="malformed.jpg", file=io.BytesIO(b"not-a-jpeg"))
    with pytest.raises(HTTPException) as malformed_error:
        asyncio.run(AssignmentService.validate_assignment_uploads([malformed]))
    assert malformed_error.value.status_code == 415

    oversized = UploadFile(filename="large.jpg", file=io.BytesIO(b"\xff\xd8\xffdata"))
    with pytest.raises(HTTPException) as size_error:
        asyncio.run(AssignmentService.validate_assignment_file_upload(oversized, 4))
    assert size_error.value.status_code == 413

    monkeypatch.setattr(assignment_module.settings, "assignment_max_upload_files", 1)
    with pytest.raises(HTTPException) as count_error:
        asyncio.run(
            AssignmentService.validate_assignment_uploads([
                UploadFile(filename="one.jpg", file=io.BytesIO(b"\xff\xd8\xff")),
                UploadFile(filename="two.jpg", file=io.BytesIO(b"\xff\xd8\xff")),
            ])
        )
    assert count_error.value.status_code == 413

    now = datetime.now(timezone.utc)
    assignment = {
        "assignment_id": 7,
        "course_id": 3,
        "deadline": None,
        "status": "PUBLISHED",
        "is_active": True,
        "db_now": now,
    }
    session = FakeSession(
        FakeResult(assignment),
        FakeResult(1),
        FakeResult(assignment),
        FakeResult(1),
        FakeResult(None),
        FakeResult(None),
        FakeResult(20),
        FakeResult({"file_count": 0, "total_size": 0}),
        FakeResult(30),
        FakeResult(now),
    )
    monkeypatch.setattr(CourseService, "require_course_active", lambda row: None)

    async def record_storage_uploads(staged_files, uploaded_object_keys):
        uploaded_object_keys.extend(item["object_key"] for item in staged_files)

    monkeypatch.setattr(AssignmentService, "upload_staged_objects", record_storage_uploads)
    upload = UploadFile(filename="answer.jpg", file=io.BytesIO(content))
    result = asyncio.run(
        AssignmentService.upload_submission(
            7,
            [upload],
            {"user_id": 15, "role": "student"},
            session,
        )
    )
    assert result["submission_id"] == 20
    assert result["status"] == "UNSUBMITTED"
    assert result["files"][0]["file_id"] == 30
    assert result["files"][0]["sha256_hash"] == hashlib.sha256(content).hexdigest()
    assert session.commits == 1


def test_as07_submission_access_requires_enrollment_and_open_deadline(monkeypatch):
    student = {"user_id": 15, "role": "student"}
    active_assignment = {
        "assignment_id": 7,
        "course_id": 3,
        "deadline": future_time(),
        "status": "PUBLISHED",
        "is_active": True,
        "db_now": datetime.now(timezone.utc),
    }
    monkeypatch.setattr(CourseService, "require_course_active", lambda row: None)

    allowed_session = FakeSession(
        FakeResult(active_assignment),
        FakeResult(1),
    )
    assert asyncio.run(
        AssignmentService.assert_submission_access(7, student, allowed_session)
    ) is None

    unenrolled_session = FakeSession(
        FakeResult(active_assignment),
        FakeResult(None),
    )
    with pytest.raises(HTTPException) as unenrolled:
        asyncio.run(
            AssignmentService.assert_submission_access(7, student, unenrolled_session)
        )
    assert unenrolled.value.status_code == 403

    with pytest.raises(HTTPException) as wrong_role:
        asyncio.run(
            AssignmentService.assert_submission_access(
                7,
                {"user_id": 11, "role": "teacher"},
                FakeSession(),
            )
        )
    assert wrong_role.value.status_code == 403

    expired = dict(
        active_assignment,
        deadline=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    expired_session = FakeSession(FakeResult(expired), FakeResult(1))
    with pytest.raises(HTTPException) as past_deadline:
        asyncio.run(
            AssignmentService.assert_submission_access(7, student, expired_session)
        )
    assert past_deadline.value.status_code == 409

    with pytest.raises(HTTPException) as unpublished:
        asyncio.run(
            AssignmentService.assert_submission_access(
                7,
                student,
                FakeSession(FakeResult(dict(active_assignment, status="CLOSED"))),
            )
        )
    assert unpublished.value.status_code == 409

    def reject_archived(row):
        if not row["is_active"]:
            raise HTTPException(status_code=409, detail="Archived course")

    monkeypatch.setattr(CourseService, "require_course_active", reject_archived)
    with pytest.raises(HTTPException) as archived:
        asyncio.run(
            AssignmentService.assert_submission_access(
                7,
                student,
                FakeSession(FakeResult(dict(active_assignment, is_active=False))),
            )
        )
    assert archived.value.status_code == 409


def test_as08_submission_state_machine_rejects_invalid_transitions(monkeypatch):
    deadline = future_time()
    active = get_submission_state("UNSUBMITTED")
    submitted = get_submission_state("SUBMITTED")
    graded = get_submission_state("GRADED")

    active.upload(deadline)
    active.submit(deadline)
    submitted.unsubmit(deadline)
    submitted.grade()

    with pytest.raises(ValueError, match="already unsubmitted"):
        active.unsubmit(deadline)
    with pytest.raises(ValueError, match="already been turned in"):
        submitted.submit(deadline)
    with pytest.raises(ValueError, match="cannot be replaced"):
        submitted.upload(deadline)
    with pytest.raises(ValueError, match="already graded"):
        graded.grade()
    with pytest.raises(ValueError, match="cannot be modified"):
        graded.upload(deadline)

    now = datetime.now(timezone.utc)
    assignment = {
        "assignment_id": 7,
        "course_id": 3,
        "deadline": None,
        "status": "PUBLISHED",
        "is_active": True,
        "db_now": now,
    }
    file_row = {
        "file_id": 4,
        "file_name": "work.jpg",
        "file_size": 4,
        "storage_bucket": "private-course-files",
        "storage_url": "private/object/key",
        "sha256_hash": "0" * 64,
    }
    session = FakeSession(
        FakeResult(assignment),
        FakeResult(None),
        FakeResult({"submission_id": 20, "status": "UNSUBMITTED"}),
        FakeResult([file_row]),
        FakeResult(now),
        FakeResult(now),
        FakeResult(20),
        FakeResult(None),
    )
    monkeypatch.setattr(CourseService, "require_course_active", lambda row: None)

    async def build_manifest(files, **kwargs):
        return b"manifest", "manifest-hash"

    async def process(self, content, filename, *, submission_id, submitted_at):
        return {"sha256_hash": "manifest-hash", "wax_seal_token": "seal"}

    monkeypatch.setattr(
        AssignmentService,
        "build_submission_manifest",
        staticmethod(build_manifest),
    )
    monkeypatch.setattr(assignment_module, "verify_wax_seal", lambda *args: True)
    monkeypatch.setattr(WaxSealVerificationDecorator, "process", process)
    result = asyncio.run(
        AssignmentService.submit_submission(
            20,
            {"user_id": 15, "role": "student"},
            session,
        )
    )
    assert result["status"] == "SUBMITTED"
    assert result["wax_seal_token"] == "seal"
    assert session.commits == 1
    assert any("app_record_assignment_submission_history" in query for query, _ in session.executed)

    no_files_session = FakeSession(
        FakeResult(assignment),
        FakeResult(None),
        FakeResult({"submission_id": 21, "status": "UNSUBMITTED"}),
        FakeResult([]),
    )
    with pytest.raises(HTTPException) as no_files:
        asyncio.run(
            AssignmentService.submit_submission(
                21,
                {"user_id": 15, "role": "student"},
                no_files_session,
            )
        )
    assert no_files.value.status_code == 409
    assert no_files_session.commits == 0

    unsubmit_session = FakeSession(
        FakeResult(assignment),
        FakeResult(None),
        FakeResult({"status": "SUBMITTED"}),
        FakeResult(now),
        FakeResult({
            "submission_id": 20,
            "status": "UNSUBMITTED",
            "unsubmitted_at": now,
        }),
    )
    unsubmitted = asyncio.run(
        AssignmentService.unsubmit_submission(
            20,
            {"user_id": 15, "role": "student"},
            unsubmit_session,
        )
    )
    assert unsubmitted["status"] == "UNSUBMITTED"
    assert unsubmit_session.commits == 1


def test_as08b_teacher_can_delete_owned_assignment_and_stored_files(monkeypatch):
    async def allow_teacher(*args, **kwargs):
        return {"course_id": 3}

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow_teacher)
    delete_object = AsyncMock()
    monkeypatch.setattr(assignment_module.StorageService, "delete_object", delete_object)
    session = FakeSession(
        FakeResult({"course_id": 3}),
        FakeResult([
            {"storage_bucket": "private-course-files", "storage_url": "assignment/object"},
            {"storage_bucket": None, "storage_url": "submission/object"},
        ]),
        FakeResult(7),
    )

    asyncio.run(
        AssignmentService.delete_assignment(
            7,
            {"user_id": 11, "role": "teacher"},
            session,
        )
    )

    assert session.commits == 1
    assert "DELETE FROM public.assignments" in session.executed[2][0]
    assert delete_object.await_count == 2
    delete_object.assert_any_await("private-course-files", "assignment/object")
    delete_object.assert_any_await(assignment_module.ASSIGNMENT_STORAGE_BUCKET, "submission/object")


def test_as08c_assignment_delete_requires_course_teacher(monkeypatch):
    async def deny_teacher(*args, **kwargs):
        raise HTTPException(status_code=403, detail="Course teacher required")

    monkeypatch.setattr(AssignmentService, "require_course_teacher", deny_teacher)
    session = FakeSession(FakeResult({"course_id": 3}))

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            AssignmentService.delete_assignment(
                7,
                {"user_id": 12, "role": "teacher"},
                session,
            )
        )

    assert error.value.status_code == 403
    assert session.commits == 0
    assert len(session.executed) == 1


def test_as09_submission_manifest_hash_and_wax_seal_integrity(monkeypatch):
    content = b"assignment response"
    file_row = {
        "file_id": 4,
        "file_name": "work.jpg",
        "file_size": len(content),
        "sha256_hash": hashlib.sha256(content).hexdigest(),
        "storage_bucket": "private-course-files",
        "storage_url": "private/object/key",
    }
    monkeypatch.setattr(
        SupabaseStorage,
        "download_object",
        AsyncMock(return_value=content),
    )
    submitted_at = datetime.now(timezone.utc)
    manifest, manifest_hash = asyncio.run(
        AssignmentService.build_submission_manifest(
            [file_row],
            verify_contents=True,
        )
    )
    seal = asyncio.run(
        WaxSealVerificationDecorator(BaseSubmissionProcessor()).process(
            manifest,
            "submission-manifest",
            submission_id=20,
            submitted_at=submitted_at,
        )
    )
    asyncio.run(
        AssignmentService.verify_submission_evidence(
            20,
            submitted_at,
            seal["wax_seal_token"],
            [file_row],
        )
    )
    assert manifest_hash == seal["sha256_hash"]

    tampered = dict(file_row, sha256_hash="0" * 64)
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            AssignmentService.build_submission_manifest(
                [tampered],
                verify_contents=True,
            )
        )
    assert error.value.status_code == 409


def test_as10_submission_history_is_limited_to_owner_and_course_teacher(monkeypatch):
    identity = {
        "assignment_id": 7,
        "student_id": 15,
        "status": "SUBMITTED",
        "course_id": 3,
    }
    history = [{"version": 1, "event_type": "SUBMITTED"}]
    owner_session = FakeSession(FakeResult(identity), FakeResult(history))
    assert asyncio.run(
        AssignmentService.get_submission_history(
            20,
            {"user_id": 15, "role": "student"},
            owner_session,
        )
    ) == history

    with pytest.raises(HTTPException) as other_student:
        asyncio.run(
            AssignmentService.get_submission_history(
                20,
                {"user_id": 16, "role": "student"},
                FakeSession(FakeResult(identity)),
            )
        )
    assert other_student.value.status_code == 404

    with pytest.raises(HTTPException) as unsupported_role:
        asyncio.run(
            AssignmentService.get_submission_history(
                20,
                {"user_id": 99, "role": "admin"},
                FakeSession(),
            )
        )
    assert unsupported_role.value.status_code == 403

    async def allow_teacher(*args, **kwargs):
        return {"course_id": 3}

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow_teacher)
    teacher_session = FakeSession(FakeResult(identity), FakeResult(history))
    assert asyncio.run(
        AssignmentService.get_submission_history(
            20,
            {"user_id": 11, "role": "teacher"},
            teacher_session,
        )
    ) == history


def test_as11_historical_file_url_checks_hash_before_signing(monkeypatch):
    content = b"historical work"
    session = FakeSession(
        FakeResult({
            "file_name": "work.pdf",
            "file_size": len(content),
            "mime_type": "application/pdf",
            "sha256_hash": hashlib.sha256(content).hexdigest(),
            "storage_bucket": "private-course-files",
            "object_path": "private/history/key",
        })
    )
    monkeypatch.setattr(
        AssignmentService,
        "read_private_file",
        staticmethod(AsyncMock(return_value=content)),
    )
    signed = AsyncMock(return_value="https://storage.example/short-lived")
    monkeypatch.setattr(SupabaseStorage, "create_signed_url", staticmethod(signed))

    result = asyncio.run(
        AssignmentService.get_submission_history_file_url(
            20,
            1,
            0,
            {"user_id": 15, "role": "student"},
            session,
            download=True,
        )
    )
    assert result == {
        "url": "https://storage.example/short-lived",
        "expires_in": 300,
    }
    assert signed.await_args.kwargs["download_name"] == "work.pdf"

    bad_session = FakeSession(
        FakeResult({
            "file_name": "work.pdf",
            "file_size": len(content),
            "mime_type": "application/pdf",
            "sha256_hash": "0" * 64,
            "storage_bucket": "private-course-files",
            "object_path": "private/history/key",
        })
    )
    signed.reset_mock()
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            AssignmentService.get_submission_history_file_url(
                20,
                1,
                0,
                {"user_id": 15, "role": "student"},
                bad_session,
            )
        )
    assert error.value.status_code == 409
    signed.assert_not_awaited()

    with pytest.raises(HTTPException) as missing:
        asyncio.run(
            AssignmentService.get_submission_history_file_url(
                20,
                1,
                0,
                {"user_id": 15, "role": "student"},
                FakeSession(FakeResult(None)),
            )
        )
    assert missing.value.status_code == 404


def test_as12_delete_only_unsubmitted_files_and_keep_historical_objects(monkeypatch):
    deadline = future_time()
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(CourseService, "require_course_active", lambda row: None)
    delete_object = AsyncMock()
    monkeypatch.setattr(SupabaseStorage, "delete_object", delete_object)

    session = FakeSession(
        FakeResult({"assignment_id": 7}),
        FakeResult({
            "course_id": 3,
            "deadline": deadline,
            "status": "PUBLISHED",
            "is_active": True,
        }),
        FakeResult(None),
        FakeResult({"assignment_id": 7, "student_id": 15, "status": "UNSUBMITTED"}),
        FakeResult(now),
        FakeResult({
            "file_id": 4,
            "storage_bucket": "private-course-files",
            "storage_url": "private/object/key",
        }),
        FakeResult(True),
        FakeResult(None),
    )
    result = asyncio.run(
        AssignmentService.delete_submission_file(
            20,
            4,
            {"user_id": 15, "role": "student"},
            session,
        )
    )
    assert result == {"deleted": True, "file_id": 4}
    assert session.commits == 1
    delete_object.assert_not_awaited()

    submitted_session = FakeSession(
        FakeResult({"assignment_id": 7}),
        FakeResult({
            "course_id": 3,
            "deadline": deadline,
            "status": "PUBLISHED",
            "is_active": True,
        }),
        FakeResult(None),
        FakeResult({"assignment_id": 7, "student_id": 15, "status": "SUBMITTED"}),
    )
    with pytest.raises(HTTPException) as submitted:
        asyncio.run(
            AssignmentService.delete_submission_file(
                20,
                4,
                {"user_id": 15, "role": "student"},
                submitted_session,
            )
        )
    assert submitted.value.status_code == 409


def test_as13_teacher_submission_list_uses_latest_attempt_and_hides_unsubmitted_files(
    monkeypatch,
):
    async def allow_teacher(*args, **kwargs):
        return {"course_id": 3}

    attach_args = {}

    async def attach_files(submissions, session, **kwargs):
        attach_args.update(kwargs)
        return submissions

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow_teacher)
    monkeypatch.setattr(AssignmentService, "attach_submission_files", attach_files)
    rows = [
        {"submission_id": 20, "student_id": 15, "status": "UNSUBMITTED"},
        {"submission_id": 21, "student_id": 16, "status": "SUBMITTED"},
    ]
    session = FakeSession(
        FakeResult({"course_id": 3}),
        FakeResult(rows),
    )
    result = asyncio.run(
        AssignmentService.list_submissions(
            7,
            {"user_id": 11, "role": "teacher"},
            session,
        )
    )
    assert [item["submission_id"] for item in result] == [20, 21]
    assert "ORDER BY s.attempt_number DESC" in session.executed[1][0]
    assert attach_args["hide_unsubmitted_files"] is True

    async def deny_teacher(*args, **kwargs):
        raise HTTPException(status_code=403, detail="Course teacher required")

    monkeypatch.setattr(AssignmentService, "require_course_teacher", deny_teacher)
    with pytest.raises(HTTPException) as unauthorized:
        asyncio.run(
            AssignmentService.list_submissions(
                7,
                {"user_id": 12, "role": "teacher"},
                FakeSession(FakeResult({"course_id": 3})),
            )
        )
    assert unauthorized.value.status_code == 403


def test_as14_teacher_can_grade_submitted_work_with_valid_marks(monkeypatch):
    submitted = {
        "submission_id": 20,
        "assignment_id": 7,
        "student_id": 15,
        "status": "SUBMITTED",
        "course_id": 3,
        "total_marks": Decimal("20"),
        "marks_obtained": None,
        "submitted_at": datetime.now(timezone.utc),
        "wax_seal_token": "seal",
    }
    graded = {
        "submission_id": 20,
        "status": "GRADED",
        "submitted_at": submitted["submitted_at"],
        "wax_seal_token": "seal",
        "marks_obtained": Decimal("18"),
        "feedback": "Good work",
    }

    async def allow_teacher(*args, **kwargs):
        return {"course_id": 3}

    async def no_files(session, submission_ids):
        return {20: []}

    async def verify(*args, **kwargs):
        return None

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow_teacher)
    monkeypatch.setattr(AssignmentService, "fetch_submission_files", no_files)
    monkeypatch.setattr(AssignmentService, "verify_submission_evidence", verify)
    session = FakeSession(
        FakeResult(submitted),
        FakeResult(graded),
        FakeResult(None),
    )
    result = asyncio.run(
        AssignmentService.update_submission(
            20,
            SubmissionUpdate(marks_obtained=Decimal("18"), feedback="Good work"),
            {"user_id": 11, "role": "teacher"},
            session,
        )
    )
    assert result["status"] == "GRADED"
    assert result["marks_obtained"] == 18.0
    assert result["feedback"] == "Good work"
    assert session.commits == 1

    too_many_marks_session = FakeSession(FakeResult(submitted))
    with pytest.raises(HTTPException) as excessive:
        asyncio.run(
            AssignmentService.update_submission(
                20,
                SubmissionUpdate(marks_obtained=Decimal("21")),
                {"user_id": 11, "role": "teacher"},
                too_many_marks_session,
            )
        )
    assert excessive.value.status_code == 422

    with pytest.raises(HTTPException) as missing_marks:
        asyncio.run(
            AssignmentService.update_submission(
                20,
                SubmissionUpdate(feedback="Feedback only"),
                {"user_id": 11, "role": "teacher"},
                FakeSession(FakeResult(submitted)),
            )
        )
    assert missing_marks.value.status_code == 422

    unsubmitted = dict(submitted, status="UNSUBMITTED")
    with pytest.raises(HTTPException) as not_turned_in:
        asyncio.run(
            AssignmentService.update_submission(
                20,
                SubmissionUpdate(marks_obtained=Decimal("18")),
                {"user_id": 11, "role": "teacher"},
                FakeSession(FakeResult(unsubmitted)),
            )
        )
    assert not_turned_in.value.status_code == 409

    already_graded = dict(submitted, status="GRADED")
    with pytest.raises(HTTPException) as duplicate_grade:
        asyncio.run(
            AssignmentService.update_submission(
                20,
                SubmissionUpdate(marks_obtained=Decimal("18")),
                {"user_id": 11, "role": "teacher"},
                FakeSession(FakeResult(already_graded)),
            )
        )
    assert duplicate_grade.value.status_code == 409

    with pytest.raises(HTTPException) as student_grade:
        asyncio.run(
            AssignmentService.update_submission(
                20,
                SubmissionUpdate(marks_obtained=Decimal("18")),
                {"user_id": 15, "role": "student"},
                FakeSession(FakeResult(submitted)),
            )
        )
    assert student_grade.value.status_code == 403


def test_as15_legacy_override_requires_reason_and_records_audit(monkeypatch):
    submitted = {
        "submission_id": 20,
        "assignment_id": 7,
        "student_id": 15,
        "status": "SUBMITTED",
        "course_id": 3,
        "total_marks": Decimal("20"),
        "marks_obtained": None,
        "submitted_at": datetime.now(timezone.utc),
        "wax_seal_token": None,
    }
    graded = {
        "submission_id": 20,
        "status": "GRADED",
        "submitted_at": submitted["submitted_at"],
        "wax_seal_token": None,
        "marks_obtained": Decimal("16"),
        "feedback": "Legacy grade",
    }

    async def allow_teacher(*args, **kwargs):
        return {"course_id": 3}

    async def no_files(session, submission_ids):
        return {20: []}

    async def verify_legacy(files):
        return None

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow_teacher)
    monkeypatch.setattr(AssignmentService, "fetch_submission_files", no_files)
    monkeypatch.setattr(AssignmentService, "verify_legacy_submission_files", verify_legacy)
    session = FakeSession(
        FakeResult(submitted),
        FakeResult(None),
        FakeResult(graded),
        FakeResult(None),
        FakeResult(None),
    )
    result = asyncio.run(
        AssignmentService.update_submission(
            20,
            SubmissionUpdate(
                marks_obtained=Decimal("16"),
                feedback="Legacy grade",
                legacy_override=True,
                legacy_override_reason="Original seal is unavailable",
            ),
            {"user_id": 11, "role": "teacher"},
            session,
        )
    )
    assert result["legacy_override"] is True
    audit_query, audit_parameters = session.executed[3]
    assert "audit_legacy_assignment_grade" in audit_query
    assert audit_parameters["reason"] == "Original seal is unavailable"
    assert session.commits == 1

    sealed_session = FakeSession(FakeResult(dict(submitted, wax_seal_token="seal")))
    with pytest.raises(HTTPException) as sealed:
        asyncio.run(
            AssignmentService.update_submission(
                20,
                SubmissionUpdate(
                    marks_obtained=Decimal("16"),
                    legacy_override=True,
                    legacy_override_reason="Original seal is unavailable",
                ),
                {"user_id": 11, "role": "teacher"},
                sealed_session,
            )
        )
    assert sealed.value.status_code == 409
    assert sealed_session.commits == 0