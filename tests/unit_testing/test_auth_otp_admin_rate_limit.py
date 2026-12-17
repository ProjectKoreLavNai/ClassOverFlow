import asyncio
from email.message import EmailMessage
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from app.api.v1.routes.auth import _enforce_email_rate_limit, list_users
from app.config import settings
from app.core.security import hash_password, verify_password
from app.repositories.in_memory_store import InMemoryStore
from app.schemas.auth import ResetPasswordRequest
from app.services.auth_service import AuthService
from app.services.email_otp_service import EmailOtpService


@pytest.fixture(autouse=True)
def reset_test_state(monkeypatch):
    InMemoryStore.reset()
    monkeypatch.setattr(settings, "storage_backend", "memory")
    monkeypatch.setattr(settings, "brevo_api_key", "test-key")
    monkeypatch.setattr(settings, "brevo_sender_email", "noreply@example.edu")
    monkeypatch.setattr("app.services.request_rate_limiter._RATE_LIMIT_BUCKETS", {})
    yield
    InMemoryStore.reset()


def add_user(email="student@example.edu", role="student", user_id=1, **overrides):
    account = {
        "user_id": user_id,
        "full_name": "Test Student",
        "username": f"user{user_id}",
        "email": email,
        "password": hash_password("OldPassword1"),
        "role": role,
        "phone": None,
        "email_verified": False,
        "is_verified": False,
    }
    account.update(overrides)
    InMemoryStore.users[email] = account
    return account


def capture_otp_delivery(monkeypatch, codes):
    sent = []
    code_iter = iter(codes)
    monkeypatch.setattr(
        "app.services.email_otp_service.secrets.randbelow",
        lambda _: next(code_iter),
    )

    async def send(message: EmailMessage):
        sent.append(message.get_content())

    monkeypatch.setattr(EmailOtpService, "_send_message", staticmethod(send))
    return sent


def test_u19_registration_otp_verifies_once_and_rejects_replay(monkeypatch):
    add_user()
    sent = capture_otp_delivery(monkeypatch, [123456])

    assert asyncio.run(EmailOtpService.issue("student@example.edu", "registration", None))
    assert "123456" in sent[0]
    assert asyncio.run(
        AuthService.verify_registration_email("student@example.edu", "123456")
    )
    account = InMemoryStore.users["student@example.edu"]
    assert account["email_verified"] is True
    assert account["is_verified"] is True
    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.verify_registration_email("student@example.edu", "123456"))
    assert error.value.status_code == 400


def test_u19_wrong_and_expired_registration_codes_fail(monkeypatch):
    add_user()
    capture_otp_delivery(monkeypatch, [123456])
    asyncio.run(EmailOtpService.issue("student@example.edu", "registration", None))

    with pytest.raises(HTTPException) as wrong_code:
        asyncio.run(AuthService.verify_registration_email("student@example.edu", "654321"))
    assert wrong_code.value.status_code == 400

    challenge = InMemoryStore.email_challenges[("student@example.edu", "registration")]
    challenge["expires_at"] = 0
    with pytest.raises(HTTPException) as expired_code:
        asyncio.run(AuthService.verify_registration_email("student@example.edu", "123456"))
    assert expired_code.value.status_code == 400
    assert InMemoryStore.users["student@example.edu"]["email_verified"] is False


def test_u20_resending_invalidates_old_otp_and_purposes_are_separate(monkeypatch):
    add_user()
    capture_otp_delivery(monkeypatch, [123456, 654321, 246810, 135790])

    asyncio.run(EmailOtpService.issue("student@example.edu", "registration", None))
    asyncio.run(EmailOtpService.issue("student@example.edu", "registration", None))
    assert not asyncio.run(
        EmailOtpService.consume("student@example.edu", "registration", "123456", None)
    )
    assert asyncio.run(
        EmailOtpService.consume("student@example.edu", "registration", "654321", None)
    )

    asyncio.run(EmailOtpService.issue("student@example.edu", "registration", None))
    asyncio.run(EmailOtpService.issue("student@example.edu", "password_reset", None))
    assert not asyncio.run(
        EmailOtpService.consume("student@example.edu", "password_reset", "246810", None)
    )
    assert not asyncio.run(
        EmailOtpService.consume("student@example.edu", "registration", "135790", None)
    )
    assert asyncio.run(
        EmailOtpService.consume("student@example.edu", "registration", "246810", None)
    )
    assert asyncio.run(
        EmailOtpService.consume("student@example.edu", "password_reset", "135790", None)
    )


