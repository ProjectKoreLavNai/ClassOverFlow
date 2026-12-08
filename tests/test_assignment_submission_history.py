import asyncio
import hashlib
import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.services.assignment_service import AssignmentService
from app.services.supabase_storage import SupabaseStorage


class FakeResult:
    def __init__(self, value):
        self.value = value

    def mappings(self):
        return self

    def one_or_none(self):
        return self.value

    def scalar_one(self):
        return self.value

    def scalar_one_or_none(self):
        return self.value


class FakeSession:
    def __init__(self, *results):
        self.results = list(results)
        self.executed = []

    async def execute(self, query, parameters=None):
        self.executed.append((str(query), parameters))
        return self.results.pop(0)


def test_student_can_read_only_their_own_submission_history():
    history = [{
        "version": 1,
        "event_type": "SUBMITTED",
        "event_at": "2026-12-01T00:00:00Z",
        "is_current": True,
        "files": [],
    }]
    session = FakeSession(
        FakeResult({
            "assignment_id": 10,
            "student_id": 5,
            "status": "SUBMITTED",
            "course_id": 20,
        }),
        FakeResult(history),
    )

    result = asyncio.run(AssignmentService.get_submission_history(
        42,
        {"role": "student", "user_id": 5},
        session,
    ))

    assert result == history
    assert len(session.executed) == 2
    assert "app_get_assignment_submission_history" in session.executed[1][0]


def test_student_cannot_read_another_students_submission_history():
    session = FakeSession(FakeResult({
        "assignment_id": 10,
        "student_id": 8,
        "status": "SUBMITTED",
        "course_id": 20,
    }))

    with pytest.raises(HTTPException) as error:
        asyncio.run(AssignmentService.get_submission_history(
            42,
            {"role": "student", "user_id": 5},
            session,
        ))

    assert error.value.status_code == 404
    assert len(session.executed) == 1


def test_historical_file_url_rejects_missing_or_unauthorized_file():
    session = FakeSession(FakeResult(None))

    with pytest.raises(HTTPException) as error:
        asyncio.run(AssignmentService.get_submission_history_file_url(
            42,
            1,
            0,
            {"role": "student", "user_id": 5},
            session,
        ))

    assert error.value.status_code == 404


@pytest.mark.parametrize(
    ("download", "expected_download_name"),
    [(False, None), (True, "work.pdf")],
)
def test_historical_file_url_verifies_hash_before_signing(
    monkeypatch,
    download,
    expected_download_name,
):
    content = b"historical submission"
    expected_hash = hashlib.sha256(content).hexdigest()
    session = FakeSession(FakeResult({
        "file_name": "work.pdf",
        "file_size": len(content),
        "mime_type": "application/pdf",
        "sha256_hash": expected_hash,
        "storage_bucket": "private-course-files",
        "object_path": "internal/object/key",
    }))
    signing_args = {}

    async def read_private_file(_):
        return content

    async def create_signed_url(bucket, path, *, expires_in, download_name):
        signing_args.update({
            "bucket": bucket,
            "path": path,
            "expires_in": expires_in,
            "download_name": download_name,
        })
        return "https://storage.example/signed?token=short-lived"

    monkeypatch.setattr(AssignmentService, "read_private_file", staticmethod(read_private_file))
    monkeypatch.setattr(SupabaseStorage, "create_signed_url", staticmethod(create_signed_url))
    result = asyncio.run(AssignmentService.get_submission_history_file_url(
        42,
        1,
        0,
        {"role": "student", "user_id": 5},
        session,
        download=download,
    ))

    assert result == {
        "url": "https://storage.example/signed?token=short-lived",
        "expires_in": 300,
    }
    assert signing_args == {
        "bucket": "private-course-files",
        "path": "internal/object/key",
        "expires_in": 300,
        "download_name": expected_download_name,
    }
    assert "object_path" not in result


def test_historical_file_url_rejects_integrity_mismatch_before_signing(monkeypatch):
    session = FakeSession(FakeResult({
        "file_name": "work.pdf",
        "file_size": 5,
        "mime_type": "application/pdf",
        "sha256_hash": "0" * 64,
        "storage_bucket": "private-course-files",
        "object_path": "internal/object/key",
    }))

    async def read_private_file(_):
        return b"other"

    monkeypatch.setattr(AssignmentService, "read_private_file", staticmethod(read_private_file))
    with pytest.raises(HTTPException) as error:
        asyncio.run(AssignmentService.get_submission_history_file_url(
            42,
            1,
            0,
            {"role": "student", "user_id": 5},
            session,
        ))

    assert error.value.status_code == 409


def test_history_migration_uses_existing_tables_only():
    migration_path = (
        Path(__file__).parents[1]
        / "app"
        / "db"
        / "migrations"
        / "020_assignment_submission_history.sql"
    )
    migration = migration_path.read_text(encoding="utf-8")

    assert re.search(r"\bCREATE\s+TABLE\b", migration, flags=re.IGNORECASE) is None
    assert "public.audit_logs" in migration
    assert "s.attempt_number" not in migration
    assert "v_submitted_at > v_deadline" in migration
    assert "clock_timestamp() > v_deadline" not in migration
    assert "REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.audit_logs FROM classoverflow_app;" in migration
    assert "'object_path'," in migration
    assert "'storage_url'," not in migration
    assert "app_get_assignment_submission_history" in migration


def test_storage_signed_urls_are_short_lived_and_same_origin(monkeypatch):
    class FakeResponse:
        is_success = True
        status_code = 200

        @staticmethod
        def json():
            return {"signedURL": "/object/sign/private-course-files/work.pdf?token=temporary"}

    class FakeClient:
        def __init__(self):
            self.request = None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def post(self, url, *, headers, json):
            self.request = {"url": url, "headers": headers, "json": json}
            return FakeResponse()

    client = FakeClient()
    monkeypatch.setattr(
        SupabaseStorage,
        "_configuration",
        staticmethod(lambda: ("https://storage.example", "service-role-key")),
    )
    monkeypatch.setattr(SupabaseStorage, "_client", staticmethod(lambda: client))

    signed_url = asyncio.run(SupabaseStorage.create_signed_url(
        "private-course-files",
        "work.pdf",
        expires_in=60,
        download_name="final work.pdf",
    ))

    assert signed_url == (
        "https://storage.example/storage/v1/object/sign/"
        "private-course-files/work.pdf?token=temporary&download=final+work.pdf"
    )
    assert client.request["json"] == {"expiresIn": 60}
