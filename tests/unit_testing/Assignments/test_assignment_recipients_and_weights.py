import asyncio
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.repositories.course_repository import CourseRepository
from app.schemas.assignment import AssignmentCreate, AssignmentUpdate, AssignmentWeightsSave
from app.services import assignment_service as assignment_module
from app.services.assignment_audience import AssignmentAudience
from app.services.assignment_service import AssignmentService
from app.services.assignment_weight_service import AssignmentWeightService
from app.services.course_service import CourseService
from app.services.streaming import service as streaming_module
from app.services.streaming.payload_factory import StreamingEvent
from app.services.streaming.service import StreamingService

TEACHER = {"user_id": 11, "role": "teacher"}
STUDENT = {"user_id": 15, "role": "student"}


class Result:
    def __init__(self, value=None):
        self.value = value

    def mappings(self):
        return self

    scalars = mappings

    def all(self):
        return self.value

    def one(self):
        return self.value

    one_or_none = first = scalar_one = scalar_one_or_none = one


class Session:
    def __init__(self, *results):
        self.results = list(results)
        self.executed = []
        self.commits = 0
        self.rollbacks = 0

    async def execute(self, query, parameters=None):
        self.executed.append((str(query), parameters))
        return self.results.pop(0)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


def row(**values):
    return {
        "assignment_id": 7,
        "course_id": 3,
        "title": "Essay",
        "description": None,
        "deadline": None,
        "total_marks": Decimal("20"),
        "status": "PUBLISHED",
        "audience": "ALL",
        "weight": Decimal("1"),
        **values,
    }


@pytest.fixture
def announced(monkeypatch):
    """Collect who each publication would be announced to."""
    calls = []

    async def allow(*args, **kwargs):
        return {"course_id": 3}

    def record(assignment, author, student_ids=None):
        calls.append(student_ids)

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow)
    monkeypatch.setattr(AssignmentService, "require_course_access", allow)
    monkeypatch.setattr(AssignmentService, "_stream_published_assignment_background", record)
    monkeypatch.setattr(assignment_module, "spawn_background", lambda _: None)
    return calls


def test_payloads_validate_recipients_and_weights():
    assert AssignmentCreate(title="Essay").student_ids is None
    assert "student_ids" not in AssignmentUpdate(title="Essay").model_fields_set
    for invalid in ([], [0]):
        with pytest.raises(ValidationError):
            AssignmentCreate(title="Essay", student_ids=invalid)
    for items in (
        [{"assignment_id": 1, "weight": -1}],
        [{"assignment_id": 1, "weight": 1}, {"assignment_id": 1, "weight": 2}],
    ):
        with pytest.raises(ValidationError):
            AssignmentWeightsSave(items=items)


def test_create_for_selected_students_saves_and_announces_only_to_them(announced):
    session = Session(
        Result(row()),
        Result([15, 16, 17]),  # before: everyone
        Result([15, 16, 17]),  # enrolled
        Result([]),  # nobody has started
        Result(),
        Result(),
        Result(),
        Result([{"assignment_id": 7, "student_id": 15}, {"assignment_id": 7, "student_id": 16}]),
    )
    created = asyncio.run(
        AssignmentService.create_assignment(
            3, AssignmentCreate(title="Essay", student_ids=[16, 15, 15]), TEACHER, session
        )
    )
    assert created["audience"] == "SELECTED"
    assert created["student_ids"] == [15, 16]
    assert session.executed[6][1] == [
        {"assignment_id": 7, "student_id": 15},
        {"assignment_id": 7, "student_id": 16},
    ]
    assert announced == [{15, 16}]
    assert session.commits == 1


@pytest.mark.parametrize(
    ("student_ids", "started", "code"),
    [([99], [], 422), ([16], [15], 409)],
)
def test_invalid_recipients_are_rejected_before_any_write(student_ids, started, code):
    session = Session(Result([15, 16]), Result([15, 16]), Result(started))
    with pytest.raises(HTTPException) as error:
        asyncio.run(AssignmentAudience.replace(session, 7, 3, student_ids))
    assert error.value.status_code == code
    assert all(query.startswith("SELECT") for query, _ in session.executed)


def test_adding_a_student_announces_only_to_the_new_student(announced):
    selected = row(audience="SELECTED")
    session = Session(
        Result(selected),
        Result([15]),
        Result([15, 16]),
        Result([15]),
        Result(),
        Result(),
        Result(),
        Result(selected),
        Result([{"assignment_id": 7, "student_id": 15}, {"assignment_id": 7, "student_id": 16}]),
    )
    asyncio.run(
        AssignmentService.update_assignment(
            7, AssignmentUpdate(student_ids=[15, 16]), TEACHER, session
        )
    )
    assert announced == [{16}]


def test_only_first_publication_is_announced(announced):
    for previous, already_announced in (("CLOSED", True), ("DRAFT", True), ("CLOSED", False)):
        asyncio.run(
            AssignmentService.update_assignment(
                7,
                AssignmentUpdate(status="PUBLISHED"),
                TEACHER,
                Session(Result(row(status=previous)), Result(row()), Result(already_announced)),
            )
        )
    assert announced == [None]


