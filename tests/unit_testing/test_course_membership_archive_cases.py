import asyncio
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.repositories.in_memory_store import InMemoryStore
from app.services.assignment_service import AssignmentService
from app.services.course_service import CourseService
from app.services.quiz_service import QuizService


class FakeResult:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return self

    def one_or_none(self):
        return self.row


@pytest.fixture(autouse=True)
def clear_memory_store():
    InMemoryStore.reset()
    InMemoryStore.courses[1] = {
        "course_id": 1,
        "course_name": "Test Course",
        "course_code": "TEST-101",
        "description": "Test",
        "syllabus": "Test",
        "class_code": "test-101",
        "class_code_hash": "placeholder",
        "teacher_email": "teacher@example.edu",
        "email_domain_restriction_enabled": False,
        "allowed_email_domains": [],
        "is_active": True,
    }
    InMemoryStore.users["teacher@example.edu"] = {
        "user_id": 1,
        "email": "teacher@example.edu",
        "full_name": "Test Teacher",
        "username": "teacher",
        "role": "teacher",
        "email_verified": True,
    }
    InMemoryStore.users["student@example.edu"] = {
        "user_id": 10,
        "email": "student@example.edu",
        "full_name": "Test Student",
        "username": "student",
        "role": "student",
        "email_verified": True,
    }
    yield
    InMemoryStore.reset()


def test_c1_teacher_archive_restore_preserves_membership_and_blocks_leave_join():
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    InMemoryStore.memberships.add((1, student["email"]))

    archived = asyncio.run(CourseService.archive_course(1, teacher))
    assert archived["is_active"] is False
    assert (1, student["email"]) in InMemoryStore.memberships
    assert asyncio.run(CourseService.get_course(1, student))["course_id"] == 1
    assert asyncio.run(CourseService.list_courses(student))[0]["is_active"] is False

    with pytest.raises(HTTPException) as leave_error:
        asyncio.run(CourseService.leave_course(1, student))
    assert leave_error.value.status_code == 403

    with pytest.raises(HTTPException) as join_error:
        asyncio.run(CourseService.join_by_code("test-101", student))
    assert join_error.value.status_code == 409

    restored = asyncio.run(CourseService.unarchive_course(1, teacher))
    assert restored["is_active"] is True
    asyncio.run(CourseService.leave_course(1, student))
    assert (1, student["email"]) not in InMemoryStore.memberships


@pytest.mark.parametrize("method_name", ["archive_course", "unarchive_course"])
def test_c2_students_cannot_archive_or_unarchive(method_name):
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    with pytest.raises(HTTPException) as error:
        asyncio.run(getattr(CourseService, method_name)(1, student))
    assert error.value.status_code == 403
    assert "Teacher" in error.value.detail


@pytest.mark.parametrize("method_name", ["archive_course", "unarchive_course"])
def test_c3_non_owner_teacher_cannot_archive_or_unarchive(method_name):
    other_teacher = {"user_id": 2, "role": "teacher", "email": "other@example.edu"}
    with pytest.raises(HTTPException) as error:
        asyncio.run(getattr(CourseService, method_name)(1, other_teacher))
    assert error.value.status_code == 403
    assert InMemoryStore.courses[1]["is_active"] is True


def test_c4_hide_is_personal_and_course_remains_active():
    first = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    second = {"user_id": 11, "role": "student", "email": "second@example.edu"}
    InMemoryStore.users["second@example.edu"] = {
        "user_id": 11,
        "email": "second@example.edu",
        "full_name": "Second Student",
        "role": "student",
        "email_verified": True,
    }
    InMemoryStore.memberships.update({(1, first["email"]), (1, second["email"])})

    hidden = asyncio.run(CourseService.hide_course(1, first))
    assert hidden["is_hidden"] is True
    assert InMemoryStore.courses[1]["is_active"] is True
    assert (1, first["email"]) in InMemoryStore.memberships
    assert asyncio.run(CourseService.get_course(1, first))["course_id"] == 1
    assert asyncio.run(CourseService.list_courses(first))[0]["is_hidden"] is True
    assert asyncio.run(CourseService.list_courses(second))[0]["is_hidden"] is False


def test_c5_archive_overrides_active_actions_and_restore_preserves_hide_preference():
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    first = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    second = {"user_id": 11, "role": "student", "email": "second@example.edu"}
    InMemoryStore.memberships.update({(1, first["email"]), (1, second["email"])})
    asyncio.run(CourseService.hide_course(1, first))

    asyncio.run(CourseService.archive_course(1, teacher))
    for student in (first, second):
        assert asyncio.run(CourseService.list_courses(student))[0]["is_active"] is False
    assert asyncio.run(CourseService.list_courses(first))[0]["is_hidden"] is True
    assert asyncio.run(CourseService.list_courses(second))[0]["is_hidden"] is False

    asyncio.run(CourseService.unarchive_course(1, teacher))
    assert asyncio.run(CourseService.list_courses(first))[0]["is_active"] is True
    assert asyncio.run(CourseService.list_courses(first))[0]["is_hidden"] is True


def test_c6_archived_course_is_readable_but_writes_are_rejected():
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    InMemoryStore.memberships.add((1, student["email"]))
    asyncio.run(CourseService.archive_course(1, teacher))

    assert asyncio.run(CourseService.require_course_access(1, student))["is_active"] is False
    assert asyncio.run(CourseService.require_course_access(1, teacher))["is_active"] is False
    for user in (student, teacher):
        with pytest.raises(HTTPException) as error:
            asyncio.run(CourseService.require_course_access(1, user, for_write=True))
        assert error.value.status_code == 409
        assert error.value.detail == "Archived courses are read-only"


