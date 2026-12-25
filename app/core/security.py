import asyncio
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.repositories.in_memory_store import InMemoryStore


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), hashed_password.encode("utf-8"))


# bcrypt is deliberately slow (~250 ms of pure CPU per call). Calling it directly inside an
# async route freezes the whole event loop, so every other user's request waits too. These
# wrappers run it in a worker thread (bcrypt releases the GIL) so the server stays responsive.
async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, hashed_password: str) -> bool:
    return await asyncio.to_thread(verify_password, password, hashed_password)


def create_access_token(subject: str, role: str, user_id: int | None = None) -> str:
    return _create_token(
        subject,
        role,
        user_id=user_id,
        token_type="access",
        expires_in=timedelta(minutes=settings.access_token_expire_minutes),
    )


def password_fingerprint(password_hash: str) -> str:
    """Changes whenever the password does, so a reset ends refresh tokens issued before it."""
    return hmac.new(
        settings.jwt_secret_key.encode("utf-8"),
        f"refresh-password:{password_hash}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def create_refresh_token(
    subject: str,
    role: str,
    user_id: int | None = None,
    password_hash: str | None = None,
) -> str:
    return _create_token(
        subject,
        role,
        user_id=user_id,
        token_type="refresh",
        expires_in=timedelta(days=7),
        extra={"pwf": password_fingerprint(password_hash)} if password_hash else None,
    )


def _create_token(
    subject: str,
    role: str,
    *,
    user_id: int | None,
    token_type: str,
    expires_in: timedelta,
    extra: dict[str, Any] | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "role": role,
        "type": token_type,
        "jti": secrets.token_urlsafe(16),
        "exp": now + expires_in,
        "iat": now,
        **(extra or {}),
    }
    if user_id is not None:
        payload["uid"] = user_id
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, *, expected_type: str = "access") -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "iat", "sub", "jti", "type"]},
        )
        if payload.get("type") != expected_type or payload.get("jti") in InMemoryStore.revoked_tokens:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked token")
        return payload
    except HTTPException:
        raise
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc


async def ensure_token_not_revoked(payload: dict[str, Any], session: AsyncSession | None = None) -> None:
    token_id = payload.get("jti")
    if not isinstance(token_id, str):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    if session is None:
        if token_id in InMemoryStore.revoked_tokens:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked token")
        return

    user_id = payload.get("uid")
    role = payload.get("role")
    if isinstance(user_id, int) and user_id >= 1 and isinstance(role, str) and role:
        role_upper = role.upper()
        # The account check makes blocking or deleting a user take effect on their next request
        # instead of when their token expires. Same statement, so no extra round trip.
        result = await session.execute(
            text(
                "SELECT EXISTS ("
                "SELECT 1 FROM public.token_revocations WHERE jti = :jti"
                ") OR NOT COALESCE(public.app_email_is_verified(:email), FALSE) FROM ("
                "SELECT set_config('app.current_user_id', :uid, true), "
                "set_config('app.current_user_role', :role, true)"
                ") AS _ctx"
            ),
            {
                "jti": token_id,
                "email": str(payload.get("sub") or ""),
                "uid": str(user_id),
                "role": role_upper,
            },
        )
        if hasattr(session, "info"):
            session.info["rls_context_set"] = (user_id, role_upper)
    else:
        result = await session.execute(
            text("SELECT EXISTS (SELECT 1 FROM public.token_revocations WHERE jti = :jti)"),
            {"jti": token_id},
        )
    if result.scalar_one():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked token")


async def restore_user_context(session: AsyncSession, user: dict) -> None:
    """Re-apply the access-policy identity, which PostgreSQL drops at every commit."""
    user_id = int(user["user_id"])
    role = str(user["role"]).upper()
    await session.execute(
        text(
            "SELECT set_config('app.current_user_id', :uid, true), "
            "set_config('app.current_user_role', :role, true)"
        ),
        {"uid": str(user_id), "role": role},
    )
    if hasattr(session, "info"):
        session.info["rls_context_set"] = (user_id, role)


async def revoke_token(payload: dict[str, Any], session: AsyncSession | None = None) -> None:
    token_id = payload.get("jti")
    expires_at = payload.get("exp")
    if not isinstance(token_id, str) or not isinstance(expires_at, (int, float)):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    if session is None:
        InMemoryStore.revoked_tokens.add(token_id)
        return

    await session.execute(
        text("DELETE FROM public.token_revocations WHERE expires_at <= now()")
    )
    result = await session.execute(
        text(
            "INSERT INTO public.token_revocations (jti, expires_at) "
            "VALUES (:jti, :expires_at) ON CONFLICT (jti) DO NOTHING RETURNING jti"
        ),
        {
            "jti": token_id,
            "expires_at": datetime.fromtimestamp(expires_at, tz=timezone.utc),
        },
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked token")
