#PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/Gradebook_and_Marks_Distribution/test_gradebook_service_cases.py
import asyncio
import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.repositories.gradebook_repository import GradebookRepository
from app.schemas.gradebook import (
    GradebookMarkInput,
    GradebookSave,
    MarkCreate,
    MarkUpdate,
    MarksDistributionSave,
)
from app.services.course_service import CourseService
from app.services.gradebook_service import GradebookService


def _user(role="teacher", user_id=10):
    return {"user_id": user_id, "email": f"{role}@example.edu", "role": role}


def _stub_course_owner(monkeypatch, side_effect=None):
    owner_check = AsyncMock(side_effect=side_effect)
    monkeypatch.setattr(CourseService, "require_course_owner", owner_check)
    return owner_check


def _stub_course_access(monkeypatch, side_effect=None):
    access_check = AsyncMock(side_effect=side_effect)
    monkeypatch.setattr(CourseService, "require_course_access", access_check)
    return access_check


def _stub_repository(monkeypatch, repository):
    monkeypatch.setattr(
        "app.services.gradebook_service.GradebookRepository",
        lambda session: repository,
    )


def _mark_payload():
    return MarkCreate(
        student_id=1,
        assessment_name="Midterm",
        marks_obtained=Decimal("18.50"),
        total_marks=Decimal("20.00"),
    )


def test_gb01_mark_payloads_accept_valid_values_and_reject_invalid_values():
    valid = _mark_payload()
    assert valid.student_id == 1
    assert valid.marks_obtained == Decimal("18.50")
    assert MarkUpdate(
        marks_obtained=Decimal("0"),
        total_marks=Decimal("20"),
    ).total_marks == Decimal("20")
    assert GradebookMarkInput(
        student_id=1,
        assessment_name="Midterm",
        marks_obtained=Decimal("18.50"),
        total_marks=Decimal("20"),
    ).assessment_name == "Midterm"

    invalid_payloads = (
        {},
        {"student_id": 0, "assessment_name": "Midterm", "marks_obtained": 1, "total_marks": 20},
        {"student_id": -1, "assessment_name": "Midterm", "marks_obtained": 1, "total_marks": 20},
        {"student_id": 1, "assessment_name": "Midterm", "marks_obtained": "not-a-number", "total_marks": 20},
        {"student_id": 1, "assessment_name": "Midterm", "marks_obtained": 1, "total_marks": 0},
        {"student_id": 1, "assessment_name": "Midterm", "marks_obtained": 1, "total_marks": -1},
    )
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            MarkCreate(**payload)

    for payload in (
        {"marks_obtained": -1, "total_marks": 20},
        {"marks_obtained": 1, "total_marks": 0},
        {"marks_obtained": "not-a-number", "total_marks": 20},
        {},
    ):
        with pytest.raises(ValidationError):
            MarkUpdate(**payload)


def test_gb02_mark_validation_rejects_scores_above_assessment_total():
    with pytest.raises(ValidationError, match="marks_obtained cannot exceed total_marks"):
        MarkCreate(
            student_id=1,
            assessment_name="Midterm",
            marks_obtained=Decimal("20.01"),
            total_marks=Decimal("20.00"),
        )


def test_gb03_distribution_requires_between_one_and_fifty_valid_items():
    valid_item = {"name": "x" * 150, "total_marks": Decimal("100")}
    assert len(MarksDistributionSave(items=[valid_item]).items) == 1
    fifty_items = [
        {"name": f"Category {index}", "total_marks": Decimal("2")}
        for index in range(50)
    ]
    assert len(MarksDistributionSave(items=fifty_items).items) == 50

    for items in (
        [],
        [valid_item] * 51,
        [{"name": "Final", "total_marks": Decimal("0")}],
        [{"name": "Final", "total_marks": Decimal("100.01")}],
        [{"name": "x" * 151, "total_marks": Decimal("50")}],
        [{"name": "Final", "total_marks": "not-a-number"}],
    ):
        with pytest.raises(ValidationError):
            MarksDistributionSave(items=items)


def test_gb04_distribution_rejects_duplicate_names_ignoring_case_and_whitespace():
    with pytest.raises(ValidationError, match="Assessment category names must be unique"):
        MarksDistributionSave(
            items=[
                {"name": " Midterm ", "total_marks": 20},
                {"name": "midTERM", "total_marks": 30},
            ]
        )


