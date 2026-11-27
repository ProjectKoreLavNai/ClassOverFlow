from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class DeliveryResult:
    success: bool
    status_code: int | None = None
    error: str | None = None
    retryable: bool = True


class NotificationAdapter(ABC):
    """Adapter Pattern: uniform interface for external notification platforms."""

    platform_name: str

    @abstractmethod
    async def send(self, destination: str, payload: dict) -> DeliveryResult:
        """Deliver a formatted payload to the destination."""


class DiscordWebhookAdapter(NotificationAdapter):
    platform_name = "DISCORD"

    def __init__(self, timeout_seconds: float = 5.0):
        self.timeout_seconds = timeout_seconds

    async def send(self, destination: str, payload: dict) -> DeliveryResult:
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(destination, json=payload)
            if 200 <= response.status_code < 300:
                return DeliveryResult(success=True, status_code=response.status_code, retryable=False)

            retryable = response.status_code == 429 or response.status_code >= 500
            return DeliveryResult(
                success=False,
                status_code=response.status_code,
                error=f"Discord returned HTTP {response.status_code}",
                retryable=retryable,
            )
        except httpx.TimeoutException:
            return DeliveryResult(success=False, error="Discord request timed out", retryable=True)
        except httpx.HTTPError as exc:
            return DeliveryResult(success=False, error=f"Discord HTTP error: {exc}", retryable=True)


class UnsupportedPlatformAdapter(NotificationAdapter):
    """Placeholder adapter for upcoming platforms (Telegram, WhatsApp, Messenger)."""

    def __init__(self, platform_name: str):
        self.platform_name = platform_name.upper()

    async def send(self, destination: str, payload: dict) -> DeliveryResult:
        return DeliveryResult(
            success=False,
            error=f"{self.platform_name} integration is not enabled yet",
            retryable=False,
        )


def build_default_adapters() -> dict[str, NotificationAdapter]:
    return {
        "DISCORD": DiscordWebhookAdapter(),
        "TELEGRAM": UnsupportedPlatformAdapter("TELEGRAM"),
        "WHATSAPP": UnsupportedPlatformAdapter("WHATSAPP"),
        "MESSENGER": UnsupportedPlatformAdapter("MESSENGER"),
    }
