import asyncio
import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.config import settings
from app.core.security import hash_password, verify_password
from app.repositories.in_memory_store import InMemoryStore
from app.schemas.auth import ResetPasswordRequest, UserLogin, UserRegister, VerifyResetEmailRequest
from app.schemas.course import CourseCreate, CourseUpdate
from app.api.v1.routes.auth import send_email_verification, verify_reset_email as request_reset_email
from app.services.auth_service import AuthService
from app.services.course_service import CourseService
from app.services.email_otp_service import EmailOtpService
from app.services.request_rate_limiter import RequestRateLimiter


@pytest.fixture(autouse=True)
def clear_memory_store():
    InMemoryStore.reset()
    yield
    InMemoryStore.reset()


def test_registration_otp_is_single_use_and_marks_email_verified(monkeypatch):
    InMemoryStore.users["student@example.edu"] = {
        "user_id": 1,
        "email": "student@example.edu",
        "full_name": "Test Student",
        "username": "student",
        "role": "student",
        "email_verified": False,
        "is_verified": False,
        "password": hash_password("TestPassword1"),
    }
    sent = []
    monkeypatch.setattr(settings, "brevo_api_key", "test-api-key")
    monkeypatch.setattr(settings, "brevo_sender_email", "noreply@example.edu")

    async def capture_message(message):
        sent.append(message)

    monkeypatch.setattr(EmailOtpService, "_send_message", staticmethod(capture_message))

    login_request = UserLogin(email="student@example.edu", password="TestPassword1")
    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.login(login_request))
    assert error.value.status_code == 403

    assert asyncio.run(
        EmailOtpService.issue("student@example.edu", "registration", None)
    )
    otp = re.search(r"\b\d{6}\b", sent[0].get_content()).group()
    result = asyncio.run(
        AuthService.verify_registration_email("student@example.edu", otp)
    )

    assert result["message"] == "Email verified. You can now sign in."
    assert InMemoryStore.users["student@example.edu"]["email_verified"] is True
    assert InMemoryStore.users["student@example.edu"]["is_verified"] is True
    assert asyncio.run(AuthService.login(login_request))["token_type"] == "bearer"
    assert asyncio.run(
        AuthService.verify_registration_email("student@example.edu", "invalid")
    )["message"] == "Email is already verified."


def test_persistent_verified_email_returns_already_verified_without_consuming_otp(monkeypatch):
    class VerifiedUserRepository:
        def __init__(self, session):
            pass

        async def email_address_is_verified(self, email):
            assert email == "student@example.edu"
            return True

    async def fail_if_otp_is_checked(*args, **kwargs):
        raise AssertionError("A verified account should not consume an OTP")

    monkeypatch.setattr("app.services.email_otp_service.UserRepository", VerifiedUserRepository)
    monkeypatch.setattr(
        EmailOtpService,
        "verify_registration",
        staticmethod(fail_if_otp_is_checked),
    )

    result = asyncio.run(
        AuthService.verify_registration_email(
            " Student@Example.edu ",
            "invalid",
            object(),
        )
    )

    assert result["message"] == "Email is already verified."


def test_registration_starts_with_both_verification_flags_false():
    payload = UserRegister(
        full_name="Test Student",
        username="newstudent",
        email="newstudent@example.edu",
        password="TestPassword1",
        role="student",
        phone="01712345678",
    )

    asyncio.run(AuthService.register(payload))

    user = InMemoryStore.users["newstudent@example.edu"]
    assert user["email_verified"] is False
    assert user["is_verified"] is False
    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.login(UserLogin(email=user["email"], password=payload.password)))
    assert error.value.status_code == 403


def test_verification_send_does_not_claim_success_when_no_email_was_sent(monkeypatch):
    from types import SimpleNamespace

    async def no_email_sent(*args, **kwargs):
        return False

    async def skip_rate_limit(*args, **kwargs):
        return None

    monkeypatch.setattr(EmailOtpService, "issue", staticmethod(no_email_sent))
    monkeypatch.setattr("app.api.v1.routes.auth._enforce_email_rate_limit", skip_rate_limit)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            send_email_verification(
                VerifyResetEmailRequest(email="student@example.edu"),
                SimpleNamespace(client=None),
                None,
            )
        )
    assert error.value.status_code == 400
    assert "Unable to send a verification code" in error.value.detail


