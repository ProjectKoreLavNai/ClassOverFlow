import asyncio
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi import HTTPException

from app.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.repositories.in_memory_store import InMemoryStore
from app.schemas.auth import (
    AdminUserUpdate,
    EmailOtpRequest,
    RefreshRequest,
    UserLogin,
    UserRegister,
    UserUpdate,
)
from app.services.auth_service import AuthService


PASSWORD = "TestPassword1"


@pytest.fixture(autouse=True)
def clear_memory_store(monkeypatch):
    InMemoryStore.reset()
    monkeypatch.setattr(settings, "storage_backend", "memory")
    yield
    InMemoryStore.reset()


def registration_payload(**overrides):
    values = {
        "full_name": "Test User",
        "username": "testuser",
        "email": "testuser@example.edu",
        "password": PASSWORD,
        "phone": "01712345678",
    }
    return UserRegister(**{**values, **overrides})


def test_aua_u1_registration_accepts_roles_and_defaults_to_student():
    assert registration_payload().role == "student"
    assert registration_payload(role="student").role == "student"
    assert registration_payload(role="teacher").role == "teacher"


def test_aua_u2_registration_accepts_name_and_username_length_boundaries():
    assert registration_payload(full_name="A").full_name == "A"
    assert registration_payload(full_name="A" * 100).full_name == "A" * 100
    assert registration_payload(username="abc").username == "abc"
    assert registration_payload(username="u" * 50).username == "u" * 50


@pytest.mark.parametrize(
    "overrides",
    [
        {"email": "not-an-email"},
        {"full_name": None},
        {"full_name": ""},
        {"full_name": "A" * 101},
        {"username": "ab"},
        {"username": "u" * 51},
    ],
)
def test_aua_u2_registration_rejects_invalid_email_name_and_username(overrides):
    with pytest.raises(ValueError):
        registration_payload(**overrides)


def test_aua_u2_registration_rejects_whitespace_only_full_name():
    with pytest.raises(ValueError):
        registration_payload(full_name="   ")


@pytest.mark.parametrize(
    "password",
    ["Aa1", "PASSWORD1", "password1", "Passwordx"],
)
def test_aua_u3_registration_rejects_weak_passwords(password):
    with pytest.raises(ValueError):
        registration_payload(password=password)


def test_aua_u3_registration_accepts_minimum_length_password():
    assert registration_payload(password="Aa1bcdef").password == "Aa1bcdef"


def test_aua_u4_registration_enforces_password_utf8_byte_boundary():
    seventy_two_bytes = "Aa1" + "é" * 34 + "b"
    seventy_three_bytes = seventy_two_bytes + "c"

    assert len(seventy_two_bytes.encode("utf-8")) == 72
    assert registration_payload(password=seventy_two_bytes).password == seventy_two_bytes
    with pytest.raises(ValueError):
        registration_payload(password=seventy_three_bytes)


@pytest.mark.parametrize("role", ["admin", "other"])
def test_aua_u5_registration_rejects_unsupported_roles(role):
    with pytest.raises(ValueError):
        registration_payload(role=role)


def test_aua_u7_login_validates_email_and_password_bounds():
    assert UserLogin(email="student@example.edu", password="x")
    assert UserLogin(email="student@example.edu", password="x" * 72)

    for email, password in (
        ("not-an-email", "x"),
        ("student@example.edu", ""),
        ("student@example.edu", "x" * 73),
        ("student@example.edu", "é" * 37),
    ):
        with pytest.raises(ValueError):
            UserLogin(email=email, password=password)


def test_aua_u8_refresh_token_and_otp_format_boundaries():
    assert RefreshRequest(refresh_token="token")
    assert EmailOtpRequest(email="student@example.edu", otp="123456")

    for token in ("",):
        with pytest.raises(ValueError):
            RefreshRequest(refresh_token=token)
    for otp in ("12345", "1234567", "12345a"):
        with pytest.raises(ValueError):
            EmailOtpRequest(email="student@example.edu", otp=otp)


def test_aua_u9_profile_update_validation_and_phone_length_boundary():
    assert UserUpdate(full_name="Updated Name", username="updateduser")
    assert UserUpdate(phone="p" * 20).phone == "p" * 20

    for payload in (
        {"unexpected": "value"},
        {"full_name": None},
        {"username": None},
        {"username": "ab"},
        {"full_name": "A" * 101},
        {"phone": "p" * 21},
    ):
        with pytest.raises(ValueError):
            UserUpdate(**payload)


def test_aua_u10_admin_user_update_only_accepts_verification_changes():
    assert AdminUserUpdate(is_verified=True).is_verified is True
    assert AdminUserUpdate(is_verified=False).is_verified is False

    for payload in ({}, {"role": "teacher"}, {"is_verified": True, "role": "admin"}):
        with pytest.raises(ValueError):
            AdminUserUpdate(**payload)


@pytest.mark.parametrize(
    "full_name",
    ["Kiyotaka Ayanokoji", "Anne-Marie O'Neil", "J. R. R. Tolkien", "Élodie"],
)
def test_registration_accepts_valid_full_names(full_name):
    assert registration_payload(full_name=full_name).full_name == full_name


