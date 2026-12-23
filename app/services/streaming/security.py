from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, status

from app.config import settings

# Saved as "<personal chat id>,<server channel id>"; either side may be missing.
_DISCORD_DESTINATION_RE = re.compile(r"^(?=.)(?P<inbox>[0-9]{15,25})?(?:,(?P<server>[0-9]{15,25}))?$")
_TELEGRAM_CHAT_ID_RE = re.compile(r"^-?\d{5,20}$")
_WHATSAPP_NUMBER_RE = re.compile(r"^[1-9]\d{7,14}$")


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


def split_discord_destination(plaintext: str) -> dict[str, str]:
    """Return the linked "inbox" and "server" channel ids. Old webhook URLs give nothing."""
    match = _DISCORD_DESTINATION_RE.match(plaintext)
    return {name: chat for name, chat in match.groupdict().items() if chat} if match else {}


def validate_platform_destination(platform_name: str, destination: str) -> str:
    """Validate and normalize a user's external platform destination to prevent SSRF."""
    cleaned = destination.strip()
    upper = platform_name.upper()
    if upper == "DISCORD":
        if not _DISCORD_DESTINATION_RE.match(cleaned):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid Discord connection. Connect Discord again.",
            )
        return cleaned
    if upper == "TELEGRAM":
        if not _TELEGRAM_CHAT_ID_RE.match(cleaned):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid Telegram Chat ID. Expected a numeric chat ID (e.g. 987654321).",
            )
        return cleaned
    if upper == "WHATSAPP":
        if not _WHATSAPP_NUMBER_RE.match(cleaned):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid WhatsApp number. Expected digits with the country code.",
            )
        return cleaned
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"{upper} streaming is not available.",
    )


def encrypt_destination(plaintext: str) -> str:
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_destination(ciphertext: str) -> str:
    # Support legacy/plain values gracefully if ever present, while preferring Fernet
    # Email addresses are stored plain (they are already plain in the students table), so they
    # stay readable when servers have different keys. Fernet tokens never contain "@".
    if ciphertext.startswith("https://") or "@" in ciphertext:
        return ciphertext
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Stored streaming destination could not be decrypted") from exc


def mask_plaintext_destination(platform_name: str, plaintext: str) -> str:
    """Return a safe masked preview from a plaintext destination."""
    if platform_name.upper() == "DISCORD":
        labels = {"server": "Server channel", "inbox": "Personal messages"}
        chats = split_discord_destination(plaintext)
        return " + ".join(label for name, label in labels.items() if name in chats) or (
            "Old webhook, no longer used. Connect again."
        )

    if platform_name.upper() in {"TELEGRAM", "WHATSAPP"}:
        if len(plaintext) <= 5:
            return "••••"
        return f"{plaintext[:2]}••••{plaintext[-3:]}"

    if len(plaintext) <= 8:
        return "••••"
    return f"{plaintext[:4]}••••{plaintext[-4:]}"


def mask_destination(platform_name: str, ciphertext: str) -> str:
    """Decrypt and return a safe masked preview without exposing the chat ID."""
    try:
        plaintext = decrypt_destination(ciphertext)
    except ValueError:
        return "••••••••"
    return mask_plaintext_destination(platform_name, plaintext)


def create_telegram_link_challenge(
    student_id: int, link_code: str | None = None
) -> tuple[str, str]:
    """Return (link_code, encrypted_verification_token) for linking a personal chat."""
    link_code = link_code or f"cf_{secrets.token_urlsafe(12)}"
    payload = {
        "sid": student_id,
        "code": link_code,
        "exp": int(time.time()) + max(60, settings.telegram_link_ttl_seconds),
    }
    token = _get_fernet().encrypt(json.dumps(payload).encode("utf-8")).decode("utf-8")
    return link_code, token


def verify_telegram_link_token(
    student_id: int, verification_token: str, label: str = "Telegram"
) -> str:
    """Validate an encrypted link token and return the expected code."""
    try:
        raw = _get_fernet().decrypt(verification_token.encode("utf-8")).decode("utf-8")
        data = json.loads(raw)
    except (InvalidToken, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} link session. Click Connect {label} again.",
        ) from exc

    if data.get("sid") != student_id or not isinstance(data.get("code"), str):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{label} link session does not match your account.",
        )
    if int(time.time()) > int(data.get("exp", 0)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{label} link session expired. Click Connect {label} to generate a new link.",
        )
    return data["code"]
