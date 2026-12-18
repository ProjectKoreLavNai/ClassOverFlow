#PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/CR/test_cr_poll_cases.py
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.repositories.in_memory_store import InMemoryStore
from app.schemas.poll import PollCreate, PollVoteRequest, PollResultsEmailRequest
from app.services.email_otp_service import EmailOtpService
from app.services.poll_service import PollService
from app.services.streaming.service import StreamingService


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
                "teacher_email": "other-teacher@example.edu",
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
            "other-cr@example.edu": {
                "user_id": 13,
                "email": "other-cr@example.edu",
                "full_name": "Other Course CR",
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
            (2, "other-cr@example.edu"),
        }
    )
    InMemoryStore.course_representatives.update(
        {
            1: "cr@example.edu",
            2: "other-cr@example.edu",
        }
    )
    streamed_events = []

    async def capture_stream_event(event, author, session=None, dispatcher=None):
        streamed_events.append((event, author, session))
        return 1

    monkeypatch.setattr(
        StreamingService,
        "stream_course_event",
        staticmethod(capture_stream_event),
    )
    yield streamed_events
    InMemoryStore.reset()


def user(email):
    profile = InMemoryStore.users[email]
    return {
        "user_id": profile["user_id"],
        "email": email,
        "role": profile["role"],
        "full_name": profile["full_name"],
    }


def poll(poll_id=1, course_id=1, **values):
    item = {
        "poll_id": poll_id,
        "course_id": course_id,
        "course_code": InMemoryStore.courses[course_id]["course_code"],
        "course_name": InMemoryStore.courses[course_id]["course_name"],
        "created_by": 10,
        "created_by_name": "Class Representative",
        "question": f"Question {poll_id}?",
        "options": ["Yes", "No"],
        "status": "OPEN",
        "closes_at": None,
    }
    item.update(values)
    InMemoryStore.polls[poll_id] = item
    return item


def test_crp01_validate_poll_create_payload():
    closes_at = datetime.now(timezone.utc) + timedelta(days=1)
    valid = PollCreate(
        question="  Is this okay?  ",
        options=[" Yes ", "No"],
        closes_at=closes_at,
    )
    assert valid.question == "Is this okay?"
    assert valid.options == ["Yes", "No"]
    assert valid.closes_at == closes_at

    assert PollCreate(
        question="x" * 300,
        options=["a" * 120, "B", "C", "D"],
    ).question == "x" * 300

    for payload in (
        {},
        {"question": " ", "options": ["Yes", "No"]},
        {"question": "x" * 301, "options": ["Yes", "No"]},
        {"question": "Question?", "options": ["Yes"]},
        {"question": "Question?", "options": ["A", "B", "C", "D", "E"]},
        {"question": "Question?", "options": ["A", " "]},
        {"question": "Question?", "options": ["x" * 121, "No"]},
        {"question": "Question?", "options": ["Yes", " yes "]},
        {"question": "Question?", "options": ["Yes", "No"], "unexpected": True},
        {
            "question": "Question?",
            "options": ["Yes", "No"],
            "closes_at": datetime.now(timezone.utc) - timedelta(seconds=1),
        },
        {
            "question": "Question?",
            "options": ["Yes", "No"],
            "closes_at": datetime.now(),
        },
    ):
        with pytest.raises(ValidationError):
            PollCreate(**payload)


def test_crp02_validate_poll_vote_payload():
    assert PollVoteRequest(option_index=0).option_index == 0
    assert PollVoteRequest(option_index=3).option_index == 3

    for payload in (
        {},
        {"option_index": -1},
        {"option_index": 4},
        {"option_index": "not-an-index"},
        {"option_index": 0, "unexpected": True},
    ):
        with pytest.raises(ValidationError):
            PollVoteRequest(**payload)


def test_crp03_validate_results_email_payload():
    assert PollResultsEmailRequest().message == ""
    assert PollResultsEmailRequest(message="  Class prefers Friday.  ").message == (
        "Class prefers Friday."
    )
    assert len(PollResultsEmailRequest(message="x" * 2000).message) == 2000

    for payload in (
        {"message": "x" * 2001},
        {"message": "Results", "unexpected": True},
    ):
        with pytest.raises(ValidationError):
            PollResultsEmailRequest(**payload)


