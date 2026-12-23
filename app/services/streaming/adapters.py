from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx
from fastapi import HTTPException

from app.config import settings
from app.core.http_clients import streaming_http
from app.services.email_otp_service import EmailOtpService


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


class DiscordBotAdapter(NotificationAdapter):
    """Posts as the ClassOverFlow bot to a server channel or a personal chat, given the channel id."""

    platform_name = "DISCORD"
    _API_URL = "https://discord.com/api/v10"
    _NOT_REACHABLE = (
        "The ClassOverFlow bot cannot message you. Join a Discord server that has the bot, "
        "allow direct messages from that server, and try again."
    )
    _NO_CHANNEL_ACCESS = (
        "The ClassOverFlow bot cannot post in that channel. Add the bot to the server, then allow it "
        "to View Channel, Send Messages and Embed Links there."
    )
    _BOT_ERRORS = {
        10003: _NO_CHANNEL_ACCESS,
        50001: _NO_CHANNEL_ACCESS,
        50008: "Choose a text channel.",
        50013: _NO_CHANNEL_ACCESS,
        50007: _NOT_REACHABLE,
        50278: _NOT_REACHABLE,
        10013: "Discord does not know that user ID. Copy it again from your Discord profile.",
        40003: "Discord is limiting new chats right now. Try again in a few minutes.",
    }

    def __init__(self, timeout_seconds: float = 5.0):
        self.timeout_seconds = timeout_seconds
        # Every message goes through one bot, which Discord caps at 50 requests a second.
        self._bot_slots = asyncio.Semaphore(5)
        self._invite_url: str | None = None

    @staticmethod
    def _bot_headers() -> dict[str, str]:
        token = (settings.discord_bot_token or "").strip()
        if not token:
            raise ValueError("Discord is not set up on this website yet.")
        # Discord requires this User-Agent format from bots.
        return {
            "Authorization": f"Bot {token}",
            "User-Agent": "DiscordBot (https://docs.discord.com, 1.0)",
        }

    @classmethod
    def _error(cls, response: httpx.Response) -> str:
        try:
            code = response.json().get("code")
        except (ValueError, AttributeError):
            code = None
        return cls._BOT_ERRORS.get(code) or f"Discord returned HTTP {response.status_code}"

    async def get_invite_url(self) -> str:
        """Return the link that adds this bot to a Discord server."""
        if self._invite_url is None:
            headers = self._bot_headers()
            try:
                async with streaming_http.borrow() as client:
                    response = await client.get(
                        f"{self._API_URL}/applications/@me", headers=headers, timeout=self.timeout_seconds
                    )
            except httpx.HTTPError as exc:
                raise ValueError("Could not reach Discord. Try again shortly.") from exc
            if response.status_code >= 400:
                raise ValueError(self._error(response))
            # 19456 = View Channel, Send Messages and Embed Links.
            self._invite_url = (
                "https://discord.com/oauth2/authorize"
                f"?client_id={response.json()['id']}&scope=bot&permissions=19456"
            )
        return self._invite_url

    async def open_direct_message(self, user_id: str) -> str:
        """Return the id of the bot's chat with this user, creating the chat if needed.

        Called once, when a student links. Discord blocks bots that keep opening chats, so
        notifications reuse the saved id.
        """
        headers = self._bot_headers()
        try:
            async with streaming_http.borrow() as client:
                response = await client.post(
                    f"{self._API_URL}/users/@me/channels",
                    headers=headers,
                    json={"recipient_id": user_id},
                    timeout=self.timeout_seconds,
                )
        except httpx.HTTPError as exc:
            raise ValueError("Could not reach Discord. Try again shortly.") from exc
        if response.status_code >= 400:
            raise ValueError(self._error(response))
        return str(response.json()["id"])

    async def send(self, destination: str, payload: dict) -> DeliveryResult:
        try:
            headers = self._bot_headers()
        except ValueError as exc:
            return DeliveryResult(success=False, error=str(exc), retryable=False)
        async with self._bot_slots:
            return await self._post(f"{self._API_URL}/channels/{destination}/messages", headers, payload)

    async def _post(self, url: str, headers: dict[str, str], payload: dict) -> DeliveryResult:
        try:
            async with streaming_http.borrow() as client:
                response = await client.post(
                    url, headers=headers, json=payload, timeout=self.timeout_seconds
                )
            if 200 <= response.status_code < 300:
                return DeliveryResult(success=True, status_code=response.status_code, retryable=False)

            retryable = response.status_code == 429 or response.status_code >= 500
            return DeliveryResult(
                success=False,
                status_code=response.status_code,
                error=self._error(response),
                retryable=retryable,
            )
        except httpx.TimeoutException:
            return DeliveryResult(success=False, error="Discord request timed out", retryable=True)
        except httpx.HTTPError as exc:
            return DeliveryResult(success=False, error=f"Discord HTTP error: {exc}", retryable=True)