def test_course_domains_require_exact_match_and_verified_email():
    course = {
        "course_id": 12,
        "class_code": "join-12",
        "email_domain_restriction_enabled": True,
        "allowed_email_domains": ["example.edu"],
    }
    InMemoryStore.courses[12] = course
    user = {"user_id": 4, "role": "student", "email": "student@example.edu"}
    InMemoryStore.users["student@example.edu"] = {
        "user_id": 4,
        "email": "student@example.edu",
        "email_verified": True,
    }
    asyncio.run(CourseService.join_by_code("join-12", user, None))
    assert (12, "student@example.edu") in InMemoryStore.memberships

    InMemoryStore.memberships.clear()
    InMemoryStore.users["student@example.edu"]["email"] = "student@dept.example.edu"
    with pytest.raises(HTTPException) as error:
        asyncio.run(CourseService.join_by_code("join-12", user, None))
    assert error.value.status_code == 403
    assert not InMemoryStore.memberships

    InMemoryStore.users["student@example.edu"]["email"] = "student@example.edu"
    InMemoryStore.users["student@example.edu"]["email_verified"] = False
    with pytest.raises(HTTPException) as error:
        asyncio.run(CourseService.join_by_code("join-12", user, None))
    assert error.value.status_code == 403


def test_password_reset_requires_single_use_email_otp(monkeypatch):
    InMemoryStore.users["student@example.edu"] = {
        "user_id": 7,
        "email": "student@example.edu",
        "full_name": "Test Student",
        "email_verified": True,
        "password": hash_password("OldPassword1"),
    }
    sent = []
    monkeypatch.setattr(settings, "brevo_api_key", "test-api-key")
    monkeypatch.setattr(settings, "brevo_sender_email", "noreply@example.edu")

    async def capture_message(message):
        sent.append(message)

    monkeypatch.setattr(EmailOtpService, "_send_message", staticmethod(capture_message))

    response = asyncio.run(AuthService.verify_reset_email("student@example.edu"))
    assert "If an eligible account exists" in response["message"]
    otp = re.search(r"\b\d{6}\b", sent[0].get_content()).group()
    request = ResetPasswordRequest(
        email="student@example.edu",
        otp=otp,
        new_password="NewPassword2",
        confirm_password="NewPassword2",
    )
    asyncio.run(AuthService.reset_password(request))
    assert verify_password("NewPassword2", InMemoryStore.users["student@example.edu"]["password"])

    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.reset_password(request))
    assert error.value.status_code == 400


def test_password_reset_verifies_unverified_account_and_is_single_use(monkeypatch):
    InMemoryStore.users["unverified@example.edu"] = {
        "user_id": 9,
        "email": "unverified@example.edu",
        "full_name": "Unverified User",
        "email_verified": False,
        "is_verified": False,
        "password": hash_password("OldPassword1"),
    }
    sent = []
    monkeypatch.setattr(settings, "brevo_api_key", "test-api-key")
    monkeypatch.setattr(settings, "brevo_sender_email", "noreply@example.edu")

    async def capture_message(message):
        sent.append(message)

    monkeypatch.setattr(EmailOtpService, "_send_message", staticmethod(capture_message))

    asyncio.run(AuthService.verify_reset_email("unverified@example.edu"))
    otp = re.search(r"\b\d{6}\b", sent[0].get_content()).group()
    request = ResetPasswordRequest(
        email="unverified@example.edu",
        otp=otp,
        new_password="NewPassword2",
        confirm_password="NewPassword2",
    )
    asyncio.run(AuthService.reset_password(request))

    account = InMemoryStore.users["unverified@example.edu"]
    assert account["email_verified"] is True
    assert account["is_verified"] is True
    assert verify_password("NewPassword2", account["password"])
    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.reset_password(request))
    assert error.value.status_code == 400


def test_invalid_password_reset_otp_does_not_verify_account(monkeypatch):
    InMemoryStore.users["unverified@example.edu"] = {
        "user_id": 11,
        "email": "unverified@example.edu",
        "full_name": "Unverified User",
        "email_verified": False,
        "is_verified": False,
        "password": hash_password("OldPassword1"),
    }
    sent = []
    monkeypatch.setattr(settings, "brevo_api_key", "test-api-key")
    monkeypatch.setattr(settings, "brevo_sender_email", "noreply@example.edu")

    async def capture_message(message):
        sent.append(message)

    monkeypatch.setattr(EmailOtpService, "_send_message", staticmethod(capture_message))

    asyncio.run(AuthService.verify_reset_email("unverified@example.edu"))
    valid_otp = re.search(r"\b\d{6}\b", sent[0].get_content()).group()
    invalid_otp = "000000" if valid_otp != "000000" else "000001"
    request = ResetPasswordRequest(
        email="unverified@example.edu",
        otp=invalid_otp,
        new_password="NewPassword2",
        confirm_password="NewPassword2",
    )
    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.reset_password(request))

    assert error.value.status_code == 400
    account = InMemoryStore.users["unverified@example.edu"]
    assert account["email_verified"] is False
    assert account["is_verified"] is False


