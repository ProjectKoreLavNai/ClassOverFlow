from fastapi import HTTPException, status

from app.config import settings
from app.services.b2_storage import B2Storage
from app.services.supabase_storage import ASSIGNMENT_STORAGE_BUCKET, SupabaseStorage


class StoredObject:
    def __init__(self, provider: str, bucket: str, object_key: str) -> None:
        self.provider = provider
        self.bucket = bucket
        self.object_key = object_key


class StorageService:
    @staticmethod
    def provider_for_bucket(bucket: str | None) -> str:
        if settings.b2_bucket_name and bucket == settings.b2_bucket_name:
            return "b2"
        return "supabase"

    @staticmethod
    def is_capacity_error(exc: BaseException) -> bool:
        return isinstance(exc, HTTPException) and exc.status_code in (
            status.HTTP_413_CONTENT_TOO_LARGE,
            status.HTTP_507_INSUFFICIENT_STORAGE,
        )

    @staticmethod
    async def upload_object(
        bucket: str,
        object_key: str,
        content: bytes,
        content_type: str,
    ) -> StoredObject:
        try:
            await SupabaseStorage.upload_object(bucket, object_key, content, content_type)
            return StoredObject("supabase", bucket, object_key)
        except BaseException as exc:
            if not StorageService.is_capacity_error(exc):
                raise

        try:
            b2_bucket = await B2Storage.upload_object(object_key, content, content_type)
            return StoredObject("b2", b2_bucket, object_key)
        except HTTPException:
            raise

    @staticmethod
    async def download_object(
        bucket: str,
        object_key: str,
        max_bytes: int,
    ) -> bytes:
        if StorageService.provider_for_bucket(bucket) == "b2":
            return await B2Storage.download_object(bucket, object_key, max_bytes)
        return await SupabaseStorage.download_object(
            ASSIGNMENT_STORAGE_BUCKET if not bucket else bucket,
            object_key,
            max_bytes=max_bytes,
        )

    @staticmethod
    async def delete_object(bucket: str, object_key: str) -> None:
        if StorageService.provider_for_bucket(bucket) == "b2":
            await B2Storage.delete_object(bucket, object_key)
            return
        await SupabaseStorage.delete_object(
            ASSIGNMENT_STORAGE_BUCKET if not bucket else bucket,
            object_key,
        )

    @staticmethod
    async def create_signed_url(
        bucket: str,
        object_key: str,
        *,
        expires_in: int = 60,
        download_name: str | None = None,
    ) -> str:
        if StorageService.provider_for_bucket(bucket) == "b2":
            return await B2Storage.create_signed_url(
                bucket,
                object_key,
                expires_in=expires_in,
                download_name=download_name,
            )
        return await SupabaseStorage.create_signed_url(
            ASSIGNMENT_STORAGE_BUCKET if not bucket else bucket,
            object_key,
            expires_in=expires_in,
            download_name=download_name,
        )