class TelegramBotAdapter(NotificationAdapter):
    """Telegram Bot API adapter using sendMessage and getUpdates for 1-click linking."""

    platform_name = "TELEGRAM"

    def __init__(self, timeout_seconds: float = 6.0):
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def _bot_url(method: str) -> str:
        token = (settings.telegram_bot_token or "").strip()
        if not token:
            raise ValueError(
                "Telegram bot is not configured on the server (set TELEGRAM_BOT_TOKEN in .env)."
            )
        return f"https://api.telegram.org/bot{token}/{method}"

    async def send(self, destination: str, payload: dict) -> DeliveryResult:
        try:
            url = self._bot_url("sendMessage")
        except ValueError as exc:
            return DeliveryResult(success=False, error=str(exc), retryable=False)

        request_body = {**payload, "chat_id": destination.strip()}
        try:
            async with streaming_http.borrow() as client:
                response = await client.post(url, json=request_body, timeout=self.timeout_seconds)
            if 200 <= response.status_code < 300:
                data = response.json()
                if data.get("ok", True):
                    return DeliveryResult(success=True, status_code=response.status_code, retryable=False)
                return DeliveryResult(
                    success=False,
                    status_code=response.status_code,
                    error=data.get("description") or "Telegram API rejected message",
                    retryable=False,
                )

            retryable = response.status_code == 429 or response.status_code >= 500
            description = None
            try:
                description = response.json().get("description")
            except Exception:
                description = None
            if response.status_code == 403:
                description = (
                    "Telegram bot cannot message this user yet. "
                    "Open the bot in Telegram and press Start first."
                )
            return DeliveryResult(
                success=False,
                status_code=response.status_code,
                error=description or f"Telegram returned HTTP {response.status_code}",
                retryable=retryable,
            )
        except httpx.TimeoutException:
            return DeliveryResult(success=False, error="Telegram API request timed out", retryable=True)
        except httpx.HTTPError as exc:
            return DeliveryResult(success=False, error=f"Telegram HTTP error: {exc}", retryable=True)

    async def get_bot_username(self) -> str:
        configured = (settings.telegram_bot_username or "").strip().lstrip("@")
        if configured:
            return configured
        url = self._bot_url("getMe")
        async with streaming_http.borrow() as client:
            response = await client.get(url, timeout=self.timeout_seconds)
        data = response.json() if response.content else {}
        username = ((data.get("result") or {}).get("username") or "").strip().lstrip("@")
        if response.status_code >= 400 or not username:
            raise ValueError(
                data.get("description") or "Could not determine Telegram bot username; set TELEGRAM_BOT_USERNAME in .env."
            )
        return username

    async def find_chat_id_for_start_code(self, link_code: str) -> str | None:
        url = self._bot_url("getUpdates")
        async with streaming_http.borrow() as client:
            response = await client.get(
                url,
                params={"limit": 100, "allowed_updates": '["message"]'},
                timeout=self.timeout_seconds,
            )
        if response.status_code >= 400:
            detail = None
            try:
                detail = response.json().get("description")
            except Exception:
                detail = None
            raise ValueError(detail or f"Telegram getUpdates returned HTTP {response.status_code}")

        data = response.json()
        updates = data.get("result") or []
        for update in reversed(updates):
            msg = update.get("message") or {}
            text = (msg.get("text") or "").strip()
            parts = text.split()
            if len(parts) >= 2 and parts[0].startswith("/start") and parts[1] == link_code:
                chat_id = (msg.get("chat") or {}).get("id")
                if chat_id is not None:
                    return str(chat_id)
        return None


