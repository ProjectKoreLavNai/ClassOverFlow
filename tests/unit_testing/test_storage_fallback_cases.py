import asyncio

import pytest
from fastapi import HTTPException, status

from app.config import settings
from app.services.b2_storage import B2Storage
from app.services.storage import StorageService
from app.services.supabase_storage import ASSIGNMENT_STORAGE_BUCKET, SupabaseStorage


def test_storage_fallbacks_to_b2_only_on_supabase_capacity(monkeypatch):
    async def capacity_failure(*args, **kwargs):
        raise HTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail="Supabase Storage capacity is unavailable.",
        )

    async def b2_upload(object_key, content, content_type):
        return settings.b2_bucket_name

    monkeypatch.setattr(SupabaseStorage, "upload_object", staticmethod(capacity_failure))
    monkeypatch.setattr(B2Storage, "upload_object", staticmethod(b2_upload))

    stored = asyncio.run(
        StorageService.upload_object(
            ASSIGNMENT_STORAGE_BUCKET,
            "submissions/1/2/3/notes.pdf",
            b"pdf",
            "application/pdf",
        )
    )
    assert stored.provider == "b2"
    assert stored.bucket == settings.b2_bucket_name
    assert stored.object_key == "submissions/1/2/3/notes.pdf"


@pytest.mark.parametrize("error_status", [401, 403, 502, 504])
def test_storage_does_not_fallback_on_unrelated_supabase_errors(monkeypatch, error_status):
    async def unrelated_failure(*args, **kwargs):
        raise HTTPException(status_code=error_status, detail="unrelated")

    async def unexpected_b2(*args, **kwargs):
        raise AssertionError("B2 fallback must not be attempted")

    monkeypatch.setattr(SupabaseStorage, "upload_object", staticmethod(unrelated_failure))
    monkeypatch.setattr(B2Storage, "upload_object", staticmethod(unexpected_b2))

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            StorageService.upload_object(
                ASSIGNMENT_STORAGE_BUCKET,
                "submissions/1/2/3/notes.pdf",
                b"pdf",
                "application/pdf",
            )
        )
    assert exc.value.status_code == error_status


def test_storage_routes_existing_supabase_metadata_backward_compatibly(monkeypatch):
    async def supabase_download(bucket, object_key, max_bytes):
        assert bucket == "private-course-files"
        assert object_key == "old/file.pdf"
        return b"old-pdf"

    monkeypatch.setattr(SupabaseStorage, "download_object", staticmethod(supabase_download))

    content = asyncio.run(
        StorageService.download_object(
            "private-course-files",
            "old/file.pdf",
            1024,
        )
    )
    assert content == b"old-pdf"


def test_storage_routes_b2_metadata_to_b2(monkeypatch):
    b2_bucket = settings.b2_bucket_name
    assert b2_bucket

    async def b2_download(bucket, object_key, max_bytes):
        assert bucket == b2_bucket
        assert object_key == "submissions/1/2/3/notes.pdf"
        return b"b2-pdf"

    monkeypatch.setattr(B2Storage, "download_object", staticmethod(b2_download))

    content = asyncio.run(
        StorageService.download_object(
            b2_bucket,
            "submissions/1/2/3/notes.pdf",
            1024,
        )
    )
    assert content == b"b2-pdf"
