import asyncio

import httpx
import pytest
from fastapi import HTTPException

from app.config import settings
from app.repositories.gradebook_repository import GradebookRepository
from app.schemas.announcement import AnnouncementCreate
from app.schemas.result_email import ResultEmailRequest
from app.schemas.streaming import CourseStreamingPreferenceUpdate, PlatformUpsertRequest
from app.services import email_otp_service
from app.services.announcement_service import AnnouncementService
from app.services.course_service import CourseService
from app.services.result_email_service import ResultEmailService
from app.services.streaming import service as streaming
from app.services.streaming.payload_factory import StreamingEvent
from app.services.streaming.service import NotificationDispatcher, StreamingService

TEACHER = {"user_id": 1, "role": "teacher", "email": "t@example.edu"}
CATEGORIES = [
    {"name": "Attendance", "total_marks": 5},
    {"name": "CT", "total_marks": 10},
    {"name": "Final", "total_marks": 60},
]


def _student(student_id, name, marks, attendance=None):
    return {
        "student_id": student_id,
        "full_name": name,
        "attendance_percent": attendance,
        "marks": [
            {"assessment_name": key, "marks_obtained": value, "total_marks": 10}
            for key, value in marks.items()
        ],
    }


@pytest.fixture
def brevo(monkeypatch):
    """Capture requests to Brevo; ``reply`` is the status code or exception it answers with."""

    class Brevo:
        requests: list = []
        reply = 201

    box = Brevo()
    box.requests = []

    class Client:
        async def post(self, url, *, json, **_):
            box.requests.append(json)
            if isinstance(box.reply, Exception):
                raise box.reply
            return httpx.Response(box.reply, request=httpx.Request("POST", url))

    monkeypatch.setattr(email_otp_service.streaming_http, "get", lambda: Client())
    monkeypatch.setattr(settings, "brevo_api_key", "key")
    monkeypatch.setattr(settings, "brevo_sender_email", "sender@example.edu")
    return box


@pytest.fixture
def gradebook(monkeypatch):
    async def owner(*_args, **_kwargs):
        return {"course_code": "CSE 1", "course_name": "A <b> Course"}

    async def book(*_args):
        return {
            "classes_held": 4,
            "students": [
                _student(1, "Asha", {"ct": 7.5, "Final": "50.00"}, attendance=50.0),
                _student(2, "Badrul", {"CT": 9}),
                _student(3, "Chitra", {}),
            ],
        }

    async def distribution(*_args):
        return CATEGORIES

    async def emails(*_args):
        return {1: "a@example.edu", 2: "b@example.edu", 3: "c@example.edu"}

    monkeypatch.setattr(CourseService, "require_course_owner", staticmethod(owner))
    monkeypatch.setattr(GradebookRepository, "get_gradebook", book)
    monkeypatch.setattr(GradebookRepository, "get_marks_distribution", distribution)
    monkeypatch.setattr(GradebookRepository, "student_emails", emails)


def _send(**payload):
    return asyncio.run(ResultEmailService.send(1, ResultEmailRequest(**payload), TEACHER, object()))


def test_each_student_gets_only_their_own_marks(brevo, gradebook):
    assert _send() == {"sent": 2, "skipped": 1}
    (request,) = brevo.requests
    first, second = request["messageVersions"]
    assert first["to"] == [{"email": "a@example.edu"}]
    assert second["to"] == [{"email": "b@example.edu"}]
    for value in ("2.5 / 5", "7.5 / 10", "50 / 60", "60 / 75", "A &lt;b&gt; Course"):
        assert value in first["htmlContent"], value
    assert "Badrul" not in first["htmlContent"]
    assert "9 / 10" in second["htmlContent"] and "Not marked yet" in second["htmlContent"]
    # The shared part of the request must never hold anyone's marks.
    assert "Asha" not in request["htmlContent"] and "/ 10" not in request["htmlContent"]


def test_one_student_and_one_category(brevo, gradebook):
    assert _send(student_ids=[1], assessment_names=["final"]) == {"sent": 1, "skipped": 0}
    (version,) = brevo.requests[0]["messageVersions"]
    assert "50 / 60" in version["htmlContent"]
    assert "CT" not in version["htmlContent"] and "Total" not in version["htmlContent"]


def test_nothing_to_send_does_not_call_the_provider(brevo, gradebook):
    assert _send(student_ids=[3]) == {"sent": 0, "skipped": 1}
    assert brevo.requests == []


@pytest.mark.parametrize("payload", [{"student_ids": [99]}, {"assessment_names": ["Viva"]}])
def test_unknown_student_or_category_is_refused(brevo, gradebook, payload):
    with pytest.raises(HTTPException) as error:
        _send(**payload)
    assert error.value.status_code == 422
    assert brevo.requests == []


