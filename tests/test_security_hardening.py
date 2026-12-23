"""Sign-in limits, session ending, private data and request limits.

The last test needs TEST_DATABASE_URL (see test_assignment_flow_postgres.py) and is skipped without it.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import os
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import jwt
import pytest
from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.core import middleware
from app.core.security import (
    create_access_token,
    decode_access_token,
    ensure_token_not_revoked,
    hash_password,
    verify_password,
)
from app.main import app
from app.repositories.announcement_repository import AnnouncementRepository
from app.repositories.class_material_repository import ClassMaterialRepository
from app.repositories.course_repository import CourseRepository
from app.repositories.in_memory_store import InMemoryStore
from app.schemas.auth import UserLogin
from app.services import auth_service
from app.services.auth_service import AuthService
from app.services.class_material_service import ClassMaterialService
from app.services.course_service import CourseService
from app.services.request_rate_limiter import RequestRateLimiter

STUDENT = {"user_id": 10, "role": "student", "email": "s@example.edu"}
TEACHER = {"user_id": 1, "role": "teacher", "email": "t@example.edu"}
URL = os.environ.get("TEST_DATABASE_URL", "")


def call(method, path, *, target=app, **kwargs):
    async def send():
        transport = httpx.ASGITransport(app=target)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(send())


@pytest.fixture
def account(monkeypatch):
    user = {
        "user_id": 10,
        "email": "s@example.edu",
        "username": "s",
        "full_name": "S",
        "role": "student",
        "password": hash_password("OldPassword1"),
    }
    monkeypatch.setattr(settings, "storage_backend", "memory")
    monkeypatch.setattr(InMemoryStore, "users", {user["email"]: user})
    monkeypatch.setattr(InMemoryStore, "revoked_tokens", set())
    monkeypatch.setattr("app.services.request_rate_limiter._RATE_LIMIT_BUCKETS", {})
    return user


def sign_in(password="OldPassword1", email="s@example.edu"):
    return asyncio.run(AuthService.login(UserLogin(email=email, password=password)))


def test_password_guessing_is_limited_per_account(account):
    body = {"email": "s@example.edu", "password": "wrong"}
    codes = [call("POST", "/api/v1/auth/login", json=body).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]
    other = call("POST", "/api/v1/auth/login", json={**body, "email": "other@example.edu"})
    assert other.status_code == 401


def test_unknown_email_costs_the_same_password_check(account, monkeypatch):
    checked = []

    async def verify(password, hashed):
        checked.append(hashed)
        return verify_password(password, hashed)

    monkeypatch.setattr(auth_service, "verify_password_async", verify)
    for email in ("s@example.edu", "nobody@example.edu"):
        with pytest.raises(HTTPException) as error:
            sign_in("wrong", email)
        assert error.value.status_code == 401
        assert error.value.detail == "Invalid email or password"
    assert len(checked) == 2
    assert checked[0][:7] == checked[1][:7]  # same bcrypt version and cost


def test_password_change_ends_older_refresh_tokens(account):
    old = sign_in()["refresh_token"]
    renewed = asyncio.run(AuthService.refresh(old))["refresh_token"]
    account["password"] = hash_password("NewPassword1")
    with pytest.raises(HTTPException) as error:
        asyncio.run(AuthService.refresh(renewed))
    assert error.value.status_code == 401
    assert asyncio.run(AuthService.refresh(sign_in("NewPassword1")["refresh_token"]))


def test_jwt_rejects_none_alg_forged_expired_and_missing_claims(account):
    now = datetime.now(timezone.utc)
    base = {
        "sub": account["email"],
        "role": "student",
        "type": "access",
        "jti": "jti-test-1",
        "uid": account["user_id"],
        "iat": now,
        "exp": now + timedelta(minutes=15),
    }

    none_token = jwt.encode(base, "", algorithm="none")
    forged_secret_token = jwt.encode(base, "wrong-secret-key-of-sufficient-length-32", algorithm=settings.jwt_algorithm)
    wrong_alg_token = jwt.encode(base, settings.jwt_secret_key, algorithm="HS512")
    expired_token = jwt.encode({**base, "exp": now - timedelta(minutes=1)}, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    missing_exp = {k: v for k, v in base.items() if k != "exp"}
    missing_exp_token = jwt.encode(missing_exp, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    tampered_role_token = jwt.encode({**base, "role": "admin"}, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)

    for bad_token in (
        none_token,
        forged_secret_token,
        wrong_alg_token,
        expired_token,
        missing_exp_token,
        tampered_role_token,
    ):
        response = call("GET", "/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_token}"})
        assert response.status_code == 401


def test_jwt_type_confusion_and_replay_rejected(account):
    tokens = sign_in()
    access_token = tokens["access_token"]
    refresh_token = tokens["refresh_token"]

    # Refresh token rejected as Bearer access token
    assert call("GET", "/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh_token}"}).status_code == 401
    # Access token rejected at refresh endpoint
    assert call("POST", "/api/v1/auth/refresh", json={"refresh_token": access_token}).status_code == 401

    # Rotate refresh token and reject replay of the old refresh token
    rotated = call("POST", "/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert rotated.status_code == 200
    new_access = rotated.json()["data"]["access_token"]
    new_refresh = rotated.json()["data"]["refresh_token"]
    assert call("POST", "/api/v1/auth/refresh", json={"refresh_token": refresh_token}).status_code == 401

    # Logout and reject replay of the revoked access token
    logout_res = call(
        "POST",
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {new_access}"},
        json={"refresh_token": new_refresh},
    )
    assert logout_res.status_code == 204
    assert call("GET", "/api/v1/auth/me", headers={"Authorization": f"Bearer {new_access}"}).status_code == 401


def test_costly_actions_are_limited_per_user(monkeypatch):
    monkeypatch.setattr("app.services.request_rate_limiter._RATE_LIMIT_BUCKETS", {})

    async def use(user):
        await RequestRateLimiter.enforce_user("quiz_generation", user, max_requests=2)

    asyncio.run(use(TEACHER))
    asyncio.run(use(TEACHER))
    with pytest.raises(HTTPException) as error:
        asyncio.run(use(TEACHER))
    assert error.value.status_code == 429
    asyncio.run(use(STUDENT))


def test_responses_carry_security_headers_and_no_cookie_cors(monkeypatch):
    response = call("GET", "/api/v1/courses", headers={"Origin": "https://evil.example", "Cookie": "a=b"})
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"
    assert "access-control-allow-credentials" not in response.headers
    assert "access-control-allow-origin" not in response.headers
    trusted = call("GET", "/api/v1/courses", headers={"Origin": "http://localhost:5173"})
    assert trusted.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-credentials" not in trusted.headers
    assert "strict-transport-security" not in response.headers
    monkeypatch.setattr(settings, "environment", "production")
    assert "strict-transport-security" in call("GET", "/health/live").headers


def test_repository_updates_reject_unknown_sql_columns():
    with pytest.raises(ValueError):
        asyncio.run(AnnouncementRepository(None).update(1, {"title; DROP TABLE users; --": "x"}))
    with pytest.raises(ValueError):
        asyncio.run(CourseRepository(None).update(1, {"teacher_id": 2}))
    with pytest.raises(ValueError):
        asyncio.run(ClassMaterialRepository(None).update(1, {"status": "PUBLISHED"}))


@pytest.mark.parametrize("chunked", [False, True])
def test_oversized_body_is_refused(monkeypatch, chunked):
    monkeypatch.setattr(middleware, "MAX_BODY_BYTES", 1000)
    small = FastAPI()
    small.add_middleware(middleware.BodySizeLimitMiddleware)

    @small.post("/echo")
    async def echo(request: Request):
        return {"size": len(await request.body())}

    async def chunks(count):
        for _ in range(count):
            yield b"x" * 100

    def post(count):
        content = chunks(count) if chunked else b"x" * 100 * count
        return call("POST", "/echo", target=small, content=content)

    assert post(10).json() == {"size": 1000}
    assert post(11).status_code == 413


@pytest.mark.parametrize(
    ("path", "compressed"),
    [
        ("/api/v1/submissions/4/files/9", False),
        ("/api/v1/submissions/4/file", False),
        ("/api/v1/assignments/4/attachments/9", False),
        ("/api/v1/materials/4/files/9/download", False),
        ("/api/v1/courses/4/assignments", True),
    ],
)
def test_only_file_downloads_skip_gzip(path, compressed):
    small = FastAPI()
    small.add_middleware(middleware.DownloadAwareGZipMiddleware)

    @small.get("/{rest:path}")
    async def big(rest: str):
        return {"data": "x" * 5000}

    response = call("GET", path, target=small, headers={"Accept-Encoding": "gzip"})
    assert (response.headers.get("content-encoding") == "gzip") is compressed


@pytest.fixture
def materials(monkeypatch):
    rows = {
        1: {"material_id": 1, "course_id": 5, "posted_by": 1, "status": "DRAFT", "title": "Notes"},
        2: {"material_id": 2, "course_id": 5, "posted_by": 1, "status": "PUBLISHED"},
    }
    file = {"file_id": 7, "file_name": "a.pdf", "storage_bucket": "private", "storage_url": "materials/5/x.pdf"}

    async def get_by_id(self, material_id, **_):
        return dict(rows[material_id])

    async def list_for_course(self, _course_id):
        return [dict(row) for row in rows.values()]

    async def list_files(self, _material_id):
        return [dict(file)]

    async def list_files_by_material(self, material_ids):
        return {material_id: [dict(file)] for material_id in material_ids}

    async def access(*_args, **_kwargs):
        return {}

    for function in (get_by_id, list_for_course, list_files, list_files_by_material):
        monkeypatch.setattr(ClassMaterialRepository, function.__name__, function)
    monkeypatch.setattr(CourseService, "require_course_access", staticmethod(access))


def test_students_never_see_draft_materials(materials):
    session = object()
    listed = asyncio.run(ClassMaterialService.list_materials(5, STUDENT, session))
    assert [item["material_id"] for item in listed] == [2]
    assert len(asyncio.run(ClassMaterialService.list_materials(5, TEACHER, session))) == 2
    for read in (
        lambda: ClassMaterialService.get_material(1, STUDENT, session),
        lambda: ClassMaterialService.get_file_url(1, 7, STUDENT, session),
        lambda: ClassMaterialService.download_file(1, 7, STUDENT, session),
    ):
        with pytest.raises(HTTPException) as error:
            asyncio.run(read())
        assert error.value.status_code == 404


def test_material_responses_do_not_reveal_storage_location(materials):
    one = asyncio.run(ClassMaterialService.get_material(2, STUDENT, object()))
    many = asyncio.run(ClassMaterialService.list_materials(5, STUDENT, object()))
    assert one["files"] == many[0]["files"] == [{"file_id": 7, "file_name": "a.pdf"}]


def test_publishing_reads_the_announcement_with_the_teachers_identity(materials, monkeypatch):
    """A commit clears the identity; without it the access policies hide the new announcement."""
    steps = []

    class Session:
        async def commit(self):
            steps.append("commit")

        async def execute(self, statement, _parameters):
            steps.append("identity" if "set_config" in str(statement) else "read")
            return self

        def mappings(self):
            return self

        def one(self):
            return {"announcement_id": 1}

    async def owner(*_args, **_kwargs):
        return {}

    async def publish(self, material_id, **_):
        return {"material_id": material_id, "files": []}, True

    monkeypatch.setattr(ClassMaterialService, "_require_course_teacher", staticmethod(owner))
    monkeypatch.setattr(ClassMaterialRepository, "publish", publish)
    monkeypatch.setattr("app.core.background.spawn_background", lambda coroutine: coroutine.close())
    asyncio.run(ClassMaterialService.publish_material(1, TEACHER, Session()))
    assert steps == ["commit", "identity", "read"]


def test_students_get_only_their_own_row_from_the_roster(monkeypatch):
    async def members(self, _course_id):
        return [{"student_id": 10, "email": "s@example.edu"}, {"student_id": 11, "email": "o@example.edu"}]

    async def access(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(CourseRepository, "list_members", members)
    monkeypatch.setattr(CourseService, "require_course_access", staticmethod(access))
    own = asyncio.run(CourseService.list_members(5, STUDENT, object()))
    assert [row["student_id"] for row in own] == [10]
    assert len(asyncio.run(CourseService.list_members(5, TEACHER, object()))) == 2


@pytest.mark.skipif(
    urlsplit(URL).hostname not in ("127.0.0.1", "localhost"),
    reason="TEST_DATABASE_URL must point at a throwaway local PostgreSQL",
)
@pytest.mark.parametrize("role", ["postgres", "classoverflow_app"])
def test_blocked_or_deleted_account_loses_access_at_once(role):
    async def scenario():
        engine = create_async_engine(
            URL.replace("postgresql://", "postgresql+asyncpg://", 1),
            poolclass=NullPool,
            connect_args={"server_settings": {"role": role}},
        )
        owner = create_async_engine(
            URL.replace("postgresql://", "postgresql+asyncpg://", 1), poolclass=NullPool
        )
        name = f"blocked{uuid4().hex[:10]}"
        email = f"{name}@example.edu"

        async def run(sql, **values):
            async with owner.begin() as connection:
                result = await connection.execute(text(sql), values)
                return result.scalar_one() if result.returns_rows else None

        async def allowed():
            async with AsyncSession(engine) as session:
                try:
                    await ensure_token_not_revoked(token, session)
                    return True
                except HTTPException as error:
                    assert error.status_code == 401
                    return False

        try:
            user_id = await run("INSERT INTO users (role) VALUES ('STUDENT') RETURNING user_id")
            await run(
                "INSERT INTO students (student_id, full_name, username, email, password_hash, "
                "is_verified, email_verified) VALUES (:id, :name, :name, :email, :hash, TRUE, TRUE)",
                id=user_id, name=name, email=email, hash="x" * 60,
            )
            token = decode_access_token(create_access_token(email, "student", user_id))
            assert await allowed()
            await run("UPDATE students SET is_verified = FALSE WHERE student_id = :id", id=user_id)
            assert not await allowed()
            await run("UPDATE students SET is_verified = TRUE WHERE student_id = :id", id=user_id)
            assert await allowed()
            await run("DELETE FROM users WHERE user_id = :id", id=user_id)
            assert not await allowed()
        finally:
            await engine.dispose()
            await owner.dispose()

    asyncio.run(scenario())