def test_u21_password_reset_validates_policy_and_consumes_one_time_code(monkeypatch):
    account = add_user(email_verified=True, is_verified=True)
    capture_otp_delivery(monkeypatch, [123456])
    asyncio.run(EmailOtpService.issue("student@example.edu", "password_reset", None))

    with pytest.raises(ValueError):
        ResetPasswordRequest(
            email="student@example.edu",
            otp="123456",
            new_password="NewPassword2",
            confirm_password="DifferentPassword3",
        )
    with pytest.raises(ValueError):
        ResetPasswordRequest(
            email="student@example.edu",
            otp="123456",
            new_password="weakpassword",
            confirm_password="weakpassword",
        )

    request = ResetPasswordRequest(
        email="student@example.edu",
        otp="123456",
        new_password="NewPassword2",
        confirm_password="NewPassword2",
    )
    asyncio.run(AuthService.reset_password(request))
    assert verify_password("NewPassword2", account["password"])
    assert not verify_password("OldPassword1", account["password"])
    with pytest.raises(HTTPException) as replay:
        asyncio.run(AuthService.reset_password(request))
    assert replay.value.status_code == 400


def test_u22_reset_response_does_not_disclose_account_existence(monkeypatch):
    async def issue(email, purpose, session):
        return email == "known@example.edu"

    monkeypatch.setattr(EmailOtpService, "issue", staticmethod(issue))
    known = asyncio.run(AuthService.verify_reset_email("known@example.edu"))
    unknown = asyncio.run(AuthService.verify_reset_email("missing@example.edu"))
    assert known == unknown
    assert "If an eligible account exists" in known["message"]


def test_u22_email_delivery_failure_returns_error_not_success(monkeypatch):
    add_user(email_verified=True)

    async def failed_delivery(message):
        raise httpx.ConnectError("test delivery failure")

    monkeypatch.setattr(EmailOtpService, "_send_message", staticmethod(failed_delivery))
    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.verify_reset_email("student@example.edu"))

    assert error.value.status_code == 503


def test_u23_rate_limits_email_and_ip_at_boundaries_with_retry_after(monkeypatch):
    monkeypatch.setattr("app.services.request_rate_limiter.time.monotonic", lambda: 100.0)

    async def enforce(email, ip="127.0.0.1"):
        request = SimpleNamespace(client=SimpleNamespace(host=ip))
        await _enforce_email_rate_limit(
            request,
            action="registration",
            email=email,
            email_max_requests=3,
            ip_max_requests=8,
        )

    for _ in range(3):
        asyncio.run(enforce("same@example.edu"))
    with pytest.raises(HTTPException) as email_limit:
        asyncio.run(enforce("same@example.edu"))
    assert email_limit.value.status_code == 429
    assert email_limit.value.headers["Retry-After"] == "60"

    for index in range(8):
        asyncio.run(enforce(f"user{index}@example.edu", ip="192.0.2.10"))
    with pytest.raises(HTTPException) as ip_limit:
        asyncio.run(enforce("ninth@example.edu", ip="192.0.2.10"))
    assert ip_limit.value.status_code == 429
    assert ip_limit.value.headers["Retry-After"] == "60"


class FakeResult:
    def __init__(self, *, row=None, value=None):
        self.row = row
        self.value = value

    def mappings(self):
        return self

    def one_or_none(self):
        return self.row

    def scalar_one(self):
        return self.value

    def scalar_one_or_none(self):
        return self.value


class FakeAdminSession:
    def __init__(self, current=None, *, admin_count=2, linked_records=False, delete_role=None):
        self.current = current
        self.admin_count = admin_count
        self.linked_records = linked_records
        self.delete_role = delete_role
        self.calls = []
        self.updated_profile = None
        self.commits = 0

    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        params = params or {}
        self.calls.append((sql, params))
        if "COALESCE(s.full_name" in sql:
            return FakeResult(row=self.current)
        if "SELECT profiles.user_id" in sql:
            return FakeResult(row=self.updated_profile)
        if "SELECT EXISTS" in sql:
            return FakeResult(value=self.linked_records)
        if "COUNT(*) FROM public.users WHERE role = 'ADMIN'" in sql:
            return FakeResult(value=self.admin_count)
        if "SELECT role FROM public.users" in sql:
            return FakeResult(value=self.delete_role)
        if "UPDATE public.users SET role" in sql:
            self.updated_profile = {
                "user_id": params["user_id"],
                "role": params["role"].lower(),
                "full_name": self.current["full_name"],
                "username": self.current["username"],
                "email": self.current["email"],
                "phone": self.current.get("phone"),
                "is_verified": self.current["is_verified"],
            }
        return FakeResult()

    async def commit(self):
        self.commits += 1


def test_u24_admin_operations_enforce_role_and_database_requirements():
    session = FakeAdminSession()
    for operation in ("update", "delete"):
        with pytest.raises(HTTPException) as forbidden:
            if operation == "update":
                asyncio.run(
                    AuthService.update_admin_user(
                        {"user_id": 1, "role": "teacher"}, 2, {"role": "admin"}, session
                    )
                )
            else:
                asyncio.run(
                    AuthService.delete_admin_user(
                        {"user_id": 1, "role": "teacher"}, 2, session
                    )
                )
        assert forbidden.value.status_code == 403

    with pytest.raises(HTTPException) as unavailable:
        asyncio.run(
            AuthService.update_admin_user(
                {"user_id": 1, "role": "admin"}, 2, {"is_verified": True}, None
            )
        )
    assert unavailable.value.status_code == 503
    with pytest.raises(HTTPException) as forbidden_list:
        asyncio.run(AuthService.list_users_page({"user_id": 2, "role": "student"}))
    assert forbidden_list.value.status_code == 403