@pytest.mark.parametrize("full_name", [" Test User", "Test2 User", "Test_User", "Test@User"])
def test_registration_rejects_invalid_full_names(full_name):
    with pytest.raises(ValueError):
        registration_payload(full_name=full_name)


@pytest.mark.parametrize("username", ["new user", "new\tuser"])
def test_registration_rejects_usernames_with_whitespace(username):
    with pytest.raises(ValueError):
        registration_payload(username=username)


@pytest.mark.parametrize(
    ("phone", "expected"),
    [
        ("01712345678", "+8801712345678"),
        ("+8801712345678", "+8801712345678"),
    ],
)
def test_registration_normalizes_bangladesh_phone_numbers(phone, expected):
    payload = registration_payload(phone=phone)

    assert payload.phone == expected


@pytest.mark.parametrize(
    "phone",
    [
        None,
        "",
        "1712345678",
        "0171234567",
        "017123456789",
        "01212345678",
        "017 12345678",
        "017-12345678",
        "+88001712345678",
        "+8801212345678",
        "+12025550123",
        "+880171234567A",
    ],
)
def test_registration_rejects_invalid_bangladesh_phone_numbers(phone):
    with pytest.raises(ValueError):
        registration_payload(phone=phone)


def verified_user(email="testuser@example.edu", user_id=1, role="student"):
    InMemoryStore.users[email] = {
        "user_id": user_id,
        "full_name": "Test User",
        "username": f"user{user_id}",
        "email": email,
        "password": hash_password(PASSWORD),
        "role": role,
        "phone": None,
        "email_verified": True,
        "is_verified": True,
    }


def test_u11_registration_normalizes_email_and_rejects_case_insensitive_duplicate_email():
    asyncio.run(AuthService.register(registration_payload(email="TestUser@Example.edu")))
    assert "testuser@example.edu" in InMemoryStore.users

    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.register(registration_payload(email="TESTUSER@example.edu")))

    assert error.value.status_code == 409


def test_u11_registration_rejects_case_insensitive_duplicate_username():
    asyncio.run(AuthService.register(registration_payload(username="TestUser")))

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            AuthService.register(
                registration_payload(username="testuser", email="another@example.edu")
            )
        )

    assert error.value.status_code == 409


def test_u12_registration_hashes_password_and_initializes_verification_flags():
    asyncio.run(AuthService.register(registration_payload()))
    account = InMemoryStore.users["testuser@example.edu"]

    assert "password" in account
    assert account["password"] != PASSWORD
    assert verify_password(PASSWORD, account["password"])
    assert "password_hash" not in account
    assert account["email_verified"] is False
    assert account["is_verified"] is False


@pytest.mark.parametrize(
    ("phone", "expected"),
    [
        ("01712345678", "+8801712345678"),
        ("+8801712345678", "+8801712345678"),
    ],
)
def test_registration_stores_phone_in_e164_format(phone, expected):
    asyncio.run(AuthService.register(registration_payload(phone=phone)))

    assert InMemoryStore.users["testuser@example.edu"]["phone"] == expected


def test_u13_login_succeeds_and_authentication_failures_are_generic():
    verified_user()
    login_result = asyncio.run(
        AuthService.login(
            UserLogin(email="TESTUSER@example.edu", password=PASSWORD)
        )
    )

    assert login_result["token_type"] == "bearer"
    assert login_result["user"] == {
        "email": "testuser@example.edu",
        "role": "student",
        "username": "user1",
    }

    errors = []
    for email, password in (
        ("testuser@example.edu", "WrongPassword1"),
        ("unknown@example.edu", PASSWORD),
    ):
        with pytest.raises(HTTPException) as error:
            asyncio.run(AuthService.login(UserLogin(email=email, password=password)))
        errors.append((error.value.status_code, error.value.detail))

    assert errors[0] == errors[1] == (401, "Invalid email or password")


@pytest.mark.parametrize(
    ("email_verified", "is_verified"),
    [(False, False), (False, True), (True, False)],
)
def test_u14_login_rejects_unverified_accounts(email_verified, is_verified):
    verified_user()
    InMemoryStore.users["testuser@example.edu"]["email_verified"] = email_verified
    InMemoryStore.users["testuser@example.edu"]["is_verified"] = is_verified

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            AuthService.login(
                UserLogin(email="testuser@example.edu", password=PASSWORD)
            )
        )

    assert error.value.status_code == 403


def test_u15_profile_lookup_and_update_return_the_callers_profile():
    verified_user()
    caller = {"user_id": 1, "role": "student"}

    profile = asyncio.run(AuthService.get_profile(caller))
    updated = asyncio.run(
        AuthService.update_profile(
            caller, {"full_name": "Updated Name", "username": "updateduser"}
        )
    )

    assert profile["user_id"] == 1
    assert profile["email"] == "testuser@example.edu"
    assert updated["user_id"] == 1
    assert updated["full_name"] == "Updated Name"
    assert updated["username"] == "updateduser"
    assert updated["email"] == "testuser@example.edu"


