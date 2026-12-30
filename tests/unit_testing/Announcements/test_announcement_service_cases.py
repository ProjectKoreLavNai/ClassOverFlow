#run: PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/Announcements/test_announcement_service_cases.py
import asyncio
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.repositories.in_memory_store import InMemoryStore
from app.schemas.announcement import AnnouncementCreate, AnnouncementUpdate
from app.services.announcement_service import AnnouncementService


@pytest.fixture(autouse=True)
def clear_memory_store(monkeypatch):
    InMemoryStore.reset()
    InMemoryStore.courses.update(
        {
            1: {
                "course_id": 1,
                "course_name": "Test Course",
                "course_code": "TEST-101",
                "teacher_email": "teacher@example.edu",
                "is_active": True,
            },
            2: {
                "course_id": 2,
                "course_name": "Other Course",
                "course_code": "TEST-102",
                "teacher_email": "teacher@example.edu",
                "is_active": True,
            },
        }
    )
    InMemoryStore.users.update(
        {
            "teacher@example.edu": {
                "user_id": 1,
                "email": "teacher@example.edu",
                "full_name": "Course Teacher",
                "role": "teacher",
            },
            "other-teacher@example.edu": {
                "user_id": 2,
                "email": "other-teacher@example.edu",
                "full_name": "Other Teacher",
                "role": "teacher",
            },
            "cr@example.edu": {
                "user_id": 10,
                "email": "cr@example.edu",
                "full_name": "Class Representative",
                "role": "student",
            },
            "student@example.edu": {
                "user_id": 11,
                "email": "student@example.edu",
                "full_name": "Enrolled Student",
                "role": "student",
            },
            "outsider@example.edu": {
                "user_id": 12,
                "email": "outsider@example.edu",
                "full_name": "Outside Student",
                "role": "student",
            },
            "admin@example.edu": {
                "user_id": 99,
                "email": "admin@example.edu",
                "full_name": "Administrator",
                "role": "admin",
            },
        }
    )
    InMemoryStore.memberships.update(
        {
            (1, "cr@example.edu"),
            (1, "student@example.edu"),
        }
    )
    InMemoryStore.course_representatives[1] = "cr@example.edu"

    async def skip_streaming(*args, **kwargs):
        return None

    monkeypatch.setattr(AnnouncementService, "_stream_announcement", skip_streaming)
    yield
    InMemoryStore.reset()


def user(email):
    profile = InMemoryStore.users[email]
    return {
        "user_id": profile["user_id"],
        "email": email,
        "role": profile["role"],
        "full_name": profile["full_name"],
    }


def announcement(announcement_id=1, course_id=1, **values):
    item = {
        "announcement_id": announcement_id,
        "course_id": course_id,
        "title": f"Title {announcement_id}",
        "content": f"Content {announcement_id}",
        "author_email": "teacher@example.edu",
    }
    item.update(values)
    InMemoryStore.announcements[announcement_id] = item
    return item


def test_a01_announcement_create_and_update_payload_validation():
    assert AnnouncementCreate(title="Valid title", content="Valid content").title == "Valid title"
    assert len(AnnouncementCreate(title="x" * 200, content="Content").title) == 200
    assert AnnouncementCreate(content="Valid content").title is None
    assert AnnouncementCreate(title="", content="Valid content").title is None
    assert AnnouncementCreate(title="   ", content="Valid content").title is None

    for payload in (
        {},
        {"title": "x" * 201, "content": "Content"},
        {"title": "Title", "content": ""},
        {"title": "Title", "content": "Content", "unexpected": True},
    ):
        with pytest.raises(ValidationError):
            AnnouncementCreate(**payload)

    assert AnnouncementUpdate(title="Updated title").model_dump(exclude_unset=True) == {
        "title": "Updated title"
    }
    assert AnnouncementUpdate(title=None).model_dump(exclude_unset=True) == {"title": None}
    for payload in ({"content": None}, {"unexpected": True}):
        with pytest.raises(ValidationError):
            AnnouncementUpdate(**payload)


