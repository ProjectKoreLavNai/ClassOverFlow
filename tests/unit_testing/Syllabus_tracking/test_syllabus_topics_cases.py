#run: PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/Syllabus_tracking/test_syllabus_topics_cases.py
import asyncio

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.repositories.in_memory_store import InMemoryStore
from app.schemas.topic import TopicCreate, TopicUpdate
from app.services.topic_service import (
    TopicService,
    summarize_course_topics,
)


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
                "teacher_id": 1,
                "is_active": True,
            },
            2: {
                "course_id": 2,
                "course_name": "Other Course",
                "course_code": "TEST-102",
                "teacher_email": "other-teacher@example.edu",
                "teacher_id": 2,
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
            "outsider@example.edu": {
                "user_id": 11,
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
            (2, "student@example.edu"),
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


def topic(topic_id=1, course_id=1, **values):
    item = {
        "topic_id": topic_id,
        "course_id": course_id,
        "topic_name": f"Topic {topic_id}",
        "description": None,
        "sequence_no": topic_id,
        "weightage_pct": 10.0,
        "is_completed": False,
        "completed_at": None,
    }
    item.update(values)
    InMemoryStore.topics[topic_id] = item
    return item


def test_st01_topic_create_and_update_payload_validation():
    valid = TopicCreate(topic_name="  Introduction  ", description="  Overview  ", weightage_pct=12.345, sequence_no=1)
    assert valid.topic_name == "Introduction"
    assert valid.description == "Overview"
    assert valid.weightage_pct == 12.35

    invalid_create_payloads = (
        {},
        {"topic_name": ""},
        {"topic_name": "   "},
        {"topic_name": "x" * 201},
        {"topic_name": "Valid", "description": "x" * 2001},
        {"topic_name": "Valid", "weightage_pct": -0.01},
        {"topic_name": "Valid", "weightage_pct": 100.01},
        {"topic_name": "Valid", "sequence_no": 0},
        {"topic_name": "Valid", "unexpected": True},
    )
    for payload in invalid_create_payloads:
        with pytest.raises(ValidationError):
            TopicCreate(**payload)

    assert TopicUpdate(topic_name="  Updated  ").topic_name == "Updated"
    assert TopicUpdate(description=" ").description is None
    for payload in (
        {"topic_name": None},
        {"topic_name": ""},
        {"description": None},
        {"weightage_pct": None},
        {"is_completed": None},
        {"unexpected": True},
    ):
        with pytest.raises(ValidationError):
            TopicUpdate(**payload)


def test_st02_create_topic_automatically_assigns_sequence_number():
    first = asyncio.run(
        TopicService.create_topic(
            1,
            TopicCreate(topic_name="First"),
            user("teacher@example.edu"),
        )
    )
    second = asyncio.run(
        TopicService.create_topic(
            1,
            TopicCreate(topic_name="Second"),
            user("teacher@example.edu"),
        )
    )

    assert first["sequence_no"] == 1
    assert second["sequence_no"] == 2


def test_st03_course_owner_can_create_topic():
    result = asyncio.run(
        TopicService.create_topic(
            1,
            TopicCreate(
                topic_name="Requirements",
                description="Gather requirements",
                weightage_pct=25.5,
                sequence_no=3,
            ),
            user("teacher@example.edu"),
        )
    )

    assert result["course_id"] == 1
    assert result["topic_name"] == "Requirements"
    assert result["description"] == "Gather requirements"
    assert result["weightage_pct"] == 25.5
    assert result["sequence_no"] == 3
    assert result["is_completed"] is False
    assert result["completed_at"] is None


def test_st04_unauthorized_users_cannot_create_topics():
    rejected_users = (
        user("student@example.edu"),
        user("other-teacher@example.edu"),
        user("admin@example.edu"),
    )

    for rejected_user in rejected_users:
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                TopicService.create_topic(
                    1,
                    TopicCreate(topic_name="Denied"),
                    rejected_user,
                )
            )
        assert error.value.status_code == 403
    assert not InMemoryStore.topics


def test_st05_archived_course_rejects_topic_creation():
    InMemoryStore.courses[1]["is_active"] = False

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            TopicService.create_topic(
                1,
                TopicCreate(topic_name="Denied"),
                user("teacher@example.edu"),
            )
        )

    assert error.value.status_code == 409
    assert not InMemoryStore.topics


def test_st06_duplicate_sequence_number_is_rejected():
    topic(sequence_no=1)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            TopicService.create_topic(
                1,
                TopicCreate(topic_name="Duplicate", sequence_no=1),
                user("teacher@example.edu"),
            )
        )

    assert error.value.status_code == 409
    assert len(InMemoryStore.topics) == 1


