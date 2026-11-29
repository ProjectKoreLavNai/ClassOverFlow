import os

import pytest
from fastapi.testclient import TestClient

os.environ["STORAGE_BACKEND"] = "memory"
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-topics-unit-tests-32bytes")

from app.core.security import create_access_token, hash_password  # noqa: E402
from app.main import app  # noqa: E402
from app.repositories.in_memory_store import InMemoryStore  # noqa: E402
from app.services.topic_service import (  # noqa: E402
    CourseSyllabusComposite,
    SyllabusTopicIterator,
    TopicLeaf,
)


@pytest.fixture(autouse=True)
def reset_store():
    InMemoryStore.reset()
    InMemoryStore.seed_defaults()
    # Add a second teacher who does NOT own course 1
    InMemoryStore.users["other.teacher@university.edu"] = {
        "user_id": 99,
        "full_name": "Other Teacher",
        "username": "otherteacher",
        "email": "other.teacher@university.edu",
        "password": hash_password("Password@123"),
        "role": "teacher",
        "phone": "+8801700000099",
        "is_verified": True,
    }
    yield
    InMemoryStore.reset()


def _auth_headers(email: str) -> dict[str, str]:
    user = InMemoryStore.users[email]
    token = create_access_token(
        user["email"],
        user["role"],
        user_id=user["user_id"],
    )
    return {"Authorization": f"Bearer {token}"}


def test_teacher_creates_checks_and_unchecks_topics_with_normalized_coverage():
    client = TestClient(app)
    teacher_headers = _auth_headers("gojo.teacher@university.edu")

    # Initially empty
    res = client.get("/api/v1/courses/1/topics", headers=teacher_headers)
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["topics"] == []
    assert data["coverage_pct"] is None
    assert data["total_count"] == 0

    # Add first topic (weight 20%)
    res1 = client.post(
        "/api/v1/courses/1/topics",
        headers=teacher_headers,
        json={
            "topic_name": "Composite & Iterator Patterns",
            "description": "Tree structures for syllabus coverage",
            "weightage_pct": 20,
        },
    )
    assert res1.status_code == 201
    t1 = res1.json()["data"]
    assert t1["course_id"] == 1
    assert t1["sequence_no"] == 1
    assert t1["weightage_pct"] == 20.0
    assert t1["is_completed"] is False
    assert t1["completed_at"] is None

    # Add second topic (weight 30%)
    res2 = client.post(
        "/api/v1/courses/1/topics",
        headers=teacher_headers,
        json={
            "topic_name": "Observer & Facade Patterns",
            "description": "Event bus and classroom facade",
            "weightage_pct": 30,
        },
    )
    assert res2.status_code == 201
    t2 = res2.json()["data"]
    assert t2["sequence_no"] == 2
    assert t2["is_completed"] is False

    # Check topic 1 -> normalized coverage = 20 / (20 + 30) * 100 = 40.0%
    patch1 = client.patch(
        f"/api/v1/courses/1/topics/{t1['topic_id']}",
        headers=teacher_headers,
        json={"is_completed": True},
    )
    assert patch1.status_code == 200
    assert patch1.json()["data"]["is_completed"] is True
    assert patch1.json()["data"]["completed_at"] is not None

    summary = client.get("/api/v1/courses/1/topics", headers=teacher_headers).json()["data"]
    assert summary["coverage_pct"] == 40.0
    assert summary["completed_count"] == 1
    assert summary["total_count"] == 2
    assert summary["completed_weightage_pct"] == 20.0
    assert summary["total_weightage_pct"] == 50.0

    # Course summary endpoint reflects the same weighted coverage for thumbnails
    courses_res = client.get("/api/v1/courses", headers=teacher_headers)
    assert courses_res.status_code == 200
    course_1 = next(c for c in courses_res.json()["data"] if c["course_id"] == 1)
    assert course_1["syllabus_coverage_pct"] == 40.0
    assert course_1["topics_count"] == 2
    assert course_1["completed_topics_count"] == 1

    # Uncheck topic 1 -> coverage returns to 0.0% and completed_at is cleared
    patch2 = client.patch(
        f"/api/v1/courses/1/topics/{t1['topic_id']}",
        headers=teacher_headers,
        json={"is_completed": False},
    )
    assert patch2.status_code == 200
    assert patch2.json()["data"]["is_completed"] is False
    assert patch2.json()["data"]["completed_at"] is None

    summary_after = client.get("/api/v1/courses/1/topics", headers=teacher_headers).json()["data"]
    assert summary_after["coverage_pct"] == 0.0
    assert summary_after["completed_count"] == 0


def test_only_course_owner_teacher_can_add_or_toggle_topics():
    client = TestClient(app)
    owner_headers = _auth_headers("gojo.teacher@university.edu")
    other_teacher_headers = _auth_headers("other.teacher@university.edu")
    student_headers = _auth_headers("ayanokoji.student@university.edu")

    created = client.post(
        "/api/v1/courses/1/topics",
        headers=owner_headers,
        json={"topic_name": "SOLID Principles", "description": "OOP design", "weightage_pct": 15},
    ).json()["data"]

    # Enrolled student can read topics
    student_get = client.get("/api/v1/courses/1/topics", headers=student_headers)
    assert student_get.status_code == 200
    assert len(student_get.json()["data"]["topics"]) == 1

    # Enrolled student cannot add or toggle topics
    assert (
        client.post(
            "/api/v1/courses/1/topics",
            headers=student_headers,
            json={"topic_name": "Hack", "weightage_pct": 10},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/courses/1/topics/{created['topic_id']}",
            headers=student_headers,
            json={"is_completed": True},
        ).status_code
        == 403
    )

    # Another teacher who does not own course 1 cannot add or toggle topics
    assert (
        client.post(
            "/api/v1/courses/1/topics",
            headers=other_teacher_headers,
            json={"topic_name": "Unauthorized", "weightage_pct": 10},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/courses/1/topics/{created['topic_id']}",
            headers=other_teacher_headers,
            json={"is_completed": True},
        ).status_code
        == 403
    )


def test_topic_validation_and_composite_iterator_patterns():
    client = TestClient(app)
    owner_headers = _auth_headers("gojo.teacher@university.edu")

    # Blank topic name & invalid weightage rejected
    assert (
        client.post(
            "/api/v1/courses/1/topics",
            headers=owner_headers,
            json={"topic_name": "   ", "weightage_pct": 10},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/courses/1/topics",
            headers=owner_headers,
            json={"topic_name": "Valid", "weightage_pct": 120},
        ).status_code
        == 422
    )

    # Composite & Iterator direct check
    raw = [
        {"topic_id": 2, "sequence_no": 2, "weightage_pct": 30, "is_completed": False},
        {"topic_id": 1, "sequence_no": 1, "weightage_pct": 10, "is_completed": True},
    ]
    ordered = list(SyllabusTopicIterator(raw))
    assert [t["topic_id"] for t in ordered] == [1, 2]

    composite = CourseSyllabusComposite(1)
    for item in ordered:
        composite.add(TopicLeaf(item))
    assert composite.total_weightage() == 40.0
    assert composite.completed_weightage() == 10.0
    assert composite.coverage_pct() == 25.0