def test_a02_course_teacher_can_create_announcement():
    result = asyncio.run(
        AnnouncementService.create_announcement(
            1,
            AnnouncementCreate(title="New title", content="New content"),
            user("teacher@example.edu"),
        )
    )

    assert result["course_id"] == 1
    assert result["author_email"] == "teacher@example.edu"
    assert result["title"] == "New title"
    assert result["content"] == "New content"
    assert InMemoryStore.announcements[result["announcement_id"]] == result


def test_a03_only_course_teacher_or_enrolled_class_representative_can_create():
    cr_result = asyncio.run(
        AnnouncementService.create_announcement(
            1,
            AnnouncementCreate(title="CR post", content="Content"),
            user("cr@example.edu"),
        )
    )
    assert cr_result["author_email"] == "cr@example.edu"

    InMemoryStore.course_representatives.pop(1)
    rejected_users = (
        user("student@example.edu"),
        user("cr@example.edu"),
        user("other-teacher@example.edu"),
        user("admin@example.edu"),
    )
    InMemoryStore.memberships.discard((1, "cr@example.edu"))
    for rejected_user in rejected_users:
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                AnnouncementService.create_announcement(
                    1,
                    AnnouncementCreate(title="Denied", content="Content"),
                    rejected_user,
                )
            )
        assert error.value.status_code == 403


def test_a04_archived_course_rejects_announcement_creation_without_mutation():
    InMemoryStore.courses[1]["is_active"] = False

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            AnnouncementService.create_announcement(
                1,
                AnnouncementCreate(title="Denied", content="Content"),
                user("teacher@example.edu"),
            )
        )

    assert error.value.status_code == 409
    assert not InMemoryStore.announcements


def test_a05_listing_requires_non_admin_course_access():
    announcement()
    assert len(asyncio.run(AnnouncementService.list_announcements(1, user("teacher@example.edu")))) == 1
    assert len(asyncio.run(AnnouncementService.list_announcements(1, user("student@example.edu")))) == 1

    for denied_user in (user("outsider@example.edu"), user("admin@example.edu")):
        with pytest.raises(HTTPException) as error:
            asyncio.run(AnnouncementService.list_announcements(1, denied_user))
        assert error.value.status_code == 403


def test_a06_listing_is_newest_first_and_scoped_to_course():
    for announcement_id in (1, 2, 3):
        announcement(announcement_id)
    announcement(4, course_id=2)

    results = asyncio.run(
        AnnouncementService.list_announcements(1, user("teacher@example.edu"))
    )

    assert [item["announcement_id"] for item in results] == [3, 2, 1]


def test_a07_pagination_returns_correct_slice_and_has_more_flag():
    for announcement_id in (1, 2, 3, 4):
        announcement(announcement_id)

    first_page = asyncio.run(
        AnnouncementService.list_announcements_page(
            1, user("teacher@example.edu"), limit=2, offset=0
        )
    )
    second_page = asyncio.run(
        AnnouncementService.list_announcements_page(
            1, user("teacher@example.edu"), limit=2, offset=2
        )
    )
    empty_page = asyncio.run(
        AnnouncementService.list_announcements_page(
            1, user("teacher@example.edu"), limit=2, offset=4
        )
    )

    assert [item["announcement_id"] for item in first_page[0]] == [4, 3]
    assert first_page[1] is True
    assert [item["announcement_id"] for item in second_page[0]] == [2, 1]
    assert second_page[1] is False
    assert empty_page == ([], False)


def test_a08_comments_are_included_only_when_requested():
    announcement()
    InMemoryStore.announcement_comments[1] = {
        "comment_id": 1,
        "announcement_id": 1,
        "user_id": 11,
        "user_email": "student@example.edu",
        "comment_text": "A comment",
        "created_at": None,
    }

    without_comments = asyncio.run(
        AnnouncementService.list_announcements(1, user("teacher@example.edu"))
    )
    with_comments = asyncio.run(
        AnnouncementService.list_announcements(
            1, user("teacher@example.edu"), include_comments=True
        )
    )

    assert "comments" not in without_comments[0]
    assert with_comments[0]["comments"] == [
        {
            **InMemoryStore.announcement_comments[1],
            "author_name": "Enrolled Student",
            "author_email": "student@example.edu",
            "author_role": "student",
        }
    ]
    InMemoryStore.announcements.clear()
    assert asyncio.run(
        AnnouncementService.list_announcements(
            1, user("teacher@example.edu"), include_comments=True
        )
    ) == []