def test_st07_topic_listing_requires_course_access():
    topic()

    teacher_result = asyncio.run(TopicService.list_topics(1, user("teacher@example.edu")))
    student_result = asyncio.run(TopicService.list_topics(1, user("student@example.edu")))
    assert teacher_result["total_count"] == 1
    assert student_result["total_count"] == 1

    for denied_user in (user("outsider@example.edu"), user("admin@example.edu")):
        with pytest.raises(HTTPException) as error:
            asyncio.run(TopicService.list_topics(1, denied_user))
        assert error.value.status_code == 403


def test_st08_topics_are_ordered_by_sequence_and_course_scoped():
    topic(1, course_id=1, sequence_no=3)
    topic(2, course_id=1, sequence_no=1)
    topic(3, course_id=1, sequence_no=2)
    topic(4, course_id=2, sequence_no=1)

    result = asyncio.run(TopicService.list_topics(1, user("teacher@example.edu")))

    assert [item["topic_id"] for item in result["topics"]] == [2, 3, 1]
    assert all(item["course_id"] == 1 for item in result["topics"])


def test_st09_zero_weightage_uses_completed_topic_percentage():
    result = summarize_course_topics(
        1,
        [
            topic(1, weightage_pct=0, is_completed=True),
            topic(2, weightage_pct=None, is_completed=False),
        ],
    )

    assert result["coverage_pct"] == 50.0
    assert result["completed_count"] == 1
    assert result["total_count"] == 2


def test_st10_weightage_calculates_coverage_percentage():
    result = summarize_course_topics(
        1,
        [
            topic(1, weightage_pct=40.0, is_completed=True),
            topic(2, weightage_pct=60.0, is_completed=False),
        ],
    )

    assert result["coverage_pct"] == 40.0
    assert result["completed_weightage_pct"] == 40.0
    assert result["total_weightage_pct"] == 100.0


def test_st11_empty_syllabus_summary_is_valid():
    result = summarize_course_topics(1, [])

    assert result["topics"] == []
    assert result["coverage_pct"] is None
    assert result["completed_count"] == 0
    assert result["total_count"] == 0
    assert result["completed_weightage_pct"] == 0
    assert result["total_weightage_pct"] == 0


def test_st12_completion_and_reopening_update_status_and_timestamp():
    topic(1)

    completed = asyncio.run(
        TopicService.set_topic_completion(
            1,
            1,
            True,
            user("teacher@example.edu"),
        )
    )
    first_timestamp = completed["completed_at"]
    repeated = asyncio.run(
        TopicService.set_topic_completion(
            1,
            1,
            True,
            user("teacher@example.edu"),
        )
    )
    reopened = asyncio.run(
        TopicService.set_topic_completion(
            1,
            1,
            False,
            user("teacher@example.edu"),
        )
    )

    assert completed["is_completed"] is True
    assert first_timestamp is not None
    assert repeated["completed_at"] == first_timestamp
    assert reopened["is_completed"] is False
    assert reopened["completed_at"] is None


def test_st13_update_topic_preserves_omitted_fields():
    topic(1, topic_name="Original", description="Original description", weightage_pct=20.0)

    updated = asyncio.run(
        TopicService.update_topic(
            1,
            1,
            TopicUpdate(topic_name="  Updated topic  ", weightage_pct=35.56),
            user("teacher@example.edu"),
        )
    )
    description_cleared = asyncio.run(
        TopicService.update_topic(
            1,
            1,
            TopicUpdate(description=" "),
            user("teacher@example.edu"),
        )
    )

    assert updated["topic_name"] == "Updated topic"
    assert updated["description"] == "Original description"
    assert updated["weightage_pct"] == 35.56
    assert description_cleared["description"] is None


def test_st14_missing_cross_course_and_unauthorized_updates_are_rejected():
    topic(1, course_id=1)

    with pytest.raises(HTTPException) as missing_error:
        asyncio.run(
            TopicService.update_topic(
                1,
                999,
                TopicUpdate(topic_name="Missing"),
                user("teacher@example.edu"),
            )
        )
    assert missing_error.value.status_code == 404

    with pytest.raises(HTTPException) as cross_course_error:
        asyncio.run(
            TopicService.update_topic(
                2,
                1,
                TopicUpdate(topic_name="Cross-course"),
                user("other-teacher@example.edu"),
            )
        )
    assert cross_course_error.value.status_code == 404

    for denied_user in (
        user("student@example.edu"),
        user("other-teacher@example.edu"),
        user("admin@example.edu"),
    ):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                TopicService.update_topic(
                    1,
                    1,
                    TopicUpdate(topic_name="Denied"),
                    denied_user,
                )
            )
        assert error.value.status_code == 403

    assert InMemoryStore.topics[1]["topic_name"] == "Topic 1"
