import re

from fastapi import HTTPException, status
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import JSONResponse

from app.config import settings

# Stored files (PDF, PNG, DOCX, ZIP) are already compressed. Gzipping them again only blocks the
# event loop, which delays every other user's request.
_FILE_DOWNLOAD_PATH = re.compile(
    r"^/api/v1/(materials/\d+/files/\d+/download"
    r"|assignments/\d+/attachments/\d+"
    r"|submissions/\d+/(file|files/\d+))$"
)

MAX_BODY_BYTES = 5 * 1024 * 1024
# Multipart framing around the files needs a little room on top of the files themselves.
MAX_UPLOAD_BYTES = settings.assignment_max_total_file_size_bytes + 5 * 1024 * 1024


class DownloadAwareGZipMiddleware:
    def __init__(self, app, *, minimum_size: int = 1000) -> None:
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and _FILE_DOWNLOAD_PATH.match(scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        await self.gzip(scope, receive, send)


class BodySizeLimitMiddleware:
    """Refuse oversized bodies before they fill memory, including ones with no Content-Length."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        is_upload = headers.get("content-type", "").lower().startswith("multipart/form-data")
        limit = MAX_UPLOAD_BYTES if is_upload else MAX_BODY_BYTES
        detail = f"Request is larger than the {limit // (1024 * 1024)} MB limit"
        length = headers.get("content-length", "")
        if length.isdigit() and int(length) > limit:
            response = JSONResponse({"error": detail}, status_code=status.HTTP_413_CONTENT_TOO_LARGE)
            await response(scope, receive, send)
            return

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail)
            return message

        await self.app(scope, limited_receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "no-referrer")
                if scope["path"].startswith("/api/"):
                    # Marks and files must not stay in a shared computer's browser cache.
                    headers.setdefault("Cache-Control", "no-store")
                if settings.environment.casefold() == "production":
                    headers.setdefault("Strict-Transport-Security", "max-age=31536000")
            await send(message)

        await self.app(scope, receive, send_with_headers)