def test_a09_get_announcement_handles_missing_and_inaccessible_requests():
    announcement()
    result = asyncio.run(
        AnnouncementService.get_announcement(1, user("student@example.edu"))
    )
    assert result["announcement_id"] == 1

    with pytest.raises(HTTPException) as missing_error:
        asyncio.run(
            AnnouncementService.get_announcement(999, user("teacher@example.edu"))
        )
    assert missing_error.value.status_code == 404

    for denied_user in (user("outsider@example.edu"), user("admin@example.edu")):
        with pytest.raises(HTTPException) as denied_error:
            asyncio.run(AnnouncementService.get_announcement(1, denied_user))
        assert denied_error.value.status_code == 403


def test_a10_update_requires_course_owner_and_preserves_omitted_fields():
    announcement()
    updated = asyncio.run(
        AnnouncementService.update_announcement(
            1, AnnouncementUpdate(title="Changed title"), user("teacher@example.edu")
        )
    )
    assert updated["title"] == "Changed title"
    assert updated["content"] == "Content 1"

    with pytest.raises(HTTPException) as missing_error:
        asyncio.run(
            AnnouncementService.update_announcement(
                999, AnnouncementUpdate(title="Missing"), user("teacher@example.edu")
            )
        )
    assert missing_error.value.status_code == 404

    for denied_user in (user("student@example.edu"), user("other-teacher@example.edu")):
        with pytest.raises(HTTPException) as denied_error:
            asyncio.run(
                AnnouncementService.update_announcement(
                    1, AnnouncementUpdate(title="Denied"), denied_user
                )
            )
        assert denied_error.value.status_code == 403
    assert InMemoryStore.announcements[1]["title"] == "Changed title"


def test_a11_delete_requires_course_owner_and_handles_missing_announcement():
    announcement()
    asyncio.run(
        AnnouncementService.delete_announcement(1, user("teacher@example.edu"))
    )
    assert 1 not in InMemoryStore.announcements

    with pytest.raises(HTTPException) as missing_error:
        asyncio.run(
            AnnouncementService.delete_announcement(
                999, user("teacher@example.edu")
            )
        )
    assert missing_error.value.status_code == 404

    announcement()
    for denied_user in (user("student@example.edu"), user("other-teacher@example.edu")):
        with pytest.raises(HTTPException) as denied_error:
            asyncio.run(AnnouncementService.delete_announcement(1, denied_user))
        assert denied_error.value.status_code == 403
    assert 1 in InMemoryStore.announcements


def test_a12_create_retrieve_edit_and_delete_announcement_without_title():
    created = asyncio.run(
        AnnouncementService.create_announcement(
            1,
            AnnouncementCreate(content="Title-less announcement"),
            user("teacher@example.edu"),
        )
    )
    announcement_id = created["announcement_id"]
    assert created["title"] is None

    retrieved = asyncio.run(
        AnnouncementService.get_announcement(
            announcement_id,
            user("student@example.edu"),
        )
    )
    assert retrieved["title"] is None
    assert retrieved["content"] == "Title-less announcement"

    updated = asyncio.run(
        AnnouncementService.update_announcement(
            announcement_id,
            AnnouncementUpdate(content="Updated title-less announcement"),
            user("teacher@example.edu"),
        )
    )
    assert updated["title"] is None
    assert updated["content"] == "Updated title-less announcement"

    updated = asyncio.run(
        AnnouncementService.update_announcement(
            announcement_id,
            AnnouncementUpdate(title=None),
            user("teacher@example.edu"),
        )
    )
    assert updated["title"] is None

    asyncio.run(
        AnnouncementService.delete_announcement(
            announcement_id,
            user("teacher@example.edu"),
        )
    )
    assert announcement_id not in InMemoryStore.announcements


def test_a13_optional_title_migration_and_ddl_are_consistent():
    migration = Path("app/db/migrations/040_optional_announcement_titles.sql").read_text()
    ddl = Path("app/db/ClassOverflow_db_DDL.txt").read_text()

    assert "ALTER TABLE public.announcements" in migration
    assert "ALTER COLUMN title DROP NOT NULL" in migration
    assert "title VARCHAR(200)," in ddl
