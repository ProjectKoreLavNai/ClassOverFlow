import logging
from urllib.parse import quote, urlsplit

import httpx
from fastapi import HTTPException, status

from app.config import settings
from app.core.http_clients import storage_http

logger = logging.getLogger(__name__)

ASSIGNMENT_STORAGE_BUCKET = "private-course-files"


class SupabaseStorage:
    @staticmethod
    def _configuration() -> tuple[str, str]:
        supabase_url = settings.supabase_url
        service_role_key = settings.supabase_service_role_key
        if not supabase_url or not service_role_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Supabase Storage is not configured on the server.",
            )
        parsed_url = urlsplit(supabase_url)
        if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Supabase Storage is not configured on the server.",
            )
        return supabase_url.rstrip("/"), service_role_key

    @staticmethod
    def _client():
        # Reuses one keep-alive connection pool instead of a new TLS handshake per file.
        return storage_http.borrow()

    @staticmethod
    def _object_url(bucket: str, object_key: str) -> str:
        if (
            bucket != ASSIGNMENT_STORAGE_BUCKET
            or not object_key
            or object_key.startswith("/")
            or "\\" in object_key
            or any(part in ("", ".", "..") for part in object_key.split("/"))
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Stored file location is invalid; existing local files must be migrated to Supabase Storage.",
            )
        supabase_url, _ = SupabaseStorage._configuration()
        return (
            f"{supabase_url}/storage/v1/object/"
            f"{quote(bucket, safe='')}/{quote(object_key, safe='/')}"
        )

    @staticmethod
    def _headers(service_role_key: str, content_type: str | None = None) -> dict[str, str]:
        headers = {
            "apikey": service_role_key,
            "Authorization": f"Bearer {service_role_key}",
        }
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    @staticmethod
    async def upload_object(
        bucket: str,
        object_key: str,
        content: bytes,
        content_type: str,
    ) -> None:
        object_url = SupabaseStorage._object_url(bucket, object_key)
        _, service_role_key = SupabaseStorage._configuration()
        headers = SupabaseStorage._headers(service_role_key, content_type)
        headers["x-upsert"] = "false"
        await SupabaseStorage._request(
            "upload",
            "POST",
            object_url,
            headers,
            content=content,
        )

    @staticmethod
    async def download_object(
        bucket: str,
        object_key: str,
        max_bytes: int,
    ) -> bytes:
        object_url = SupabaseStorage._object_url(bucket, object_key)
        _, service_role_key = SupabaseStorage._configuration()
        headers = SupabaseStorage._headers(service_role_key)
        try:
            async with SupabaseStorage._client() as client:
                async with client.stream("GET", object_url, headers=headers) as response:
                    if not response.is_success:
                        SupabaseStorage._raise_response_error("download", response.status_code)
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > max_bytes:
                            raise HTTPException(
                                status_code=status.HTTP_409_CONFLICT,
                                detail="Stored file exceeds its recorded size limit.",
                            )
                    return bytes(content)
        except httpx.TimeoutException as exc:
            logger.warning("Supabase Storage download timed out")
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Supabase Storage did not respond in time.",
            ) from exc
        except httpx.RequestError as exc:
            logger.exception("Supabase Storage download failed")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Supabase Storage is temporarily unavailable.",
            ) from exc

    @staticmethod
    async def delete_object(bucket: str, object_key: str) -> None:
        if (
            bucket != ASSIGNMENT_STORAGE_BUCKET
            or not object_key
            or object_key.startswith("/")
            or "\\" in object_key
            or any(part in ("", ".", "..") for part in object_key.split("/"))
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Stored file location is invalid.",
            )
        supabase_url, service_role_key = SupabaseStorage._configuration()
        object_url = (
            f"{supabase_url}/storage/v1/object/"
            f"{quote(bucket, safe='')}"
        )
        await SupabaseStorage._request(
            "delete",
            "DELETE",
            object_url,
            SupabaseStorage._headers(service_role_key, "application/json"),
            json={"prefixes": [object_key]},
        )

    @staticmethod
    async def _request(
        operation: str,
        method: str,
        url: str,
        headers: dict[str, str],
        *,
        content: bytes | None = None,
        json: dict[str, list[str]] | None = None,
    ) -> None:
        try:
            async with SupabaseStorage._client() as client:
                response = await client.request(
                    method,
                    url,
                    headers=headers,
                    content=content,
                    json=json,
                )
        except httpx.TimeoutException as exc:
            logger.warning("Supabase Storage %s timed out", operation)
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Supabase Storage did not respond in time.",
            ) from exc
        except httpx.RequestError as exc:
            logger.exception("Supabase Storage %s failed", operation)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Supabase Storage is temporarily unavailable.",
            ) from exc
        if not response.is_success and not (
            operation == "delete" and response.status_code == status.HTTP_404_NOT_FOUND
        ):
            SupabaseStorage._raise_response_error(operation, response.status_code)

    @staticmethod
    def _raise_response_error(operation: str, response_status: int) -> None:
        logger.error(
            "Supabase Storage %s returned HTTP %s",
            operation,
            response_status,
        )
        if response_status == status.HTTP_404_NOT_FOUND:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Private file is unavailable in Supabase Storage.",
            )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Supabase Storage rejected the file operation.",
        )