def test_u15_profile_update_rejects_duplicate_username_case_insensitively():
    verified_user()
    InMemoryStore.users["other@example.edu"] = {
        **InMemoryStore.users["testuser@example.edu"],
        "user_id": 2,
        "email": "other@example.edu",
        "username": "OtherUser",
    }

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            AuthService.update_profile(
                {"user_id": 1, "role": "student"}, {"username": "otheruser"}
            )
        )

    assert error.value.status_code == 409


@pytest.mark.parametrize("operation", ["get_profile", "update_profile"])
def test_u15_missing_profile_is_not_found(operation):
    caller = {"user_id": 999, "role": "student"}

    with pytest.raises(HTTPException) as error:
        if operation == "get_profile":
            asyncio.run(AuthService.get_profile(caller))
        else:
            asyncio.run(AuthService.update_profile(caller, {"full_name": "Missing"}))

    assert error.value.status_code == 404


@pytest.mark.parametrize("token_kind", ["malformed", "expired", "wrong_type", "revoked"])
def test_u16_refresh_rejects_invalid_tokens(token_kind):
    if token_kind == "malformed":
        token = "not-a-jwt"
    elif token_kind == "expired":
        now = datetime.now(timezone.utc)
        token = jwt.encode(
            {
                "sub": "testuser@example.edu",
                "role": "student",
                "type": "refresh",
                "jti": "expired-token",
                "uid": 1,
                "iat": now - timedelta(days=8),
                "exp": now - timedelta(days=1),
            },
            settings.jwt_secret_key,
            algorithm=settings.jwt_algorithm,
        )
    elif token_kind == "wrong_type":
        token = create_access_token("testuser@example.edu", "student", 1)
    else:
        token = create_refresh_token("testuser@example.edu", "student", 1)
        token_payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
        InMemoryStore.revoked_tokens.add(token_payload["jti"])

    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.refresh(token))

    assert error.value.status_code == 401


def test_u16_valid_refresh_token_is_single_use():
    verified_user()
    old_refresh_token = create_refresh_token("testuser@example.edu", "student", 1)

    refreshed = asyncio.run(AuthService.refresh(old_refresh_token))

    assert refreshed["access_token"]
    assert refreshed["refresh_token"] != old_refresh_token
    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.refresh(old_refresh_token))
    assert error.value.status_code == 401


def test_refresh_rejects_blocked_or_demoted_in_memory_account():
    verified_user()
    refresh_token = create_refresh_token("testuser@example.edu", "student", 1)

    InMemoryStore.users["testuser@example.edu"]["is_verified"] = False
    with pytest.raises(HTTPException) as blocked:
        asyncio.run(AuthService.refresh(refresh_token))
    assert blocked.value.status_code == 401

    InMemoryStore.users["testuser@example.edu"]["is_verified"] = True
    InMemoryStore.users["testuser@example.edu"]["role"] = "teacher"
    with pytest.raises(HTTPException) as demoted:
        asyncio.run(AuthService.refresh(refresh_token))
    assert demoted.value.status_code == 401


def test_u17_logout_revokes_both_tokens_and_rejects_repeated_logout():
    access_token = create_access_token("testuser@example.edu", "student", 1)
    refresh_token = create_refresh_token("testuser@example.edu", "student", 1)

    asyncio.run(AuthService.logout(access_token, refresh_token))

    for token, expected_type in (
        (access_token, "access"),
        (refresh_token, "refresh"),
    ):
        with pytest.raises(HTTPException) as error:
            decode_access_token(token, expected_type=expected_type)
        assert error.value.status_code == 401

    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.logout(access_token, refresh_token))
    assert error.value.status_code == 401


def test_u17_logout_rejects_tokens_from_different_users_without_revoking_them():
    access_token = create_access_token("testuser@example.edu", "student", 1)
    other_users_refresh_token = create_refresh_token(
        "other@example.edu", "student", 2
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.logout(access_token, other_users_refresh_token))

    assert error.value.status_code == 401
    assert decode_access_token(access_token)["sub"] == "testuser@example.edu"
    assert (
        decode_access_token(other_users_refresh_token, expected_type="refresh")["sub"]
        == "other@example.edu"
    )


def test_u18_tokens_have_expected_claims_expiry_types_and_unique_ids():
    verified_user()
    result = asyncio.run(
        AuthService.login(UserLogin(email="testuser@example.edu", password=PASSWORD))
    )
    access = decode_access_token(result["access_token"])
    refresh = decode_access_token(result["refresh_token"], expected_type="refresh")
    now = datetime.now(timezone.utc).timestamp()

    assert access["sub"] == refresh["sub"] == "testuser@example.edu"
    assert access["uid"] == refresh["uid"] == 1
    assert access["role"] == refresh["role"] == "student"
    assert access["type"] == "access"
    assert refresh["type"] == "refresh"
    assert access["jti"] and refresh["jti"] and access["jti"] != refresh["jti"]
    assert 0 < access["exp"] - now <= settings.access_token_expire_minutes * 60
    assert 0 < refresh["exp"] - now <= 7 * 24 * 60 * 60

    with pytest.raises(HTTPException) as error:
        decode_access_token(result["refresh_token"])
    assert error.value.status_code == 401