def test_crp04_appointed_course_cr_can_create_poll():
    result = asyncio.run(
        PollService.create_poll(
            1,
            PollCreate(question="Move the lab?", options=["Keep time", "Move it"]),
            user("cr@example.edu"),
        )
    )

    assert result.course_id == 1
    assert result.created_by == 10
    assert result.question == "Move the lab?"
    assert [option.label for option in result.options] == ["Keep time", "Move it"]
    assert result.status == "OPEN"
    assert InMemoryStore.polls[result.poll_id]["created_by"] == 10


def test_crp05_reject_poll_creation_by_unauthorized_users():
    payload = PollCreate(question="Move the lab?", options=["Yes", "No"])
    denied_users = (
        user("student@example.edu"),
        user("other-cr@example.edu"),
        user("other-teacher@example.edu"),
        user("admin@example.edu"),
    )

    for denied_user in denied_users:
        with pytest.raises(HTTPException) as error:
            asyncio.run(PollService.create_poll(1, payload, denied_user))
        assert error.value.status_code == 403
    assert not InMemoryStore.polls


def test_crp06_archived_course_rejects_poll_creation_without_mutation():
    InMemoryStore.courses[1]["is_active"] = False

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            PollService.create_poll(
                1,
                PollCreate(question="Move the lab?", options=["Yes", "No"]),
                user("cr@example.edu"),
            )
        )

    assert error.value.status_code == 409
    assert not InMemoryStore.polls


def test_crp07_created_poll_is_published_to_course_stream(clear_memory_store):
    closes_at = datetime.now(timezone.utc) + timedelta(days=1)
    result = asyncio.run(
        PollService.create_poll(
            1,
            PollCreate(
                question="Move the lab?",
                options=["Keep the time", "Move to Friday"],
                closes_at=closes_at,
            ),
            user("cr@example.edu"),
        )
    )

    assert len(clear_memory_store) == 1
    event, author, session = clear_memory_store[0]
    assert event.event_type == "POLL_CREATED"
    assert event.reference_id == result.poll_id
    assert event.course_id == 1
    assert event.course_code == "TEST-101"
    assert event.course_name == "Test Course"
    assert event.title == "Move the lab?"
    assert "1. Keep the time" in event.content
    assert "2. Move to Friday" in event.content
    assert event.author_name == "Class Representative (CR)"
    assert event.triggered_by_user == 10
    assert event.deadline == closes_at
    assert author["email"] == "cr@example.edu"
    assert session is None


def test_crp08_list_polls_for_enrolled_student_in_newest_first_order():
    poll(1)
    poll(3, course_id=2)
    poll(2)

    results = asyncio.run(
        PollService.list_course_polls(1, user("student@example.edu"))
    )

    assert [item.poll_id for item in results] == [2, 1]
    assert all(item.course_code == "TEST-101" for item in results)
    assert all(item.created_by_name == "Class Representative" for item in results)


def test_crp09_restrict_course_poll_listing_to_course_members():
    poll()
    actual_results = {}

    for email in ("outsider@example.edu", "admin@example.edu"):
        try:
            asyncio.run(PollService.list_course_polls(1, user(email)))
        except HTTPException as error:
            actual_results[email] = error.status_code
        else:
            actual_results[email] = "allowed"

    assert actual_results == {
        "outsider@example.edu": 403,
        "admin@example.edu": 403,
    }


def test_crp10_list_my_polls_only_for_students_across_enrolled_courses():
    InMemoryStore.memberships.add((2, "cr@example.edu"))
    poll(1)
    poll(3, course_id=2)
    poll(2)

    results = asyncio.run(PollService.list_my_polls(user("cr@example.edu")))

    assert [item.poll_id for item in results] == [3, 2, 1]
    assert {item.course_id for item in results} == {1, 2}
    for denied_user in (user("teacher@example.edu"), user("admin@example.edu")):
        with pytest.raises(HTTPException) as error:
            asyncio.run(PollService.list_my_polls(denied_user))
        assert error.value.status_code == 403


def test_crp11_calculate_poll_totals_percentages_and_zero_vote_results():
    poll(1)
    poll(2)
    InMemoryStore.poll_votes.update(
        {
            (1, 10): 0,
            (1, 11): 0,
            (1, 12): 1,
        }
    )

    results = asyncio.run(
        PollService.list_course_polls(1, user("student@example.edu"))
    )
    results_by_id = {item.poll_id: item for item in results}

    voted_poll = results_by_id[1]
    assert voted_poll.total_votes == 3
    assert [(option.votes, option.percentage) for option in voted_poll.options] == [
        (2, 66.7),
        (1, 33.3),
    ]
    assert sum(option.percentage for option in voted_poll.options) == 100.0
    empty_poll = results_by_id[2]
    assert empty_poll.total_votes == 0
    assert [option.percentage for option in empty_poll.options] == [0.0, 0.0]


