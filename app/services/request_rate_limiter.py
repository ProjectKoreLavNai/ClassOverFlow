from __future__ import annotations

from collections import deque
import hashlib
import hmac
import threading
import time

from fastapi import HTTPException, status

from app.config import settings

_MAX_RATE_LIMIT_BUCKETS = 10_000
_RATE_LIMIT_BUCKETS: dict[str, tuple[int, deque[float]]] = {}
_RATE_LIMIT_LOCK = threading.Lock()


class RequestRateLimiter:
    @staticmethod
    async def enforce(
        *,
        action: str,
        principal: str,
        max_requests: int,
        window_seconds: int,
    ) -> None:
        bucket_key = hmac.new(
            settings.jwt_secret_key.encode("utf-8"),
            f"auth:{action}:{principal}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        now = time.monotonic()
        with _RATE_LIMIT_LOCK:
            bucket = _RATE_LIMIT_BUCKETS.get(bucket_key)
            if bucket is None:
                if len(_RATE_LIMIT_BUCKETS) >= _MAX_RATE_LIMIT_BUCKETS:
                    expired_keys = [
                        key
                        for key, (bucket_window, timestamps) in _RATE_LIMIT_BUCKETS.items()
                        if not timestamps or now - timestamps[-1] >= bucket_window
                    ]
                    for key in expired_keys:
                        del _RATE_LIMIT_BUCKETS[key]
                if len(_RATE_LIMIT_BUCKETS) >= _MAX_RATE_LIMIT_BUCKETS:
                    raise RequestRateLimiter._rate_limit_error(window_seconds)
                bucket = (window_seconds, deque())
                _RATE_LIMIT_BUCKETS[bucket_key] = bucket

            bucket_window, timestamps = bucket
            while timestamps and now - timestamps[0] >= bucket_window:
                timestamps.popleft()
            if len(timestamps) >= max_requests:
                raise RequestRateLimiter._rate_limit_error(window_seconds)
            timestamps.append(now)

    @staticmethod
    async def enforce_user(action: str, user: dict, *, max_requests: int) -> None:
        """Per-minute cap for one signed-in user on routes that cost money or send messages."""
        await RequestRateLimiter.enforce(
            action=action,
            principal=f"user:{user['user_id']}",
            max_requests=max_requests,
            window_seconds=60,
        )

    @staticmethod
    def _rate_limit_error(window_seconds: int) -> HTTPException:
        return HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Try again shortly.",
            headers={"Retry-After": str(window_seconds)},
        )