@pytest.mark.parametrize(
    ("reply", "message"),
    [(400, "nothing was sent"), (httpx.ReadTimeout("slow"), "may or may not")],
)
def test_provider_failure_is_reported(brevo, gradebook, reply, message):
    brevo.reply = reply
    with pytest.raises(HTTPException) as error:
        _send()
    assert error.value.status_code == 503
    assert message in error.value.detail


@pytest.fixture
def course_alerts(monkeypatch):
    async def access(*_args, **_kwargs):
        return {}

    tasks = []
    monkeypatch.setattr(CourseService, "require_course_access", staticmethod(access))
    monkeypatch.setattr(streaming, "_MEMORY_USER_PLATFORMS", {})
    monkeypatch.setattr(streaming, "_MEMORY_COURSE_PREFS", {})
    learners = [_learner(user_id) for user_id in (11, 12, 13)]
    monkeypatch.setattr(streaming.InMemoryStore, "users", {item["email"]: item for item in learners})
    monkeypatch.setattr(
        streaming.InMemoryStore, "memberships", {(1, item["email"]) for item in learners}
    )
    monkeypatch.setattr(streaming, "spawn_background", tasks.append)
    return tasks


def _learner(user_id):
    return {"user_id": user_id, "role": "student", "email": f"s{user_id}@example.edu"}


def _email_alerts(user_id, is_enabled):
    payload = CourseStreamingPreferenceUpdate(platform_name="EMAIL", is_enabled=is_enabled)
    return asyncio.run(StreamingService.update_course_preference(1, payload, _learner(user_id)))


def _event(event_type):
    return StreamingEvent(
        course_id=1,
        course_code="CSE 1",
        course_name="Course",
        event_type=event_type,
        reference_id=5,
        title="Room\nchange",
        content="<script>",
        author_name="Teacher",
    )


def test_announcement_emails_reach_only_students_who_turned_them_on(brevo, course_alerts):
    for user_id in (11, 12, 13):
        assert _email_alerts(user_id, True).is_connected
    _email_alerts(13, False)

    async def post(event_type):
        dispatcher = NotificationDispatcher(retry_delay_seconds=0, max_retries=2)
        sent = await StreamingService.stream_course_event(
            _event(event_type), author=TEACHER, dispatcher=dispatcher
        )
        for task in course_alerts:
            await task
        course_alerts.clear()
        return sent

    for event_type in ("ASSIGNMENT_PUBLISHED", "QUIZ_PUBLISHED", "POLL_CREATED"):
        assert asyncio.run(post(event_type)) == 0
    assert brevo.requests == []

    assert asyncio.run(post("ANNOUNCEMENT")) == 2
    (request,) = brevo.requests
    versions = request["messageVersions"]
    assert [version["to"] for version in versions] == [
        [{"email": "s11@example.edu"}],
        [{"email": "s12@example.edu"}],
    ]
    assert versions[0]["subject"] == "[CSE 1] Room change"
    assert "&lt;script&gt;" in versions[0]["htmlContent"]

    # A slow answer may mean the emails went out, so only a clear refusal is retried.
    brevo.requests.clear()
    brevo.reply = httpx.ReadTimeout("slow")
    asyncio.run(post("ANNOUNCEMENT"))
    assert len(brevo.requests) == 1
    brevo.requests.clear()
    brevo.reply = 500
    asyncio.run(post("ANNOUNCEMENT"))
    assert len(brevo.requests) == 3


def test_announcement_email_survives_a_new_secret_and_names_the_author(
    brevo, course_alerts, monkeypatch
):
    async def author(*_args):
        return {}

    monkeypatch.setattr(CourseService, "require_course_announcement_author", staticmethod(author))
    monkeypatch.setattr(streaming.InMemoryStore, "announcements", {})
    _email_alerts(11, True)
    # Laptop and server share the database but may not share secrets.
    monkeypatch.setattr(settings, "jwt_secret_key", "another-secret-key-that-is-long-enough")
    monkeypatch.setattr(settings, "streaming_encryption_key", "")

    async def post():
        await AnnouncementService.create_announcement(
            1,
            AnnouncementCreate(title="Long", content="&" * 10_001),
            {**TEACHER, "full_name": "Tara Teacher"},
        )
        for task in course_alerts:
            await task

    asyncio.run(post())
    (version,) = brevo.requests[0]["messageVersions"]
    assert version["to"] == [{"email": "s11@example.edu"}]
    assert "Posted by Tara Teacher" in version["htmlContent"]
    assert TEACHER["email"] not in version["htmlContent"]
    assert version["htmlContent"].count("&amp;") == 10_000
    assert "Read the rest on the course page." in version["htmlContent"]


def test_students_cannot_point_email_alerts_at_another_address(course_alerts):
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            StreamingService.upsert_platform(
                "EMAIL", PlatformUpsertRequest(destination_id="victim@example.edu"), _learner(11)
            )
        )
    assert error.value.status_code == 404