def test_crp12_enrolled_student_can_cast_one_valid_vote():
    poll()

    result = asyncio.run(
        PollService.cast_vote(1, PollVoteRequest(option_index=1), user("student@example.edu"))
    )

    assert InMemoryStore.poll_votes[(1, 11)] == 1
    assert result.my_vote == 1
    assert result.total_votes == 1
    assert [(option.votes, option.percentage) for option in result.options] == [
        (0, 0.0),
        (1, 100.0),
    ]


def test_crp13_closed_and_expired_polls_reject_votes_without_mutation():
    closed_poll = poll(1, status="CLOSED")
    expired_poll = poll(
        2,
        closes_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )

    for poll_id in (1, 2):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                PollService.cast_vote(
                    poll_id,
                    PollVoteRequest(option_index=0),
                    user("student@example.edu"),
                )
            )
        assert error.value.status_code == 409

    assert closed_poll["status"] == "CLOSED"
    assert expired_poll["status"] == "OPEN"
    assert InMemoryStore.poll_votes == {}


def test_crp14_duplicate_vote_is_rejected_without_changing_original_vote():
    poll()
    asyncio.run(
        PollService.cast_vote(
            1, PollVoteRequest(option_index=0), user("student@example.edu")
        )
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            PollService.cast_vote(
                1, PollVoteRequest(option_index=1), user("student@example.edu")
            )
        )

    assert error.value.status_code == 409
    assert InMemoryStore.poll_votes[(1, 11)] == 0
    assert len(InMemoryStore.poll_votes) == 1


def test_crp15_invalid_missing_and_inaccessible_votes_are_rejected():
    poll()

    with pytest.raises(HTTPException) as invalid_option_error:
        asyncio.run(
            PollService.cast_vote(
                1, PollVoteRequest(option_index=2), user("student@example.edu")
            )
        )
    assert invalid_option_error.value.status_code == 422

    with pytest.raises(HTTPException) as missing_poll_error:
        asyncio.run(
            PollService.cast_vote(
                999, PollVoteRequest(option_index=0), user("student@example.edu")
            )
        )
    assert missing_poll_error.value.status_code == 404

    for denied_user in (
        user("teacher@example.edu"),
        user("admin@example.edu"),
        user("outsider@example.edu"),
    ):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                PollService.cast_vote(
                    1, PollVoteRequest(option_index=0), denied_user
                )
            )
        assert error.value.status_code == 403

    assert InMemoryStore.poll_votes == {}


def test_crp16_creator_can_close_poll_and_voting_becomes_unavailable():
    poll()

    result = asyncio.run(PollService.close_poll(1, user("cr@example.edu")))

    assert result.status == "CLOSED"
    assert not result.is_open
    assert InMemoryStore.polls[1]["status"] == "CLOSED"

    with pytest.raises(HTTPException) as vote_error:
        asyncio.run(
            PollService.cast_vote(
                1, PollVoteRequest(option_index=0), user("student@example.edu")
            )
        )
    assert vote_error.value.status_code == 409
    assert InMemoryStore.poll_votes == {}


def test_crp17_missing_and_unauthorized_poll_closing_are_rejected():
    poll()

    with pytest.raises(HTTPException) as missing_error:
        asyncio.run(PollService.close_poll(999, user("cr@example.edu")))
    assert missing_error.value.status_code == 404

    InMemoryStore.course_representatives[1] = "student@example.edu"
    denied_users = (
        user("student@example.edu"),
        user("cr@example.edu"),
        user("teacher@example.edu"),
        user("admin@example.edu"),
    )
    for denied_user in denied_users:
        with pytest.raises(HTTPException) as error:
            asyncio.run(PollService.close_poll(1, denied_user))
        assert error.value.status_code == 403
        assert InMemoryStore.polls[1]["status"] == "OPEN"


def test_crp18_repeated_poll_closing_is_idempotent():
    original = poll(
        closes_at=datetime.now(timezone.utc) + timedelta(days=1),
    )
    immutable_fields = (
        "poll_id",
        "course_id",
        "created_by",
        "question",
        "options",
        "closes_at",
    )
    original_values = {key: original[key] for key in immutable_fields}

    first_result = asyncio.run(PollService.close_poll(1, user("cr@example.edu")))
    second_result = asyncio.run(PollService.close_poll(1, user("cr@example.edu")))

    assert first_result.status == "CLOSED"
    assert second_result.status == "CLOSED"
    assert {key: InMemoryStore.polls[1][key] for key in immutable_fields} == original_values


