import asyncio

import pytest
from fastapi import HTTPException

from app.api.v1.routes.auth import list_users
from app.repositories.in_memory_store import InMemoryStore
from app.schemas.auth import AdminUserUpdate
from app.services.auth_service import AuthService


class FakeResult:
    def __init__(self, row=None, value=None):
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


@pytest.fixture(autouse=True)
def reset_memory_store(monkeypatch):
    InMemoryStore.reset()
    monkeypatch.setattr("app.config.settings.storage_backend", "memory")
    yield
    InMemoryStore.reset()


def add_user(email="student@example.edu", role="student", user_id=1, **overrides):
    account = {
        "user_id": user_id,
        "full_name": "Test Student",
        "username": f"user{user_id}",
        "email": email,
        "role": role,
        "phone": None,
        "is_verified": False,
    }
    account.update(overrides)
    InMemoryStore.users[email] = account
    return account


def test_admin_user_updates_reject_role_changes():
    with pytest.raises(ValueError):
        AdminUserUpdate(role="teacher", is_verified=False)

    assert AdminUserUpdate(is_verified=False).is_verified is False


def test_c20_non_admin_operations_require_admin_and_database_session():
    session = FakeAdminSession()
    for operation in ("update", "delete"):
        with pytest.raises(HTTPException) as forbidden:
            if operation == "update":
                asyncio.run(
                    AuthService.update_admin_user(
                        {"user_id": 1, "role": "teacher"},
                        2,
                        {"role": "admin"},
                        session,
                    )
                )
            else:
                asyncio.run(
                    AuthService.delete_admin_user(
                        {"user_id": 1, "role": "teacher"},
                        2,
                        session,
                    )
                )
        assert forbidden.value.status_code == 403

    with pytest.raises(HTTPException) as unavailable:
        asyncio.run(
            AuthService.update_admin_user(
                {"user_id": 1, "role": "admin"},
                2,
                {"is_verified": True},
                None,
            )
        )
    assert unavailable.value.status_code == 503

    with pytest.raises(HTTPException) as forbidden_list:
        asyncio.run(AuthService.list_users_page({"user_id": 2, "role": "student"}))
    assert forbidden_list.value.status_code == 403


def test_c21_admin_role_change_preserves_profile_and_blocks_self_or_last_admin_changes():
    actor = {"user_id": 1, "role": "admin"}
    with pytest.raises(HTTPException) as self_change:
        asyncio.run(
            AuthService.update_admin_user(
                actor,
                1,
                {"role": "teacher"},
                FakeAdminSession(),
            )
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
    assert all(
        teacher_insert[field] == current[field]
        for field in ("full_name", "username", "email", "password_hash", "phone", "is_verified")
    )
    assert session.commits == 1

    last_admin = {**current, "user_id": 1, "role": "ADMIN", "phone": None}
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


def test_c22_role_change_is_blocked_when_teacher_has_courses():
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
                {"user_id": 1, "role": "admin"},
                8,
                {"role": "student"},
                session,
            )
        )

    assert error.value.status_code == 409
    assert not any("DELETE FROM public.teachers" in sql for sql, _ in session.calls)
    assert not any("INSERT INTO public.students" in sql for sql, _ in session.calls)


def test_c23_admin_deletion_blocks_self_last_admin_and_missing_user():
    actor = {"user_id": 1, "role": "admin"}
    with pytest.raises(HTTPException) as self_delete:
        asyncio.run(
            AuthService.delete_admin_user(actor, 1, FakeAdminSession())
        )
    assert self_delete.value.status_code == 409

    with pytest.raises(HTTPException) as last_admin:
        asyncio.run(
            AuthService.delete_admin_user(
                actor,
                2,
                FakeAdminSession(admin_count=1, delete_role="ADMIN"),
            )
        )
    assert last_admin.value.status_code == 409

    with pytest.raises(HTTPException) as missing:
        asyncio.run(
            AuthService.delete_admin_user(actor, 999, FakeAdminSession())
        )
    assert missing.value.status_code == 404


def test_c24_admin_listing_filters_searches_paginates_and_counts_pending_users():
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
        list_users(
            role=None,
            search=None,
            limit=2,
            offset=1,
            user=admin,
            session=None,
        )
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
        AuthService.list_users_page(
            admin,
            role="student",
            search="student",
            limit=10,
            offset=0,
            session=None,
        )
    )
    assert [item["user_id"] for item in filtered[0]] == [1, 3]
    assert filtered[1] == 2
    assert filtered[2] == 1