class WhatsAppCloudAdapter(NotificationAdapter):
    """Meta WhatsApp Cloud API adapter."""

    platform_name = "WHATSAPP"
    # Meta reports these rate limits with HTTP 400, so the status code alone is not enough.
    _RATE_LIMIT_CODES = {4, 80007, 130429, 131056}

    def __init__(self, timeout_seconds: float = 10.0):
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def _request_target(path: str = "") -> tuple[str, dict[str, str]]:
        token = (settings.whatsapp_access_token or "").strip()
        number_id = (settings.whatsapp_phone_number_id or "").strip()
        if not token or not number_id:
            raise ValueError("WhatsApp is not configured on the server.")
        return (
            f"https://graph.facebook.com/{settings.whatsapp_api_version}/{number_id}{path}",
            {"Authorization": f"Bearer {token}"},
        )

    @staticmethod
    def _error(response: httpx.Response) -> dict:
        try:
            error = response.json().get("error")
        except (ValueError, AttributeError):
            error = None
        return error if isinstance(error, dict) else {}

    async def send(self, destination: str, payload: dict) -> DeliveryResult:
        try:
            url, headers = self._request_target("/messages")
        except ValueError as exc:
            return DeliveryResult(success=False, error=str(exc), retryable=False)
        try:
            async with streaming_http.borrow() as client:
                response = await client.post(
                    url,
                    headers=headers,
                    json={**payload, "to": destination},
                    timeout=self.timeout_seconds,
                )
        except httpx.HTTPError as exc:
            # After any other failure Meta may already have the message; retrying could send it twice.
            return DeliveryResult(
                success=False,
                error=f"WhatsApp HTTP error: {type(exc).__name__}",
                retryable=isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)),
            )
        code = response.status_code
        if 200 <= code < 300:
            return DeliveryResult(success=True, status_code=code, retryable=False)
        error = self._error(response)
        return DeliveryResult(
            success=False,
            status_code=code,
            error=error.get("message") or f"WhatsApp returned HTTP {code}",
            retryable=code == 429 or code >= 500 or error.get("code") in self._RATE_LIMIT_CODES,
        )

    async def get_business_number(self) -> str:
        """Return the sending number as digits, ready for a wa.me link."""
        url, headers = self._request_target()
        try:
            async with streaming_http.borrow() as client:
                response = await client.get(
                    url,
                    headers=headers,
                    params={"fields": "display_phone_number"},
                    timeout=self.timeout_seconds,
                )
        except httpx.HTTPError as exc:
            raise ValueError("Could not reach WhatsApp. Try again shortly.") from exc
        if response.status_code >= 400:
            raise ValueError(
                self._error(response).get("message")
                or f"WhatsApp returned HTTP {response.status_code}"
            )
        number = "".join(filter(str.isdigit, response.json().get("display_phone_number") or ""))
        if not number:
            raise ValueError("WhatsApp did not return the sending phone number.")
        return number


class EmailAdapter(NotificationAdapter):
    """Sends one separate email to each address in a comma-separated destination."""

    platform_name = "EMAIL"

    async def send(self, destination: str, payload: dict) -> DeliveryResult:
        try:
            await EmailOtpService.send_batch(
                [(email, payload["subject"], payload["html"]) for email in destination.split(",")]
            )
        except HTTPException as exc:
            return DeliveryResult(success=False, error=str(exc.detail), retryable=False)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            return DeliveryResult(
                success=False,
                status_code=code,
                error=f"Brevo returned HTTP {code}",
                retryable=code == 429 or code >= 500,
            )
        except httpx.HTTPError as exc:
            # After any other failure Brevo may already have the emails; retrying could send them twice.
            return DeliveryResult(
                success=False,
                error=f"Brevo HTTP error: {type(exc).__name__}",
                retryable=isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)),
            )
        return DeliveryResult(success=True, retryable=False)


def build_default_adapters() -> dict[str, NotificationAdapter]:
    return {
        "DISCORD": DiscordBotAdapter(),
        "TELEGRAM": TelegramBotAdapter(),
        "EMAIL": EmailAdapter(),
        "WHATSAPP": WhatsAppCloudAdapter(),
    }
