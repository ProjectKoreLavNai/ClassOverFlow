from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, status

from app.config import settings

_DISCORD_WEBHOOK_RE = re.compile(
    r"^https://(?:ptb\.|canary\.)?(?:discord|discordapp)\.com/api/webhooks/\d{15,25}/[A-Za-z0-9_-]{30,120}$"
)
_E164_PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")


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
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "Invalid Discord Webhook URL. Expected format: "
                    "https://discord.com/api/webhooks/<id>/<token>"
                ),
            )
        return cleaned
    if upper == "WHATSAPP":
        normalized = re.sub(r"[\s\-()]+", "", cleaned)
        if not _E164_PHONE_RE.match(normalized):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "Invalid WhatsApp phone number. Use international E.164 format, "
                    "for example +8801712345678."
                ),
            )
        return normalized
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


def mask_plaintext_destination(platform_name: str, plaintext: str) -> str:
    """Return a safe masked preview from a plaintext destination."""
    if platform_name.upper() == "DISCORD" and "/webhooks/" in plaintext:
        prefix, _, tail = plaintext.partition("/webhooks/")
        parts = tail.split("/", 1)
        webhook_id = parts[0] if parts else ""
        token = parts[1] if len(parts) > 1 else ""
        suffix = token[-4:] if len(token) >= 4 else "••••"
        return f"{prefix}/webhooks/{webhook_id}/••••{suffix}"

    if platform_name.upper() == "WHATSAPP":
        if len(plaintext) <= 6:
            return "••••"
        return f"{plaintext[:4]}••••{plaintext[-4:]}"

    if len(plaintext) <= 8:
        return "••••"
    return f"{plaintext[:4]}••••{plaintext[-4:]}"


def mask_destination(platform_name: str, ciphertext: str) -> str:
    """Decrypt and return a safe masked preview without exposing the secret destination."""
    try:
        plaintext = decrypt_destination(ciphertext)
    except ValueError:
        return "••••••••"
    return mask_plaintext_destination(platform_name, plaintext)


def _hash_otp(otp_code: str, phone_number: str) -> str:
    return hashlib.sha256(f"{phone_number}:{otp_code}".encode("utf-8")).hexdigest()


def create_whatsapp_otp_challenge(student_id: int, phone_number: str) -> tuple[str, str]:
    """Return (otp_code, encrypted_verification_token) valid for whatsapp_otp_ttl_seconds."""
    otp_code = f"{secrets.randbelow(1_000_000):06d}"
    payload = {
        "sid": student_id,
        "phone": phone_number,
        "otp_hash": _hash_otp(otp_code, phone_number),
        "exp": int(time.time()) + max(60, settings.whatsapp_otp_ttl_seconds),
    }
    token = _get_fernet().encrypt(json.dumps(payload).encode("utf-8")).decode("utf-8")
    return otp_code, token


def verify_whatsapp_otp_challenge(
    student_id: int,
    phone_number: str,
    otp_code: str,
    verification_token: str,
) -> None:
    try:
        raw = _get_fernet().decrypt(verification_token.encode("utf-8")).decode("utf-8")
        data = json.loads(raw)
    except (InvalidToken, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid WhatsApp verification token. Request a new OTP code.",
        ) from exc

    if data.get("sid") != student_id or data.get("phone") != phone_number:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification token does not match this account or phone number.",
        )
    if int(time.time()) > int(data.get("exp", 0)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="WhatsApp OTP code has expired. Request a new code.",
        )

    expected_hash = str(data.get("otp_hash", ""))
    provided_hash = _hash_otp(otp_code.strip(), phone_number)
    if not hmac.compare_digest(expected_hash, provided_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Incorrect WhatsApp OTP code.",
        )
