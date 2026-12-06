"""Shared outbound HTTP clients.

Creating a new ``httpx.AsyncClient`` for every call (the old pattern) means every request to
Supabase Storage, Discord or Telegram pays a fresh DNS lookup + TCP connect + TLS handshake,
which is typically 100-400 ms before a single byte of real work is sent. A shared client keeps
connections alive and reuses them.

httpx clients are bound to the event loop they were first used on, so one client is kept per
running loop (tests start a new loop per ``asyncio.run``; production has a single loop).
"""

from __future__ import annotations

import asyncio
import weakref
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx


class SharedAsyncClient:
    def __init__(self, **client_kwargs: Any):
        self._client_kwargs = client_kwargs
        self._clients: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = (
            weakref.WeakKeyDictionary()
        )

    def get(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        client = self._clients.get(loop)
        if client is None or client.is_closed:
            # Looked up at call time so tests that patch httpx.AsyncClient still take effect.
            client = httpx.AsyncClient(**self._client_kwargs)
            self._clients[loop] = client
        return client

    @asynccontextmanager
    async def borrow(self) -> AsyncIterator[httpx.AsyncClient]:
        """``async with`` access that leaves the shared client open afterwards."""
        yield self.get()

    async def aclose(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        client = self._clients.pop(loop, None)
        if client is not None and not client.is_closed:
            await client.aclose()


_KEEPALIVE_LIMITS = httpx.Limits(max_connections=50, max_keepalive_connections=20, keepalive_expiry=60)

# Supabase Storage uploads/downloads (private submission files and attachments).
storage_http = SharedAsyncClient(timeout=60.0, limits=_KEEPALIVE_LIMITS)
# Discord webhooks and the Telegram Bot API (per-request timeouts are passed on each call).
streaming_http = SharedAsyncClient(timeout=10.0, limits=_KEEPALIVE_LIMITS)


async def close_shared_clients() -> None:
    await storage_http.aclose()
    await streaming_http.aclose()