def test_u25_admin_role_change_preserves_profile_and_blocks_prohibited_changes():
    actor = {"user_id": 1, "role": "admin"}
    with pytest.raises(HTTPException) as self_change:
        asyncio.run(
            AuthService.update_admin_user(actor, 1, {"role": "teacher"}, FakeAdminSession())
        )
    assert self_change.value.status_code == 409

    current = {
        "user_id": 5,
        "role": "STUDENT",
        "full_name": "Existing Name",
        "username": "existing",
        "email": "existing@example.edu",
        "password_hash": "hashed-password",
        "phone": "+15555550123",
        "is_verified": True,
        "cr_status": True,
    }
    session = FakeAdminSession(current)
    changed = asyncio.run(
        AuthService.update_admin_user(actor, 5, {"role": "teacher"}, session)
    )
    teacher_insert = next(
        params for sql, params in session.calls if "INSERT INTO public.teachers" in sql
    )
    assert changed["role"] == "teacher"
    assert all(teacher_insert[field] == current[field] for field in (
        "full_name", "username", "email", "password_hash", "phone", "is_verified"
    ))
    assert session.commits == 1

    last_admin = {
        **current,
        "user_id": 1,
        "role": "ADMIN",
        "phone": None,
    }
    with pytest.raises(HTTPException) as last_admin_change:
        asyncio.run(
            AuthService.update_admin_user(
                {"user_id": 2, "role": "admin"},
                1,
                {"role": "teacher"},
                FakeAdminSession(last_admin, admin_count=1),
            )
        )
    assert last_admin_change.value.status_code == 409


def test_u26_role_change_is_blocked_when_teacher_has_courses():
    teacher = {
        "user_id": 8,
        "role": "TEACHER",
        "full_name": "Course Owner",
        "username": "courseowner",
        "email": "teacher@example.edu",
        "password_hash": "hash",
        "phone": None,
        "is_verified": True,
        "cr_status": False,
    }
    session = FakeAdminSession(teacher, linked_records=True)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            AuthService.update_admin_user(
                {"user_id": 1, "role": "admin"}, 8, {"role": "student"}, session
            )
        )

    assert error.value.status_code == 409
    assert not any("DELETE FROM public.teachers" in sql for sql, _ in session.calls)
    assert not any("INSERT INTO public.students" in sql for sql, _ in session.calls)


def test_u27_admin_deletion_blocks_self_last_admin_and_missing_user():
    actor = {"user_id": 1, "role": "admin"}
    with pytest.raises(HTTPException) as self_delete:
        asyncio.run(AuthService.delete_admin_user(actor, 1, FakeAdminSession()))
    assert self_delete.value.status_code == 409

    with pytest.raises(HTTPException) as last_admin:
        asyncio.run(
            AuthService.delete_admin_user(
                actor, 2, FakeAdminSession(admin_count=1, delete_role="ADMIN")
            )
        )
    assert last_admin.value.status_code == 409

    with pytest.raises(HTTPException) as missing:
        asyncio.run(AuthService.delete_admin_user(actor, 999, FakeAdminSession()))
    assert missing.value.status_code == 404


def test_u28_admin_user_listing_filters_searches_and_paginates_with_consistent_counts():
    for user_id, role, name, email, verified in (
        (1, "student", "A Student", "a@example.edu", True),
        (2, "teacher", "B Teacher", "b@example.edu", False),
        (3, "student", "C Student", "c@example.edu", False),
        (4, "admin", "D Admin", "d@example.edu", True),
    ):
        add_user(
            email=email,
            role=role,
            user_id=user_id,
            full_name=name,
            is_verified=verified,
        )

    admin = {"user_id": 4, "role": "admin"}
    page = asyncio.run(
        list_users(role=None, search=None, limit=2, offset=1, user=admin, session=None)
    )
    assert [item["user_id"] for item in page["data"]] == [2, 3]
    assert page["meta"] == {
        "total": 4,
        "pending_count": 2,
        "limit": 2,
        "offset": 1,
        "has_more": True,
    }

    filtered = asyncio.run(
        list_users(
            role="student", search="STUDENT", limit=10, offset=0,
            user=admin, session=None,
        )
    )
    assert [item["user_id"] for item in filtered["data"]] == [1, 3]
    assert filtered["meta"]["total"] == 2
    assert filtered["meta"]["pending_count"] == 1
    assert filtered["meta"]["has_more"] is False
