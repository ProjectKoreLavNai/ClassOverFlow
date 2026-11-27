from __future__ import annotations

import base64
import hashlib
import re

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, status

from app.config import settings

_DISCORD_WEBHOOK_RE = re.compile(
    r"^https://(?:ptb\.|canary\.)?(?:discord|discordapp)\.com/api/webhooks/\d{15,25}/[A-Za-z0-9_-]{30,120}$"
)


def _get_fernet() -> Fernet:
    """Return a Fernet instance using STREAMING_ENCRYPTION_KEY or a key derived from JWT_SECRET_KEY."""
    configured = (settings.streaming_encryption_key or "").strip()
    if configured:
        try:
            return Fernet(configured.encode("utf-8"))
        except ValueError:
            digest = hashlib.sha256(configured.encode("utf-8")).digest()
            return Fernet(base64.urlsafe_b64encode(digest))

    derived = hashlib.sha256(
        f"classoverflow:streaming:{settings.jwt_secret_key}".encode("utf-8")
    ).digest()
    return Fernet(base64.urlsafe_b64encode(derived))


def validate_platform_destination(platform_name: str, destination: str) -> str:
    """Validate and normalize a user's external platform destination to prevent SSRF."""
    cleaned = destination.strip()
    upper = platform_name.upper()
    if upper == "DISCORD":
        if not _DISCORD_WEBHOOK_RE.match(cleaned):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "Invalid Discord Webhook URL. Expected format: "
                    "https://discord.com/api/webhooks/<id>/<token>"
                ),
            )
        return cleaned
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"{upper} streaming is coming soon and not yet configurable.",
    )


def encrypt_destination(plaintext: str) -> str:
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_destination(ciphertext: str) -> str:
    # Support legacy/plain values gracefully if ever present, while preferring Fernet
    if ciphertext.startswith("https://"):
        return ciphertext
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Stored streaming destination could not be decrypted") from exc


def mask_destination(platform_name: str, plaintext_or_cipher: str) -> str:
    """Return a safe masked preview without exposing the secret webhook token."""
    try:
        plaintext = decrypt_destination(plaintext_or_cipher)
    except ValueError:
        return "••••••••"

    if platform_name.upper() == "DISCORD" and "/webhooks/" in plaintext:
        prefix, _, tail = plaintext.partition("/webhooks/")
        parts = tail.split("/", 1)
        webhook_id = parts[0] if parts else ""
        token = parts[1] if len(parts) > 1 else ""
        suffix = token[-4:] if len(token) >= 4 else "••••"
        return f"{prefix}/webhooks/{webhook_id}/••••{suffix}"

    if len(plaintext) <= 8:
        return "••••"
    return f"{plaintext[:4]}••••{plaintext[-4:]}"
