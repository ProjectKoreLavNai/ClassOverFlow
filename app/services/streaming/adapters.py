from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx

from app.config import settings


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


class WhatsAppCloudAdapter(NotificationAdapter):
    """Meta WhatsApp Cloud API adapter."""

    platform_name = "WHATSAPP"

    def __init__(self, timeout_seconds: float = 8.0):
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def _extract_meta_error(response: httpx.Response) -> str:
        try:
            body = response.json()
            err = body.get("error") or {}
            code = err.get("code")
            msg = err.get("message") or response.text
            if code == 131030:
                return "Recipient phone number is not in Meta's test allowlist (add it in Meta Developer API Setup)."
            if code in (131047, 131026):
                return (
                    "WhatsApp 24-hour session window is closed for this recipient. "
                    "Send a message (e.g. 'hi') to the WhatsApp test number first, or configure a template."
                )
            return f"Meta WhatsApp API error ({code or response.status_code}): {msg}"
        except Exception:
            return f"WhatsApp API returned HTTP {response.status_code}"

    async def send(self, destination: str, payload: dict) -> DeliveryResult:
        token = (settings.whatsapp_access_token or "").strip()
        phone_number_id = (settings.whatsapp_phone_number_id or "").strip()
        if not token or not phone_number_id:
            return DeliveryResult(
                success=False,
                error=(
                    "WhatsApp Cloud API is not configured on the server "
                    "(set WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID in .env)."
                ),
                retryable=False,
            )

        version = (settings.whatsapp_api_version or "v21.0").strip()
        url = f"https://graph.facebook.com/{version}/{phone_number_id}/messages"
        recipient_digits = destination.strip().lstrip("+")
        request_body = {**payload, "to": recipient_digits}

        # Optional template mode for notifications outside the 24h customer-service window
        if (
            settings.whatsapp_template_name
            and payload.get("type") == "text"
            and not payload.get("text", {}).get("body", "").startswith("*ClassOverFlow Verification Code:*")
        ):
            request_body = {
                "messaging_product": "whatsapp",
                "to": recipient_digits,
                "type": "template",
                "template": {
                    "name": settings.whatsapp_template_name.strip(),
                    "language": {"code": settings.whatsapp_template_language or "en_US"},
                },
            }

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(url, json=request_body, headers=headers)
            if 200 <= response.status_code < 300:
                return DeliveryResult(success=True, status_code=response.status_code, retryable=False)

            retryable = response.status_code == 429 or response.status_code >= 500
            return DeliveryResult(
                success=False,
                status_code=response.status_code,
                error=self._extract_meta_error(response),
                retryable=retryable,
            )
        except httpx.TimeoutException:
            return DeliveryResult(success=False, error="WhatsApp API request timed out", retryable=True)
        except httpx.HTTPError as exc:
            return DeliveryResult(success=False, error=f"WhatsApp HTTP error: {exc}", retryable=True)


class UnsupportedPlatformAdapter(NotificationAdapter):
    """Placeholder adapter for upcoming platforms (Telegram, Messenger)."""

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
        "WHATSAPP": WhatsAppCloudAdapter(),
        "TELEGRAM": UnsupportedPlatformAdapter("TELEGRAM"),
        "MESSENGER": UnsupportedPlatformAdapter("MESSENGER"),
    }