def test_password_reset_migration_consumes_otp_and_sets_both_verification_flags():
    migration = Path("app/db/migrations/022_password_reset_verifies_account.sql").read_text()

    assert "app_consume_email_challenge" in migration
    assert "SET password_hash = p_password_hash" in migration
    assert migration.count("email_verified = true") == 3
    assert migration.count("is_verified = true") == 3
    assert "p_purpose = 'password_reset' AND target_verified IS NOT TRUE" not in migration
    assert "GRANT EXECUTE ON FUNCTION public.app_reset_password(text, text, text)" in migration


def test_resending_reset_code_invalidates_previous_code(monkeypatch):
    InMemoryStore.users["student@example.edu"] = {
        "user_id": 8,
        "email": "student@example.edu",
        "full_name": "Test Student",
        "email_verified": True,
        "is_verified": True,
        "password": hash_password("OldPassword1"),
    }
    sent = []
    monkeypatch.setattr(settings, "brevo_api_key", "test-api-key")
    monkeypatch.setattr(settings, "brevo_sender_email", "noreply@example.edu")
    codes = iter((123456, 654321))
    monkeypatch.setattr("app.services.email_otp_service.secrets.randbelow", lambda _: next(codes))

    async def capture_message(message):
        sent.append(message)

    monkeypatch.setattr(EmailOtpService, "_send_message", staticmethod(capture_message))

    asyncio.run(EmailOtpService.issue("student@example.edu", "password_reset", None))
    old_otp = re.search(r"\b\d{6}\b", sent[-1].get_content()).group()
    asyncio.run(EmailOtpService.issue("student@example.edu", "password_reset", None))
    new_otp = re.search(r"\b\d{6}\b", sent[-1].get_content()).group()

    assert old_otp != new_otp
    assert not asyncio.run(EmailOtpService.consume("student@example.edu", "password_reset", old_otp, None))
    assert asyncio.run(EmailOtpService.consume("student@example.edu", "password_reset", new_otp, None))


def test_reset_email_delivery_failure_is_returned_as_an_error(monkeypatch):
    import httpx

    InMemoryStore.users["student@example.edu"] = {
        "user_id": 9,
        "email": "student@example.edu",
        "full_name": "Test Student",
        "email_verified": True,
        "is_verified": True,
        "password": hash_password("OldPassword1"),
    }
    monkeypatch.setattr(settings, "brevo_api_key", "test-api-key")
    monkeypatch.setattr(settings, "brevo_sender_email", "noreply@example.edu")

    class FakeClient:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        async def post(self, url, *, headers, json, timeout=None):
            return httpx.Response(500, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.services.email_otp_service.httpx.AsyncClient", FakeClient)
    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.verify_reset_email("student@example.edu"))

    assert error.value.status_code == 503


def test_reset_email_request_enforces_one_minute_resend_cooldown(monkeypatch):
    from types import SimpleNamespace

    calls = []

    async def capture_limit(**kwargs):
        calls.append(kwargs)

    async def generic_response(email, session):
        return {"message": "If an eligible account exists, a verification code has been sent."}

    monkeypatch.setattr(
        "app.api.v1.routes.auth.RequestRateLimiter.enforce",
        staticmethod(capture_limit),
    )
    monkeypatch.setattr(AuthService, "verify_reset_email", staticmethod(generic_response))

    asyncio.run(
        request_reset_email(
            VerifyResetEmailRequest(email="student@example.edu"),
            SimpleNamespace(client=SimpleNamespace(host="127.0.0.1")),
            None,
        )
    )

    assert calls[0] == {
        "action": "password_reset_request_cooldown",
        "principal": "student@example.edu",
        "max_requests": 1,
        "window_seconds": 60,
    }