def test_crp19_creator_can_email_closed_poll_results_to_course_teacher(monkeypatch):
    poll(7, status="CLOSED")
    InMemoryStore.poll_votes.update({(7, 10): 0, (7, 11): 1})
    sent = []

    async def capture_email(email, subject, content):
        sent.append((email, subject, content))

    monkeypatch.setattr(
        EmailOtpService, "send_text_email", staticmethod(capture_email)
    )
    result = asyncio.run(
        PollService.send_results_email(
            7,
            PollResultsEmailRequest(message="The class prefers Friday."),
            user("cr@example.edu"),
        )
    )

    assert result == {"sent": True}
    assert len(sent) == 1
    email, subject, content = sent[0]
    assert email == "teacher@example.edu"
    assert subject == "Poll results for TEST-101"
    assert "Question 7?" in content
    assert "Total votes: 2" in content
    assert "- Yes: 1 vote (50.0%)" in content
    assert "- No: 1 vote (50.0%)" in content
    assert "The class prefers Friday." in content


def test_crp20_open_and_expired_polls_cannot_email_results(monkeypatch):
    poll(1)
    poll(
        2,
        closes_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    sent = []

    async def capture_email(*args):
        sent.append(args)

    monkeypatch.setattr(
        EmailOtpService, "send_text_email", staticmethod(capture_email)
    )
    actual_results = {}
    for poll_id in (1, 2):
        try:
            result = asyncio.run(
                PollService.send_results_email(
                    poll_id, PollResultsEmailRequest(), user("cr@example.edu")
                )
            )
        except HTTPException as error:
            actual_results[poll_id] = error.status_code
        else:
            actual_results[poll_id] = "sent" if result["sent"] else result

    assert (actual_results, sent) == ({1: 409, 2: 409}, [])


def test_crp21_only_creator_and_current_cr_can_email_results(monkeypatch):
    poll(7, status="CLOSED")
    sent = []

    async def capture_email(*args):
        sent.append(args)

    monkeypatch.setattr(
        EmailOtpService, "send_text_email", staticmethod(capture_email)
    )
    with pytest.raises(HTTPException) as missing_error:
        asyncio.run(
            PollService.send_results_email(
                999, PollResultsEmailRequest(), user("cr@example.edu")
            )
        )
    assert missing_error.value.status_code == 404

    InMemoryStore.memberships.add((1, "other-cr@example.edu"))
    InMemoryStore.users["other-cr@example.edu"] = {
        "user_id": 13,
        "email": "other-cr@example.edu",
        "full_name": "Other Course CR",
        "role": "student",
    }
    InMemoryStore.memberships.add((1, "student@example.edu"))
    for denied_user in (user("student@example.edu"), user("other-cr@example.edu")):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                PollService.send_results_email(
                    7, PollResultsEmailRequest(), denied_user
                )
            )
        assert error.value.status_code == 403
    assert sent == []

    InMemoryStore.course_representatives[1] = "student@example.edu"
    with pytest.raises(HTTPException) as former_cr_error:
        asyncio.run(
            PollService.send_results_email(
                7, PollResultsEmailRequest(), user("cr@example.edu")
            )
        )
    assert former_cr_error.value.status_code == 403
    assert sent == []


def test_crp22_missing_teacher_email_returns_service_unavailable(monkeypatch):
    poll(7, status="CLOSED")
    InMemoryStore.courses[1]["teacher_email"] = ""
    sent = []

    async def capture_email(*args):
        sent.append(args)

    monkeypatch.setattr(
        EmailOtpService, "send_text_email", staticmethod(capture_email)
    )
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            PollService.send_results_email(
                7, PollResultsEmailRequest(), user("cr@example.edu")
            )
        )

    assert error.value.status_code == 503
    assert sent == []


def test_crp23_poll_responses_expose_aggregate_tallies_and_own_vote_only():
    poll(7)
    InMemoryStore.poll_votes.update({(7, 10): 0, (7, 11): 1})

    result = asyncio.run(
        PollService.list_course_polls(1, user("student@example.edu"))
    )[0]
    response_data = result.model_dump()

    assert result.my_vote == 1
    assert result.total_votes == 2
    assert [(option.votes, option.percentage) for option in result.options] == [
        (1, 50.0),
        (1, 50.0),
    ]
    assert "votes" not in response_data
    assert "student_id" not in response_data
    assert "student_votes" not in response_data
