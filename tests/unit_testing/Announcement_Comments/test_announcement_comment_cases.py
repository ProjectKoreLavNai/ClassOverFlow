#run: PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/Announcement_Comments/test_announcement_comment_cases.py
import asyncio

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.repositories.in_memory_store import InMemoryStore
from app.schemas.announcement_comment import (
    AnnouncementCommentCreate,
    AnnouncementCommentUpdate,
)
from app.services.announcement_comment_service import AnnouncementCommentService


@pytest.fixture(autouse=True)
def clear_memory_store():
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
            "student@example.edu": {
                "user_id": 10,
                "email": "student@example.edu",
                "full_name": "Enrolled Student",
                "role": "student",
            },
            "second-student@example.edu": {
                "user_id": 11,
                "email": "second-student@example.edu",
                "full_name": "Second Student",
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
            (1, "student@example.edu"),
            (1, "second-student@example.edu"),
        }
    )
    InMemoryStore.announcements.update(
        {
            1: {
                "announcement_id": 1,
                "course_id": 1,
                "title": "Course announcement",
                "content": "Announcement content",
            },
            2: {
                "announcement_id": 2,
                "course_id": 2,
                "title": "Other course announcement",
                "content": "Other content",
            },
        }
    )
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


def seed_comment(
    comment_id=1,
    announcement_id=1,
    email="student@example.edu",
    comment_text="Existing comment",
):
    profile = InMemoryStore.users[email]
    comment = {
        "comment_id": comment_id,
        "announcement_id": announcement_id,
        "user_id": profile["user_id"],
        "user_email": email,
        "comment_text": comment_text,
        "created_at": None,
    }
    InMemoryStore.announcement_comments[comment_id] = comment
    return comment


def test_c01_comment_create_and_update_payload_validation():
    assert AnnouncementCommentCreate(comment_text="Valid text").comment_text == "Valid text"
    assert AnnouncementCommentUpdate(comment_text="Updated text").comment_text == "Updated text"

    for model in (AnnouncementCommentCreate, AnnouncementCommentUpdate):
        for payload in (
            {},
            {"comment_text": ""},
            {"comment_text": "   \t\n"},
            {"comment_text": "Valid text", "unexpected": True},
        ):
            with pytest.raises(ValidationError):
                model(**payload)


def test_c02_list_comments_scopes_results_and_enforces_announcement_access():
    seed_comment(comment_id=1)
    seed_comment(
        comment_id=2,
        announcement_id=2,
        email="second-student@example.edu",
    )

    results = asyncio.run(
        AnnouncementCommentService.list_comments(1, user("student@example.edu"))
    )

    assert len(results) == 1
    assert results[0]["announcement_id"] == 1
    assert results[0]["author_name"] == "Enrolled Student"
    assert results[0]["author_email"] == "student@example.edu"
    assert results[0]["author_role"] == "student"

    with pytest.raises(HTTPException) as inaccessible_error:
        asyncio.run(
            AnnouncementCommentService.list_comments(
                1, user("outsider@example.edu")
            )
        )
    assert inaccessible_error.value.status_code == 403

    with pytest.raises(HTTPException) as missing_error:
        asyncio.run(
            AnnouncementCommentService.list_comments(
                999, user("teacher@example.edu")
            )
        )
    assert missing_error.value.status_code == 404


@pytest.mark.parametrize(
    ("email", "role"),
    [
        ("student@example.edu", "student"),
        ("teacher@example.edu", "teacher"),
    ],
)
def test_c03_enrolled_student_and_course_teacher_can_create_comment(email, role):
    result = asyncio.run(
        AnnouncementCommentService.create_comment(
            1,
            AnnouncementCommentCreate(comment_text="New comment"),
            user(email),
        )
    )

    assert result["announcement_id"] == 1
    assert result["user_id"] == InMemoryStore.users[email]["user_id"]
    assert result["user_email"] == email
    assert result["comment_text"] == "New comment"
    assert result["author_name"] == InMemoryStore.users[email]["full_name"]
    assert result["author_email"] == email
    assert result["author_role"] == role
    assert InMemoryStore.announcement_comments[result["comment_id"]]["user_email"] == email


