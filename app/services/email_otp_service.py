from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from email.message import EmailMessage

import httpx
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.http_clients import streaming_http
from app.repositories.in_memory_store import InMemoryStore
from app.repositories.user_repository import UserRepository

logger = logging.getLogger(__name__)


class EmailOtpService:
    @staticmethod
    async def registration_email_is_verified(
        email: str,
        session: AsyncSession | None,
    ) -> bool:
        clean_email = email.strip().casefold()
        if session is not None:
            return await UserRepository(session).email_address_is_verified(clean_email)
        user = InMemoryStore.users.get(clean_email)
        return bool(user and user.get("email_verified", True))

    @staticmethod
    def _digest(email: str, purpose: str, otp: str) -> str:
        message = f"{purpose}:{email.casefold()}:{otp}".encode("utf-8")
        return hmac.new(settings.jwt_secret_key.encode("utf-8"), message, hashlib.sha256).hexdigest()

    @staticmethod
    def _require_brevo() -> None:
        if not settings.brevo_api_key or not settings.brevo_api_key.strip():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Email delivery requires Brevo API configuration.",
            )
        if not settings.brevo_sender_email or not settings.brevo_sender_email.strip():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Email delivery requires a configured Brevo sender.",
            )

    @staticmethod
    async def send_text_email(email: str, subject: str, content: str) -> None:
        EmailOtpService._require_brevo()
        message = EmailMessage()
        message["From"] = settings.brevo_sender_email.strip()
        message["To"] = email.strip()
        message["Subject"] = subject
        message.set_content(content)
        try:
            await EmailOtpService._send_message(message)
        except httpx.HTTPError as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (400, 422):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="The email provider rejected the address or sender. Check them and try again.",
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to send the email. Check the address or try again later.",
            ) from exc

    @staticmethod
    async def issue(email: str, purpose: str, session: AsyncSession | None) -> bool:
        EmailOtpService._require_brevo()
        clean_email = email.strip().casefold()
        otp = f"{secrets.randbelow(1_000_000):06d}"
        digest = EmailOtpService._digest(clean_email, purpose, otp)

        if session is not None:
            target = await UserRepository(session).issue_email_challenge(clean_email, purpose, digest)
            await session.commit()
        else:
            user = InMemoryStore.users.get(clean_email)
            is_verified = user.get("email_verified", True) if user is not None else False
            if user is None or (purpose == "registration" and is_verified):
                target = None
            else:
                InMemoryStore.email_challenges[(clean_email, purpose)] = {
                    "digest": digest,
                    "expires_at": time.time() + 300,
                    "attempts": 0,
                }
                target = {"email": clean_email, "full_name": user.get("full_name", "")}

        if target is None:
            return False

        message = EmailMessage()
        message["From"] = settings.brevo_sender_email.strip()
        message["To"] = target["email"]
        message["Subject"] = (
            "Verify your ClassOverFlow email"
            if purpose == "registration"
            else "Reset your ClassOverFlow password"
        )
        message.set_content(
            f"Your ClassOverFlow verification code is {otp}. "
            "It expires in five minutes and can be used once."
        )
        try:
            await EmailOtpService._send_message(message)
        except httpx.HTTPError as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (400, 422):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="The email provider rejected the address or sender. Check them and try again.",
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to send the verification email. Check the address or try again later.",
            ) from exc
        return True

    @staticmethod
    async def _send_message(message: EmailMessage) -> None:
        url = "https://api.brevo.com/v3/smtp/email"
        payload = {
            "sender": {
                "name": settings.app_name,
                "email": settings.brevo_sender_email.strip(),
            },
            "to": [{"email": str(message["To"])}],
            "subject": str(message["Subject"]),
            "textContent": message.get_content(),
        }
        try:
            async with streaming_http.borrow() as client:
                response = await client.post(
                    url,
                    headers={"api-key": settings.brevo_api_key.strip()},
                    json=payload,
                    timeout=15,
                )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            status_detail = (
                f" HTTP {exc.response.status_code}"
                if isinstance(exc, httpx.HTTPStatusError)
                else ""
            )
            logger.error(
                "Brevo email submission failed%s: %s",
                status_detail,
                type(exc).__name__,
            )
            raise
        logger.info("Brevo email submission completed")

    @staticmethod
    async def send_batch(messages: list[tuple[str, str, str]]) -> None:
        """Send ``(email, subject, html)`` messages in one request; nobody sees another recipient.

        shortcut: Brevo takes at most 1000 messages per request, split them for bigger courses.
        """
        EmailOtpService._require_brevo()
        payload = {
            "sender": {
                "name": settings.app_name,
                "email": settings.brevo_sender_email.strip(),
            },
            # Brevo requires these; every version below replaces them.
            "subject": settings.app_name,
            "htmlContent": f"<p>Open {settings.app_name} to read this message.</p>",
            "messageVersions": [
                {"to": [{"email": email}], "subject": subject, "htmlContent": content}
                for email, subject, content in messages
            ],
        }
        try:
            async with streaming_http.borrow() as client:
                response = await client.post(
                    "https://api.brevo.com/v3/smtp/email",
                    headers={"api-key": settings.brevo_api_key.strip()},
                    json=payload,
                    timeout=20,
                )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else "-"
            logger.error("Brevo batch of %s failed: HTTP %s %s", len(messages), code, type(exc).__name__)
            raise
        logger.info("Brevo accepted a batch of %s emails", len(messages))

    @staticmethod
    async def consume(
        email: str,
        purpose: str,
        otp: str,
        session: AsyncSession | None,
    ) -> bool:
        clean_email = email.strip().casefold()
        digest = EmailOtpService._digest(clean_email, purpose, otp)
        if session is not None:
            return await UserRepository(session).consume_email_challenge(clean_email, purpose, digest)

        key = (clean_email, purpose)
        challenge = InMemoryStore.email_challenges.get(key)
        if challenge is None or challenge["expires_at"] <= time.time() or challenge["attempts"] >= 5:
            InMemoryStore.email_challenges.pop(key, None)
            return False
        challenge["attempts"] += 1
        if not hmac.compare_digest(challenge["digest"], digest):
            return False
        del InMemoryStore.email_challenges[key]
        return True

    @staticmethod
    async def verify_registration(email: str, otp: str, session: AsyncSession | None) -> bool:
        clean_email = email.strip().casefold()
        digest = EmailOtpService._digest(clean_email, "registration", otp)
        if session is not None:
            verified = await UserRepository(session).verify_email_otp(clean_email, digest)
            await session.commit()
            return verified

        valid = await EmailOtpService.consume(clean_email, "registration", otp, None)
        user = InMemoryStore.users.get(clean_email)
        if valid and user is not None:
            user["email_verified"] = True
            user["is_verified"] = True
            return True
        return False