def test_c7_archived_course_rejects_assignment_upload_before_mutation():
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(return_value=FakeResult({
        "assignment_id": 20,
        "course_id": 1,
        "deadline": None,
        "status": "PUBLISHED",
        "is_active": False,
        "db_now": None,
    }))

    with pytest.raises(HTTPException) as error:
        asyncio.run(AssignmentService.assert_submission_access(20, student, session))
    assert error.value.status_code == 409
    assert error.value.detail == "Archived courses are read-only"


def test_c8_teacher_assignment_mutations_rejected_but_reads_allowed():
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(return_value=FakeResult({
        "course_id": 1,
        "teacher_id": 1,
        "is_active": False,
    }))

    with pytest.raises(HTTPException) as error:
        asyncio.run(AssignmentService.require_course_teacher(1, teacher, session))
    assert error.value.status_code == 409
    assert asyncio.run(
        AssignmentService.require_course_teacher(1, teacher, session, require_active=False)
    )["is_active"] is False


def test_c9_teacher_quiz_mutations_rejected_but_reads_allowed():
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(return_value=FakeResult({
        "course_id": 1,
        "teacher_id": 1,
        "is_active": False,
    }))

    with pytest.raises(HTTPException) as error:
        asyncio.run(QuizService._require_course_teacher(session, 1, teacher))
    assert error.value.status_code == 409
    assert asyncio.run(
        QuizService._require_course_teacher(session, 1, teacher, require_active=False)
    )["is_active"] is False


@pytest.mark.parametrize("operation_name", ["hide_course", "unhide_course"])
def test_c10_hide_preferences_cannot_change_while_archived(operation_name):
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    InMemoryStore.memberships.add((1, student["email"]))
    asyncio.run(CourseService.archive_course(1, teacher))

    with pytest.raises(HTTPException) as error:
        asyncio.run(getattr(CourseService, operation_name)(1, student))
    assert error.value.status_code == 409


def test_c11_hide_leave_rejoin_regression():
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    InMemoryStore.memberships.add((1, student["email"]))

    asyncio.run(CourseService.hide_course(1, student))
    assert (1, student["email"]) in InMemoryStore.hidden_courses
    asyncio.run(CourseService.unhide_course(1, student))
    assert (1, student["email"]) not in InMemoryStore.hidden_courses

    asyncio.run(CourseService.hide_course(1, student))
    asyncio.run(CourseService.leave_course(1, student))
    assert (1, student["email"]) not in InMemoryStore.memberships
    assert (1, student["email"]) not in InMemoryStore.hidden_courses

    asyncio.run(CourseService.join_by_code("test-101", student))
    assert (1, student["email"]) in InMemoryStore.memberships
    assert (1, student["email"]) not in InMemoryStore.hidden_courses


@pytest.mark.parametrize(
    ("method_name", "expected_detail"),
    [
        ("hide_course", "Student"),
        ("unhide_course", "Student"),
        ("leave_course", "Student"),
    ],
)
def test_c12_teacher_cannot_use_student_membership_operations(method_name, expected_detail):
    teacher = {"user_id": 1, "role": "teacher", "email": "teacher@example.edu"}
    with pytest.raises(HTTPException) as error:
        asyncio.run(getattr(CourseService, method_name)(1, teacher))
    assert error.value.status_code == 403
    assert expected_detail in error.value.detail


def test_c13_leave_requires_existing_membership():
    student = {"user_id": 10, "role": "student", "email": "student@example.edu"}
    with pytest.raises(HTTPException) as error:
        asyncio.run(CourseService.leave_course(1, student))
    assert error.value.status_code == 404


def test_c14_join_requires_verified_matching_email_domain():
    InMemoryStore.courses[12] = {
        "course_id": 12,
        "course_name": "Restricted Course",
        "course_code": "RST-101",
        "description": "Restricted",
        "syllabus": "Restricted",
        "class_code": "join-12",
        "class_code_hash": "placeholder",
        "teacher_email": "teacher@example.edu",
        "email_domain_restriction_enabled": True,
        "allowed_email_domains": ["example.edu"],
        "is_active": True,
    }
    user = {"user_id": 4, "role": "student", "email": "student@example.edu"}
    InMemoryStore.users["student@example.edu"] = {
        "user_id": 4,
        "email": "student@example.edu",
        "full_name": "Restricted Student",
        "role": "student",
        "email_verified": True,
    }

    asyncio.run(CourseService.join_by_code("join-12", user))
    assert (12, "student@example.edu") in InMemoryStore.memberships

    InMemoryStore.memberships.clear()
    InMemoryStore.users["student@example.edu"]["email"] = "student@dept.example.edu"
    with pytest.raises(HTTPException) as domain_error:
        asyncio.run(CourseService.join_by_code("join-12", user))
    assert domain_error.value.status_code == 403
    assert not InMemoryStore.memberships

    InMemoryStore.users["student@example.edu"]["email"] = "student@example.edu"
    InMemoryStore.users["student@example.edu"]["email_verified"] = False
    with pytest.raises(HTTPException) as verification_error:
        asyncio.run(CourseService.join_by_code("join-12", user))
    assert verification_error.value.status_code == 403
