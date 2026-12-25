from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_roles
from app.db.database import get_db, get_db_with_user_context
from app.schemas.auth import (
    AdminUserUpdate,
    EmailOtpRequest,
    RefreshRequest,
    ResetPasswordRequest,
    UserLogin,
    UserRegister,
    UserUpdate,
    VerifyResetEmailRequest,
)
from app.services.auth_service import AuthService
from app.services.email_otp_service import EmailOtpService
from app.services.request_rate_limiter import RequestRateLimiter

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])
users_router = APIRouter(prefix="/api/v1/users", tags=["Users"])
security_scheme = HTTPBearer()


async def _enforce_email_rate_limit(
    request: Request,
    *,
    action: str,
    email: str,
    email_max_requests: int,
    ip_max_requests: int,
    email_cooldown_seconds: int | None = None,
) -> None:
    ip_address = request.client.host if request.client else "unknown"
    if email_cooldown_seconds is not None:
        await RequestRateLimiter.enforce(
            action=f"{action}_cooldown",
            principal=email.strip().casefold(),
            max_requests=1,
            window_seconds=email_cooldown_seconds,
        )
    await RequestRateLimiter.enforce(
        action=f"{action}_ip",
        principal=ip_address,
        max_requests=ip_max_requests,
        window_seconds=60,
    )
    await RequestRateLimiter.enforce(
        action=action,
        principal=email.strip().casefold(),
        max_requests=email_max_requests,
        window_seconds=60,
    )


@router.post("/register", status_code=201)
async def register(
    payload: UserRegister,
    request: Request,
    session: AsyncSession | None = Depends(get_db),
):
    await _enforce_email_rate_limit(
        request,
        action="registration",
        email=str(payload.email),
        email_max_requests=3,
        ip_max_requests=8,
    )
    user = await AuthService.register(payload, session)
    return {"data": user}


@router.post("/login")
async def login(
    payload: UserLogin,
    request: Request,
    session: AsyncSession | None = Depends(get_db),
):
    # The IP cap is loose because a whole class can sign in from one campus address.
    await _enforce_email_rate_limit(
        request,
        action="login",
        email=str(payload.email),
        email_max_requests=5,
        ip_max_requests=300,
    )
    token_data = await AuthService.login(payload, session)
    return {"data": token_data}


@router.post("/forgot-password/verify")
async def verify_reset_email(
    payload: VerifyResetEmailRequest,
    request: Request,
    session: AsyncSession | None = Depends(get_db),
):
    await _enforce_email_rate_limit(
        request,
        action="password_reset_request",
        email=str(payload.email),
        email_max_requests=3,
        ip_max_requests=8,
        email_cooldown_seconds=60,
    )
    return {"data": await AuthService.verify_reset_email(payload.email, session)}


@router.post("/forgot-password/reset")
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    session: AsyncSession | None = Depends(get_db),
):
    await _enforce_email_rate_limit(
        request,
        action="password_reset_submit",
        email=str(payload.email),
        email_max_requests=10,
        ip_max_requests=20,
    )
    return {"data": await AuthService.reset_password(payload, session)}


@router.post("/email-verification/send", status_code=202)
async def send_email_verification(
    payload: VerifyResetEmailRequest,
    request: Request,
    session: AsyncSession | None = Depends(get_db),
):
    await _enforce_email_rate_limit(
        request,
        action="registration_verification_send",
        email=str(payload.email),
        email_max_requests=3,
        ip_max_requests=8,
    )
    if await EmailOtpService.registration_email_is_verified(str(payload.email), session):
        return {"data": {"message": "Email is already verified."}}

    sent = await EmailOtpService.issue(str(payload.email), "registration", session)
    if not sent:
        if await EmailOtpService.registration_email_is_verified(str(payload.email), session):
            return {"data": {"message": "Email is already verified."}}
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to send a verification code to that address. Check the email and try again.",
        )
    return {"data": {"message": "A verification code has been sent to your email."}}


@router.post("/email-verification/verify")
async def verify_email(
    payload: EmailOtpRequest,
    request: Request,
    session: AsyncSession | None = Depends(get_db),
):
    await _enforce_email_rate_limit(
        request,
        action="registration_verification_verify",
        email=str(payload.email),
        email_max_requests=10,
        ip_max_requests=20,
    )
    return {
        "data": await AuthService.verify_registration_email(
            str(payload.email), payload.otp, session
        )
    }


@router.post("/refresh")
async def refresh(
    payload: RefreshRequest,
    request: Request,
    session: AsyncSession | None = Depends(get_db),
):
    await RequestRateLimiter.enforce(
        action="token_refresh_ip",
        principal=request.client.host if request.client else "unknown",
        max_requests=60,
        window_seconds=60,
    )
    return {"data": await AuthService.refresh(payload.refresh_token, session)}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    payload: RefreshRequest,
    credentials: HTTPAuthorizationCredentials = Depends(security_scheme),
    session: AsyncSession | None = Depends(get_db),
):
    await AuthService.logout(
        credentials.credentials,
        payload.refresh_token,
        session,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me")
async def me(
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await AuthService.get_profile(user, session)}


@users_router.get("/me")
async def get_user_profile(
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await AuthService.get_profile(user, session)}


@users_router.get("")
async def list_users(
    role: str | None = Query(default=None, pattern="^(student|teacher|admin)$"),
    search: str | None = Query(default=None, min_length=1, max_length=150),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(require_roles("admin")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    items, total, pending_count = await AuthService.list_users_page(
        user,
        role=role,
        search=search,
        limit=limit,
        offset=offset,
        session=session,
    )
    return {
        "data": items,
        "meta": {
            "total": total,
            "pending_count": pending_count,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(items) < total,
        },
    }


@users_router.patch("/me")
async def update_user_profile(
    payload: UserUpdate,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await AuthService.update_profile(
            user,
            payload.model_dump(exclude_unset=True),
            session,
        )
    }


@users_router.patch("/{user_id}")
async def admin_update_user(
    user_id: int,
    payload: AdminUserUpdate,
    user: dict = Depends(require_roles("admin")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await AuthService.update_admin_user(
            user,
            user_id,
            payload.model_dump(exclude_unset=True),
            session,
        )
    }


@users_router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_delete_user(
    user_id: int,
    user: dict = Depends(require_roles("admin")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await AuthService.delete_admin_user(user, user_id, session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
