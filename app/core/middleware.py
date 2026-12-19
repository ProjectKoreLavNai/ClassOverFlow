from starlette.middleware.gzip import GZipMiddleware


class DownloadAwareGZipMiddleware:
    def __init__(self, app, *, minimum_size: int = 1000) -> None:
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope, receive, send) -> None:
        path = scope.get("path", "")
        if scope["type"] == "http" and path.startswith("/api/v1/materials/") and path.endswith("/download"):
            await self.app(scope, receive, send)
            return
        await self.gzip(scope, receive, send)