def test_c04_comment_creation_rejects_nonmembers_and_archived_courses():
    for denied_user in (
        user("outsider@example.edu"),
        user("other-teacher@example.edu"),
        user("admin@example.edu"),
    ):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                AnnouncementCommentService.create_comment(
                    1,
                    AnnouncementCommentCreate(comment_text="Denied"),
                    denied_user,
                )
            )
        assert error.value.status_code == 403

    InMemoryStore.courses[1]["is_active"] = False
    for enrolled_user in (user("student@example.edu"), user("teacher@example.edu")):
        with pytest.raises(HTTPException) as archived_error:
            asyncio.run(
                AnnouncementCommentService.create_comment(
                    1,
                    AnnouncementCommentCreate(comment_text="Denied"),
                    enrolled_user,
                )
            )
        assert archived_error.value.status_code == 409
    assert not InMemoryStore.announcement_comments


def test_c05_author_can_update_comment_but_other_student_and_teacher_cannot():
    seed_comment()

    updated = asyncio.run(
        AnnouncementCommentService.update_comment(
            1,
            1,
            AnnouncementCommentUpdate(comment_text="Edited comment"),
            user("student@example.edu"),
        )
    )
    assert updated["comment_text"] == "Edited comment"
    assert updated["author_name"] == "Enrolled Student"
    assert updated["author_email"] == "student@example.edu"
    assert updated["author_role"] == "student"

    for denied_user in (
        user("second-student@example.edu"),
        user("teacher@example.edu"),
    ):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                AnnouncementCommentService.update_comment(
                    1,
                    1,
                    AnnouncementCommentUpdate(comment_text="Not allowed"),
                    denied_user,
                )
            )
        assert error.value.status_code == 403
    assert InMemoryStore.announcement_comments[1]["comment_text"] == "Edited comment"


def test_c06_author_and_course_teacher_can_delete_but_other_users_cannot():
    seed_comment(comment_id=1)
    seed_comment(
        comment_id=2,
        email="second-student@example.edu",
    )
    seed_comment(
        comment_id=3,
        email="second-student@example.edu",
    )

    for denied_user in (
        user("second-student@example.edu"),
        user("other-teacher@example.edu"),
    ):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                AnnouncementCommentService.delete_comment(1, 1, denied_user)
            )
        assert error.value.status_code == 403
    assert 1 in InMemoryStore.announcement_comments

    asyncio.run(
        AnnouncementCommentService.delete_comment(1, 1, user("student@example.edu"))
    )
    asyncio.run(
        AnnouncementCommentService.delete_comment(2, 1, user("teacher@example.edu"))
    )
    assert set(InMemoryStore.announcement_comments) == {3}


def test_c07_missing_and_mismatched_comment_or_announcement_ids_return_not_found():
    seed_comment(comment_id=1)
    seed_comment(comment_id=2, announcement_id=2)

    operations = (
        lambda: AnnouncementCommentService.list_comments(999, user("teacher@example.edu")),
        lambda: AnnouncementCommentService.create_comment(
            999,
            AnnouncementCommentCreate(comment_text="New"),
            user("teacher@example.edu"),
        ),
        lambda: AnnouncementCommentService.update_comment(
            999,
            1,
            AnnouncementCommentUpdate(comment_text="Updated"),
            user("student@example.edu"),
        ),
        lambda: AnnouncementCommentService.delete_comment(
            999, 1, user("student@example.edu")
        ),
        lambda: AnnouncementCommentService.update_comment(
            2,
            1,
            AnnouncementCommentUpdate(comment_text="Mismatched"),
            user("second-student@example.edu"),
        ),
        lambda: AnnouncementCommentService.delete_comment(
            2, 1, user("second-student@example.edu")
        ),
    )
    for operation in operations:
        with pytest.raises(HTTPException) as error:
            asyncio.run(operation())
        assert error.value.status_code == 404


@pytest.mark.parametrize("operation", ["list", "create", "update", "delete"])
def test_c08_admin_is_denied_all_comment_operations(operation):
    seed_comment()
    admin = user("admin@example.edu")

    if operation == "list":
        call = lambda: AnnouncementCommentService.list_comments(1, admin)
    elif operation == "create":
        call = lambda: AnnouncementCommentService.create_comment(
            1,
            AnnouncementCommentCreate(comment_text="Admin comment"),
            admin,
        )
    elif operation == "update":
        call = lambda: AnnouncementCommentService.update_comment(
            1,
            1,
            AnnouncementCommentUpdate(comment_text="Admin update"),
            admin,
        )
    else:
        call = lambda: AnnouncementCommentService.delete_comment(1, 1, admin)

    with pytest.raises(HTTPException) as error:
        asyncio.run(call())
    assert error.value.status_code == 403
    assert 1 in InMemoryStore.announcement_comments
