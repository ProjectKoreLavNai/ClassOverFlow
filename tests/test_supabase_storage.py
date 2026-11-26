import asyncio
import hashlib

import httpx
import pytest
from fastapi import HTTPException

from app.config import settings
from app.services.assignment_service import AssignmentService
from app.services.supabase_storage import ASSIGNMENT_STORAGE_BUCKET, SupabaseStorage


def configure_supabase(monkeypatch):
    monkeypatch.setattr(settings, "supabase_url", "https://project.supabase.co")
    monkeypatch.setattr(settings, "supabase_service_role_key", "server-only-test-key")


def test_upload_uses_private_bucket_and_server_credentials(monkeypatch):
    configure_supabase(monkeypatch)
    content = b"assignment bytes"

    def handle_request(request):
        assert request.method == "POST"
        assert str(request.url) == (
            "https://project.supabase.co/storage/v1/object/"
            "private-course-files/abc123.pdf"
        )
        assert request.headers["apikey"] == "server-only-test-key"
        assert request.headers["authorization"] == "Bearer server-only-test-key"
        assert request.headers["x-upsert"] == "false"
        assert request.content == content
        return httpx.Response(200, json={"Key": "private-course-files/abc123.pdf"})

    transport = httpx.MockTransport(handle_request)
    monkeypatch.setattr(
        SupabaseStorage,
        "_client",
        staticmethod(lambda: httpx.AsyncClient(transport=transport)),
    )

    asyncio.run(
        SupabaseStorage.upload_object(
            ASSIGNMENT_STORAGE_BUCKET,
            "abc123.pdf",
            content,
            "application/pdf",
        )
    )


def test_download_enforces_size_limit(monkeypatch):
    configure_supabase(monkeypatch)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=b"four"))
    monkeypatch.setattr(
        SupabaseStorage,
        "_client",
        staticmethod(lambda: httpx.AsyncClient(transport=transport)),
    )

    with pytest.raises(HTTPException, match="exceeds its recorded size"):
        asyncio.run(
            SupabaseStorage.download_object(
                ASSIGNMENT_STORAGE_BUCKET,
                "abc123.pdf",
                max_bytes=3,
            )
        )


def test_local_paths_and_traversal_are_rejected(monkeypatch):
    configure_supabase(monkeypatch)
    with pytest.raises(HTTPException, match="migrated to Supabase Storage"):
        SupabaseStorage._object_url(ASSIGNMENT_STORAGE_BUCKET, r"E:\api\private_submission_files\x.pdf")
    with pytest.raises(HTTPException, match="migrated to Supabase Storage"):
        SupabaseStorage._object_url(ASSIGNMENT_STORAGE_BUCKET, "../private/x.pdf")


def test_missing_supabase_configuration_returns_service_error(monkeypatch):
    monkeypatch.setattr(settings, "supabase_url", None)
    monkeypatch.setattr(settings, "supabase_service_role_key", None)
    with pytest.raises(HTTPException) as error:
        SupabaseStorage._object_url(ASSIGNMENT_STORAGE_BUCKET, "abc123.pdf")
    assert error.value.status_code == 503


def test_delete_removes_only_the_requested_bucket_object(monkeypatch):
    configure_supabase(monkeypatch)

    def handle_request(request):
        assert request.method == "DELETE"
        assert str(request.url) == (
            "https://project.supabase.co/storage/v1/object/private-course-files"
        )
        assert request.headers["authorization"] == "Bearer server-only-test-key"
        assert request.read() == b'{"prefixes":["abc123.pdf"]}'
        return httpx.Response(200, json={"message": "Successfully deleted"})

    transport = httpx.MockTransport(handle_request)
    monkeypatch.setattr(
        SupabaseStorage,
        "_client",
        staticmethod(lambda: httpx.AsyncClient(transport=transport)),
    )
    asyncio.run(SupabaseStorage.delete_object(ASSIGNMENT_STORAGE_BUCKET, "abc123.pdf"))


def test_submission_manifest_verifies_downloaded_object_hash(monkeypatch):
    content = b"verified submission"
    monkeypatch.setattr(
        SupabaseStorage,
        "download_object",
        staticmethod(lambda bucket, key, max_bytes: asyncio.sleep(0, result=content)),
    )
    files = [{
        "file_id": 1,
        "file_name": "work.pdf",
        "file_size": len(content),
        "storage_bucket": ASSIGNMENT_STORAGE_BUCKET,
        "storage_url": "abc123.pdf",
        "sha256_hash": hashlib.sha256(content).hexdigest(),
    }]

    manifest, manifest_hash = asyncio.run(
        AssignmentService.build_submission_manifest(files, verify_contents=True)
    )
    assert b'"sha256_hash":"' + hashlib.sha256(content).hexdigest().encode() + b'"' in manifest
    assert manifest_hash == hashlib.sha256(manifest).hexdigest()