@pytest.mark.parametrize("values", [{"is_assigned": False}, {"is_assigned": True, "status": "DRAFT"}])
def test_student_cannot_open_drafts_or_work_given_to_others(announced, values):
    with pytest.raises(HTTPException) as error:
        asyncio.run(AssignmentService.get_assignment(7, STUDENT, Session(Result(row(**values)))))
    assert error.value.status_code == 404


@pytest.mark.parametrize(("is_assigned", "code"), [(None, 403), (False, 404)])
def test_student_cannot_submit_work_given_to_others(is_assigned, code):
    assignment = {
        "assignment_id": 7,
        "course_id": 3,
        "deadline": None,
        "status": "PUBLISHED",
        "is_active": True,
        "db_now": datetime.now(timezone.utc),
    }
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            AssignmentService.assert_submission_access(
                7, STUDENT, Session(Result(assignment), Result(is_assigned))
            )
        )
    assert error.value.status_code == code


def test_upcoming_hides_drafts_and_filters_students_only():
    student, teacher = Session(Result([])), Session(Result([]))
    asyncio.run(CourseRepository(student).list_upcoming(3, student_id=15))
    asyncio.run(CourseRepository(teacher).list_upcoming(3))
    assert "a.status = 'PUBLISHED'" in student.executed[0][0]
    assert "assignment_recipients" in student.executed[0][0]
    assert student.executed[0][1] == {"course_id": 3, "student_id": 15}
    assert "assignment_recipients" not in teacher.executed[0][0]


def test_submitting_turned_in_work_again_is_a_conflict():
    assignment = {
        "assignment_id": 7,
        "deadline": None,
        "status": "PUBLISHED",
        "is_active": True,
        "db_now": datetime.now(timezone.utc),
    }
    session = Session(
        Result(assignment), Result(), Result({"submission_id": 20, "status": "SUBMITTED"})
    )
    with pytest.raises(HTTPException) as error:
        asyncio.run(AssignmentService.submit_submission(20, STUDENT, session))
    assert error.value.status_code == 409


def test_weights_update_only_changed_assignments_of_the_course(monkeypatch):
    async def owner(*args, **kwargs):
        return {}

    monkeypatch.setattr(CourseService, "require_course_owner", owner)
    current = [
        {"assignment_id": 1, "weight": Decimal("1.00")},
        {"assignment_id": 2, "weight": Decimal("1.00")},
    ]
    session = Session(Result(current), Result())
    saved = asyncio.run(
        AssignmentWeightService.save(3, {1: Decimal("1"), 2: Decimal("3")}, TEACHER, session)
    )
    assert session.executed[1][1] == {"assignment_ids": [2], "weights": [Decimal("3")]}
    assert [item["weight"] for item in saved] == [1.0, 3.0]

    foreign = Session(Result(current))
    with pytest.raises(HTTPException) as error:
        asyncio.run(AssignmentWeightService.save(3, {9: Decimal("1")}, TEACHER, foreign))
    assert error.value.status_code == 422
    assert foreign.commits == 0


def test_streaming_reaches_only_the_given_students(monkeypatch):
    sent = []

    class Dispatcher:
        def dispatch_many(self, targets, payloads, **kwargs):
            sent.extend(target.destination_url for target in targets)

    store = streaming_module.InMemoryStore
    students = {f"s{user_id}@example.edu": {"user_id": user_id} for user_id in (15, 16)}
    monkeypatch.setattr(store, "users", students)
    monkeypatch.setattr(store, "memberships", {(3, email) for email in students})
    platform = {"is_enabled": True}
    monkeypatch.setattr(
        streaming_module,
        "_MEMORY_COURSE_PREFS",
        {(3, 15, "DISCORD"): True, (3, 16, "DISCORD"): True},
    )
    monkeypatch.setattr(
        streaming_module,
        "_MEMORY_USER_PLATFORMS",
        {
            (15, "DISCORD"): {**platform, "destination_id": "to-15"},
            (16, "DISCORD"): {**platform, "destination_id": "to-16"},
        },
    )
    monkeypatch.setattr(
        streaming_module.InMemoryStore,
        "users",
        {"s15@example.edu": {"user_id": 15}, "s16@example.edu": {"user_id": 16}},
    )
    monkeypatch.setattr(
        streaming_module.InMemoryStore,
        "memberships",
        {(3, "s15@example.edu"), (3, "s16@example.edu")},
    )
    monkeypatch.setattr(streaming_module, "decrypt_destination", lambda value: value)
    monkeypatch.setattr(streaming_module, "spawn_background", lambda _: None)
    event = StreamingEvent(3, "CSE", "Course", "ASSIGNMENT_PUBLISHED", 7, "Essay", "", "Teacher")

    def stream(student_ids):
        return asyncio.run(
            StreamingService.stream_course_event(
                event, author=TEACHER, dispatcher=Dispatcher(), student_ids=student_ids
            )
        )

    assert stream({16}) == 1
    assert sent == ["to-16"]
    assert stream(None) == 2