def test_email_sender_uses_brevo_transactional_api(monkeypatch):
    from email.message import EmailMessage

    import httpx

    monkeypatch.setattr(settings, "brevo_api_key", "test-api-key")
    monkeypatch.setattr(settings, "brevo_sender_email", "noreply@example.edu")
    captured = {}

    class FakeClient:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        async def post(self, url, *, headers, json, timeout=None):
            captured.update(url=url, headers=headers, payload=json)
            return httpx.Response(201, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.services.email_otp_service.httpx.AsyncClient", FakeClient)
    message = EmailMessage()
    message["To"] = "student@example.edu"
    message["Subject"] = "Verify your ClassOverFlow email"
    message.set_content("Your verification code is 123456.")

    asyncio.run(EmailOtpService._send_message(message))

    assert captured["url"] == "https://api.brevo.com/v3/smtp/email"
    assert captured["headers"] == {"api-key": "test-api-key"}
    assert captured["payload"]["sender"] == {
        "name": settings.app_name,
        "email": "noreply@example.edu",
    }
    assert captured["payload"]["to"] == [{"email": "student@example.edu"}]
    assert captured["payload"]["textContent"] == message.get_content()


def test_brevo_delivery_failure_keeps_email_endpoint_error(monkeypatch):
    import httpx

    monkeypatch.setattr(settings, "brevo_api_key", "test-api-key")
    monkeypatch.setattr(settings, "brevo_sender_email", "noreply@example.edu")
    InMemoryStore.users["student@example.edu"] = {
        "email": "student@example.edu",
        "full_name": "Test Student",
        "email_verified": False,
    }

    class FakeClient:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        async def post(self, url, *, headers, json, timeout=None):
            request = httpx.Request("POST", url)
            return httpx.Response(401, request=request)

    monkeypatch.setattr("app.services.email_otp_service.httpx.AsyncClient", FakeClient)
    with pytest.raises(HTTPException) as error:
        asyncio.run(EmailOtpService.issue("student@example.edu", "registration", None))

    assert error.value.status_code == 503


def test_invalid_email_rejection_is_reported_to_registration(monkeypatch):
    import httpx

    monkeypatch.setattr(settings, "brevo_api_key", "test-api-key")
    monkeypatch.setattr(settings, "brevo_sender_email", "noreply@example.edu")
    InMemoryStore.users["student@example.edu"] = {
        "email": "student@example.edu",
        "full_name": "Test Student",
        "email_verified": False,
    }

    class FakeClient:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        async def post(self, url, *, headers, json, timeout=None):
            return httpx.Response(400, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.services.email_otp_service.httpx.AsyncClient", FakeClient)
    with pytest.raises(HTTPException) as error:
        asyncio.run(EmailOtpService.issue("student@example.edu", "registration", None))

    assert error.value.status_code == 400
    assert "rejected the address" in error.value.detail


def test_course_domain_updates_require_both_settings_and_valid_domains():
    assert CourseCreate(
        course_name="Course",
        course_code="C-101",
        email_domain_restriction_enabled=True,
        allowed_email_domains=[" Example.EDU "],
    ).allowed_email_domains == ["example.edu"]

    with pytest.raises(ValueError):
        CourseCreate(
            course_name="Course",
            course_code="C-101",
            email_domain_restriction_enabled=True,
        )
    with pytest.raises(ValueError):
        CourseUpdate(email_domain_restriction_enabled=True)
    with pytest.raises(ValueError):
        CourseUpdate(
            email_domain_restriction_enabled=True,
            allowed_email_domains=["example.edu", "EXAMPLE.edu"],
        )


def test_auth_rate_limit_enforces_window_without_database(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "test-secret-key-for-auth-rate-limiting")
    monkeypatch.setattr("app.services.request_rate_limiter._RATE_LIMIT_BUCKETS", {})
    now = [100.0]
    monkeypatch.setattr("app.services.request_rate_limiter.time.monotonic", lambda: now[0])

    async def enforce(principal="student@example.edu"):
        await RequestRateLimiter.enforce(
            action="password_reset_request",
            principal=principal,
            max_requests=2,
            window_seconds=60,
        )

    asyncio.run(enforce())
    asyncio.run(enforce())
    with pytest.raises(HTTPException) as error:
        asyncio.run(enforce())
    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == "60"

    asyncio.run(enforce(principal="other@example.edu"))
    now[0] += 60
    asyncio.run(enforce())
