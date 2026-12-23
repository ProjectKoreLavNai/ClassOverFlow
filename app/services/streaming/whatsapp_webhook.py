"""Incoming WhatsApp messages, used to prove that a student owns the number they link."""

from __future__ import annotations

import hashlib
import hmac
import re
import time

from app.config import settings

_LINK_CODE_RE = re.compile(r"cf_[A-Za-z0-9_-]{16}")

# link code -> (sender number, expiry). Kept in memory because the API runs as one process;
# running several workers would need a shared store. A restart only means linking again.
_received_codes: dict[str, tuple[str, float]] = {}


def is_valid_subscription(mode: str, verify_token: str) -> bool:
    expected = (settings.whatsapp_verify_token or "").strip()
    return (
        bool(expected)
        and mode == "subscribe"
        and hmac.compare_digest(verify_token.encode(), expected.encode())
    )


def is_valid_signature(body: bytes, signature_header: str) -> bool:
    """Check Meta's signature, without which anyone could claim to own any number."""
    secret = (settings.whatsapp_app_secret or "").strip()
    if not secret:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature_header.encode(), expected.encode())


def record_link_codes(payload: dict) -> None:
    now = time.time()
    for code in [code for code, (_, expiry) in _received_codes.items() if expiry <= now]:
        del _received_codes[code]
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            number_id = (value.get("metadata") or {}).get("phone_number_id")
            if number_id != (settings.whatsapp_phone_number_id or "").strip():
                continue
            for message in value.get("messages") or []:
                match = _LINK_CODE_RE.search((message.get("text") or {}).get("body") or "")
                if match and message.get("from"):
                    _received_codes[match.group()] = (
                        message["from"],
                        now + max(60, settings.telegram_link_ttl_seconds),
                    )


def find_number_for_code(link_code: str) -> str | None:
    number, expiry = _received_codes.get(link_code, (None, 0.0))
    return number if expiry > time.time() else None