def test_gb05_distribution_rejects_whitespace_only_category_name():
    with pytest.raises(ValidationError, match="Assessment category name cannot be empty"):
        MarksDistributionSave(items=[{"name": "   ", "total_marks": 20}])


def test_gb06_gradebook_returns_all_teacher_data_and_students_own_data(monkeypatch):
    import asyncio

    session = AsyncMock()
    access_check = _stub_course_access(monkeypatch)

    def result_for(students, marks):
        bundle = {
            "sessions": [],
            "students": students,
            "marks": marks,
            "records": [],
        }
        return SimpleNamespace(
            mappings=lambda: SimpleNamespace(one=lambda: bundle)
        )

    session.execute = AsyncMock(
        side_effect=[
            result_for(
                [
                    {"student_id": 1, "full_name": "Student One", "username": "one"},
                    {"student_id": 2, "full_name": "Student Two", "username": "two"},
                ],
                [
                    {"mark_id": 11, "student_id": 1, "assessment_name": "Midterm"},
                    {"mark_id": 12, "student_id": 2, "assessment_name": "Midterm"},
                ],
            ),
            result_for(
                [{"student_id": 1, "full_name": "Student One", "username": "one"}],
                [{"mark_id": 11, "student_id": 1, "assessment_name": "Midterm"}],
            ),
        ]
    )

    teacher_result = asyncio.run(GradebookService.get(7, _user("teacher"), session))
    student_result = asyncio.run(GradebookService.get(7, _user("student", 1), session))

    assert len(teacher_result["students"]) == 2
    assert [student["student_id"] for student in student_result["students"]] == [1]
    assert student_result["students"][0]["marks"][0]["mark_id"] == 11
    queries = [str(call.args[0]) for call in session.execute.await_args_list]
    assert "AND e.student_id = :student_id" not in queries[0]
    assert "AND e.student_id = :student_id" in queries[1]
    assert "AND m.student_id = :student_id" in queries[1]
    assert "AND ar.student_id = :student_id" in queries[1]
    assert session.execute.await_args_list[1].args[1] == {
        "course_id": 7,
        "student_id": 1,
    }
    assert access_check.await_count == 2


def test_gb07_gradebook_denies_admin_and_users_without_course_access(monkeypatch):
    import asyncio

    session = AsyncMock()
    repository = AsyncMock()
    _stub_repository(monkeypatch, repository)

    with pytest.raises(HTTPException) as admin_error:
        asyncio.run(GradebookService.get(7, _user("admin"), session))
    assert admin_error.value.status_code == 403
    assert admin_error.value.detail == "Gradebook access required"

    access_denied = HTTPException(status_code=403, detail="Course access required")
    access_check = _stub_course_access(monkeypatch, side_effect=access_denied)
    with pytest.raises(HTTPException) as outsider_error:
        asyncio.run(GradebookService.get(7, _user("student", 99), session))
    assert outsider_error.value.status_code == 403
    access_check.assert_awaited_once()
    repository.get_gradebook.assert_not_awaited()


def test_gb08_missing_database_session_returns_service_unavailable():
    import asyncio

    with pytest.raises(HTTPException) as error:
        asyncio.run(GradebookService.get(7, _user(), None))

    assert error.value.status_code == 503
    assert error.value.detail == "Persistent gradebook storage is unavailable"


