import asyncio
import logging
from urllib.parse import quote, urlsplit

from fastapi import HTTPException, status

from app.config import settings

logger = logging.getLogger(__name__)


class B2Storage:
    @staticmethod
    def _configuration() -> tuple[str, str, str, str, str]:
        endpoint = settings.b2_endpoint
        region = settings.b2_region
        bucket = settings.b2_bucket_name
        access_key = settings.b2_access_key_id
        secret_key = settings.b2_secret_access_key
        if not all((endpoint, region, bucket, access_key, secret_key)):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="B2 fallback storage is not configured on the server.",
            )
        parsed = urlsplit(endpoint)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="B2 fallback storage is not configured on the server.",
            )
        return endpoint.rstrip("/"), region, bucket, access_key, secret_key

    @staticmethod
    def _validate_object_key(object_key: str) -> None:
        if (
            not object_key
            or object_key.startswith("/")
            or "\\" in object_key
            or any(part in ("", ".", "..") for part in object_key.split("/"))
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Stored file location is invalid.",
            )

    @staticmethod
    def _client():
        import boto3
        from botocore.config import Config

        endpoint, region, _, access_key, secret_key = B2Storage._configuration()
        return boto3.client(
            "s3",
            endpoint_url=endpoint,
            region_name=region,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=Config(signature_version="s3v4", retries={"max_attempts": 1}),
        )

    @staticmethod
    async def upload_object(object_key: str, content: bytes, content_type: str) -> str:
        B2Storage._validate_object_key(object_key)
        _, _, bucket, _, _ = B2Storage._configuration()

        def upload() -> None:
            client = B2Storage._client()
            client.put_object(
                Bucket=bucket,
                Key=object_key,
                Body=content,
                ContentType=content_type,
            )

        try:
            await asyncio.to_thread(upload)
            return bucket
        except Exception as exc:
            logger.warning("B2 fallback upload failed", exc_info=False)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Fallback storage could not accept the file.",
            ) from exc

    @staticmethod
    async def download_object(
        bucket: str,
        object_key: str,
        max_bytes: int,
    ) -> bytes:
        _, _, configured_bucket, _, _ = B2Storage._configuration()
        if bucket != configured_bucket:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stored file location is invalid.")
        B2Storage._validate_object_key(object_key)

        def download() -> bytes:
            client = B2Storage._client()
            response = client.get_object(Bucket=bucket, Key=object_key)
            body = response["Body"]
            content = bytearray()
            while True:
                chunk = body.read(1024 * 1024)
                if not chunk:
                    break
                content.extend(chunk)
                if len(content) > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Stored file exceeds its recorded size limit.",
                    )
            return bytes(content)

        try:
            return await asyncio.to_thread(download)
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("B2 fallback download failed", exc_info=False)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Fallback storage could not provide the file.",
            ) from exc

    @staticmethod
    async def delete_object(bucket: str, object_key: str) -> None:
        _, _, configured_bucket, _, _ = B2Storage._configuration()
        if bucket != configured_bucket:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stored file location is invalid.")
        B2Storage._validate_object_key(object_key)

        def delete() -> None:
            client = B2Storage._client()
            client.delete_object(Bucket=bucket, Key=object_key)

        try:
            await asyncio.to_thread(delete)
        except Exception as exc:
            logger.warning("B2 fallback delete failed", exc_info=False)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Fallback storage could not delete the file.",
            ) from exc

    @staticmethod
    async def create_signed_url(
        bucket: str,
        object_key: str,
        *,
        expires_in: int = 60,
        download_name: str | None = None,
    ) -> str:
        if not 1 <= expires_in <= 600:
            raise ValueError("Signed URL lifetime must be between 1 and 600 seconds")
        _, _, configured_bucket, _, _ = B2Storage._configuration()
        if bucket != configured_bucket:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stored file location is invalid.")
        B2Storage._validate_object_key(object_key)

        def sign() -> str:
            client = B2Storage._client()
            params = {"Bucket": bucket, "Key": object_key}
            if download_name:
                params["ResponseContentDisposition"] = (
                    f"attachment; filename*=UTF-8''{quote(download_name, safe='')}"
                )
            return client.generate_presigned_url(
                "get_object",
                Params=params,
                ExpiresIn=expires_in,
            )

        try:
            return await asyncio.to_thread(sign)
        except Exception as exc:
            logger.warning("B2 fallback signed URL creation failed", exc_info=False)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Fallback storage could not create a download URL.",
            ) from exc