def test_gb09_non_owner_teacher_cannot_write_gradebook(monkeypatch):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(
        monkeypatch,
        side_effect=HTTPException(status_code=403, detail="Course owner access required"),
    )
    repository_constructor = Mock()
    monkeypatch.setattr(
        "app.services.gradebook_service.GradebookRepository",
        repository_constructor,
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(GradebookService.create_mark(7, _mark_payload(), _user(), session))

    assert error.value.status_code == 403
    repository_constructor.assert_not_called()
    session.commit.assert_not_awaited()


def test_gb10_only_teachers_can_create_update_or_delete_marks():
    import asyncio

    for role in ("student", "admin"):
        session = AsyncMock()
        operations = (
            GradebookService.create_mark(7, _mark_payload(), _user(role), session),
            GradebookService.update_mark(
                7, 1, Decimal("10"), Decimal("20"), _user(role), session
            ),
            GradebookService.delete_mark(7, 1, _user(role), session),
        )
        for operation in operations:
            with pytest.raises(HTTPException) as error:
                asyncio.run(operation)
            assert error.value.status_code == 403
            assert error.value.detail == "Teacher access required"
        session.commit.assert_not_awaited()


def test_gb11_teacher_can_create_mark_for_enrolled_student(monkeypatch):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    repository = AsyncMock()
    repository.enrolled_student_ids = AsyncMock(return_value={1})
    expected_mark = {"mark_id": 12, "student_id": 1, "assessment_name": "Midterm"}
    repository.save_mark = AsyncMock(return_value={"mark": expected_mark})
    _stub_repository(monkeypatch, repository)

    result = asyncio.run(
        GradebookService.create_mark(7, _mark_payload(), _user(), session)
    )

    assert result == {"mark": expected_mark}
    repository.save_mark.assert_awaited_once()
    session.commit.assert_awaited_once()


def test_gb12_mark_for_unenrolled_student_is_rejected_without_write(monkeypatch):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    repository = AsyncMock()
    repository.enrolled_student_ids = AsyncMock(return_value={2})
    _stub_repository(monkeypatch, repository)

    with pytest.raises(HTTPException) as error:
        asyncio.run(GradebookService.create_mark(7, _mark_payload(), _user(), session))

    assert error.value.status_code == 422
    assert error.value.detail == "Student is not enrolled in this course"
    repository.save_mark.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_gb13_duplicate_assessment_mark_returns_conflict(monkeypatch):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    enrollment_result = SimpleNamespace(
        scalars=lambda: SimpleNamespace(all=lambda: [1])
    )
    duplicate_result = SimpleNamespace(scalar_one_or_none=lambda: 4)
    session.execute = AsyncMock(
        side_effect=[enrollment_result, SimpleNamespace(), duplicate_result]
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(GradebookService.create_mark(7, _mark_payload(), _user(), session))

    assert error.value.status_code == 409
    assert error.value.detail == (
        "An assessment mark with this name already exists for the student"
    )
    assert session.execute.await_count == 3
    session.commit.assert_not_awaited()


def test_gb14_teacher_can_update_existing_mark(monkeypatch):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    repository = AsyncMock()
    expected_mark = {"mark_id": 4, "marks_obtained": "19.00", "total_marks": "20.00"}
    repository.save_mark = AsyncMock(return_value={"mark": expected_mark})
    _stub_repository(monkeypatch, repository)

    result = asyncio.run(
        GradebookService.update_mark(
            7, 4, Decimal("19"), Decimal("20"), _user(), session
        )
    )

    assert result == {"mark": expected_mark}
    repository.save_mark.assert_awaited_once_with(
        course_id=7,
        student_id=0,
        assessment_name="",
        marks_obtained=Decimal("19"),
        total_marks=Decimal("20"),
        mark_id=4,
    )
    session.commit.assert_awaited_once()


def test_gb15_missing_or_other_course_mark_returns_not_found(monkeypatch):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    repository = GradebookRepository(session)
    repository._mark_state = AsyncMock(
        side_effect=[
            None,
            None,
            {"course_id": 8},
            {"course_id": 8},
        ]
    )
    _stub_repository(monkeypatch, repository)

    operations = (
        GradebookService.update_mark(
            7, 999, Decimal("10"), Decimal("20"), _user(), session
        ),
        GradebookService.delete_mark(7, 999, _user(), session),
        GradebookService.update_mark(
            7, 13, Decimal("10"), Decimal("20"), _user(), session
        ),
        GradebookService.delete_mark(7, 14, _user(), session),
    )
    for operation in operations:
        with pytest.raises(HTTPException) as error:
            asyncio.run(operation)
        assert error.value.status_code == 404
        assert error.value.detail == "Mark not found"
    assert repository._mark_state.await_count == 4
    session.commit.assert_not_awaited()


def test_gb16_teacher_can_delete_existing_mark(monkeypatch):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    repository = AsyncMock()
    _stub_repository(monkeypatch, repository)

    result = asyncio.run(GradebookService.delete_mark(7, 4, _user(), session))

    assert result == {"deleted": True}
    repository.delete_mark.assert_awaited_once_with(7, 4)
    session.commit.assert_awaited_once()


def test_gb17_batch_save_processes_mark_updates_and_deletions(monkeypatch):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    repository = AsyncMock()
    repository.enrolled_student_ids = AsyncMock(return_value={1})
    repository.save_mark = AsyncMock(return_value={"mark": {"mark_id": 4}})
    _stub_repository(monkeypatch, repository)
    payload = GradebookSave(
        marks=[
            GradebookMarkInput(
                mark_id=4,
                student_id=1,
                assessment_name="Midterm",
                marks_obtained=Decimal("19"),
                total_marks=Decimal("20"),
            )
        ],
        delete_mark_ids=[5],
    )

    result = asyncio.run(GradebookService.save_gradebook(7, payload, _user(), session))

    assert result == {"attendance": None, "marks_saved": 1, "marks_deleted": 1}
    repository.save_mark.assert_awaited_once_with(
        course_id=7,
        student_id=1,
        assessment_name="Midterm",
        marks_obtained=Decimal("19"),
        total_marks=Decimal("20"),
        mark_id=4,
    )
    repository.delete_mark.assert_awaited_once_with(7, 5)
    session.commit.assert_awaited_once()


def test_gb18_batch_rejects_unenrolled_student_without_partial_save(monkeypatch):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    repository = AsyncMock()
    repository.enrolled_student_ids = AsyncMock(return_value={1})
    _stub_repository(monkeypatch, repository)
    payload = GradebookSave(
        marks=[
            GradebookMarkInput(
                student_id=2,
                assessment_name="Midterm",
                marks_obtained=Decimal("10"),
                total_marks=Decimal("20"),
            )
        ],
        delete_mark_ids=[5],
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(GradebookService.save_gradebook(7, payload, _user(), session))

    assert error.value.status_code == 422
    assert error.value.detail == "Student is not enrolled in this course"
    repository.save_mark.assert_not_awaited()
    repository.delete_mark.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_gb19_saves_normalized_marks_distribution_and_commits(monkeypatch):
    import asyncio

    session = AsyncMock()
    _stub_course_owner(monkeypatch)
    saved_distribution = [
        {"name": "Midterm", "total_marks": 40.0},
        {"name": "Final", "total_marks": 60.0},
    ]
    session.execute.return_value = SimpleNamespace(
        scalar_one_or_none=lambda: saved_distribution
    )

    result = asyncio.run(
        GradebookService.save_marks_distribution(
            7,
            [
                {"name": " Midterm ", "total_marks": Decimal("40")},
                {"name": "Final", "total_marks": Decimal("60")},
            ],
            _user(),
            session,
        )
    )

    assert result == saved_distribution
    params = session.execute.call_args.args[1]
    assert json.loads(params["distribution"]) == saved_distribution
    session.commit.assert_awaited_once()


def test_gb20_distribution_retrieval_returns_saved_items_and_404_for_missing_course(
    monkeypatch,
):
    import asyncio

    _stub_course_access(monkeypatch)
    session = AsyncMock()
    stored_distribution = [{"name": "Midterm", "total_marks": 40.0}]
    session.execute.return_value = SimpleNamespace(
        scalar_one_or_none=lambda: json.dumps(stored_distribution)
    )

    result = asyncio.run(
        GradebookService.get_marks_distribution(7, _user("student", 1), session)
    )
    assert result == stored_distribution

    missing_session = AsyncMock()
    missing_session.execute.return_value = SimpleNamespace(
        scalar_one_or_none=lambda: None
    )
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            GradebookService.get_marks_distribution(
                999, _user("teacher"), missing_session
            )
        )
    assert error.value.status_code == 404
    assert error.value.detail == "Course not found"


def test_gb20_repository_round_trips_distribution_json_and_handles_missing_course():
    import asyncio

    session = AsyncMock()
    distribution = [{"name": "Final", "total_marks": 100.0}]
    session.execute.return_value = SimpleNamespace(
        scalar_one_or_none=lambda: json.dumps(distribution)
    )
    repository = GradebookRepository(session)

    assert asyncio.run(repository.get_marks_distribution(7)) == distribution

    session.execute.return_value = SimpleNamespace(scalar_one_or_none=lambda: None)
    with pytest.raises(LookupError, match="Course not found"):
        asyncio.run(repository.get_marks_distribution(999))
