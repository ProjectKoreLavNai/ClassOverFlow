#run: PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/Streaming_Notification/test_streaming_notification_cases.py
import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.schemas.streaming import (
    CRBroadcastRequest,
    CourseStreamingPreferenceUpdate,
    DiscordLinkRequest,
    DiscordVerifyRequest,
    PlatformUpsertRequest,
    TelegramVerifyRequest,
)
from app.repositories.in_memory_store import InMemoryStore
from app.services.streaming import adapters as adapters_module
from app.services.streaming import service as streaming_service
from app.services.streaming.payload_factory import (
    DiscordPayloadFactory,
    StreamingEvent,
    TelegramPayloadFactory,
)
from app.services.streaming.security import (
    decrypt_destination,
    encrypt_destination,
    mask_destination,
    validate_platform_destination,
)
from app.services.streaming.adapters import DeliveryResult
from app.services.streaming.security import create_telegram_link_challenge
from app.services.streaming.circuit_breaker import CircuitBreaker
from app.services.streaming.service import (
    DispatchTarget,
    NotificationDispatcher,
    StreamingService,
)
from app.repositories.streaming_repository import StreamingRepository


@pytest.fixture(autouse=True)
def clear_streaming_memory(monkeypatch):
    # These cases cover a server without WhatsApp keys, whatever the local .env contains.
    monkeypatch.setitem(streaming_service._PLATFORM_META["WHATSAPP"], "supported", False)
    streaming_service._MEMORY_USER_PLATFORMS.clear()
    streaming_service._MEMORY_COURSE_PREFS.clear()
    InMemoryStore.reset()
    InMemoryStore.courses.update(
        {
            1: {
                "course_id": 1,
                "course_name": "Software Engineering",
                "course_code": "CSE-3102",
                "teacher_email": "teacher@example.edu",
                "is_active": True,
            }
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
            "student@example.edu": {
                "user_id": 11,
                "email": "student@example.edu",
                "full_name": "Enrolled Student",
                "role": "student",
            },
            "cr@example.edu": {
                "user_id": 12,
                "email": "cr@example.edu",
                "full_name": "Class Representative",
                "role": "student",
            },
            "outsider@example.edu": {
                "user_id": 13,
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
            (1, "cr@example.edu"),
        }
    )
    yield
    streaming_service._MEMORY_USER_PLATFORMS.clear()
    streaming_service._MEMORY_COURSE_PREFS.clear()
    InMemoryStore.reset()


def student_user():
    return {
        "user_id": 11,
        "email": "student@example.edu",
        "full_name": "Enrolled Student",
        "role": "student",
    }


def discord_destination():
    return ",123456789012345678"  # a server channel


class FakeTelegramAdapter:
    platform_name = "TELEGRAM"

    def __init__(self, chat_id=None):
        self.chat_id = chat_id
        self.sent = []

    async def get_bot_username(self):
        return "classoverflow_test_bot"

    async def find_chat_id_for_start_code(self, link_code):
        return self.chat_id

    async def send(self, destination, payload):
        self.sent.append((destination, payload))
        return DeliveryResult(success=True, status_code=200, retryable=False)


class FakeDiscordAdapter:
    platform_name = "DISCORD"

    def __init__(self):
        self.sent = []

    async def send(self, destination, payload):
        self.sent.append((destination, payload))
        return DeliveryResult(success=True, status_code=204, retryable=False)


def test_sn01_streaming_configuration_rejects_non_student_users():
    for user in (
        {"user_id": 99, "email": "admin@example.edu", "role": "admin"},
        {"user_id": 1, "email": "teacher@example.edu", "role": "teacher"},
        {"user_id": None, "email": None, "role": None},
    ):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                StreamingService.list_platforms(
                    user,
                    session=None,
                )
            )
        assert error.value.status_code in (401, 403)

    assert not streaming_service._MEMORY_USER_PLATFORMS


def test_sn02_supported_platform_catalog():
    platforms = asyncio.run(StreamingService.list_platforms(student_user()))
    by_name = {item.platform_name: item for item in platforms}

    assert by_name["DISCORD"].supported is True
    assert by_name["TELEGRAM"].supported is True
    assert by_name["WHATSAPP"].supported is False
    assert "MESSENGER" not in by_name


def test_sn03_unconfigured_student_status_is_safe():
    platforms = asyncio.run(StreamingService.list_platforms(student_user()))

    assert len(platforms) == 3
    for item in platforms:
        assert item.is_configured is False
        assert item.is_enabled is False
        assert item.masked_destination is None
        assert item.updated_at is None


def test_sn04_discord_destination_is_masked():
    plaintext = discord_destination()
    ciphertext = encrypt_destination(plaintext)
    masked = mask_destination("DISCORD", ciphertext)

    assert masked == "Server channel"


def test_sn05_telegram_chat_id_is_masked():
    ciphertext = encrypt_destination("987654321")
    masked = mask_destination("TELEGRAM", ciphertext)

    assert masked == "98••••321"
    assert "987654321" not in masked


def test_sn06_streaming_destination_encrypts_and_decrypts():
    plaintext = discord_destination()
    ciphertext = encrypt_destination(plaintext)

    assert ciphertext != plaintext
    assert decrypt_destination(ciphertext) == plaintext


def test_sn07_malformed_discord_destination_is_rejected():
    invalid_destinations = (
        "",
        ",",
        "123456789012345678,../@me",
        "https://discord.com/api/webhooks/123456789012345678/abcdefghijklmnopqrstuvwxYZ_0123456789",
        "not-a-url",
    )
    for destination in invalid_destinations:
        with pytest.raises(HTTPException) as error:
            validate_platform_destination("DISCORD", destination)
        assert error.value.status_code == 422


def test_sn08_malformed_telegram_chat_id_is_rejected():
    for destination in ("", "abc", "+987654321", "123"):
        with pytest.raises(HTTPException) as error:
            validate_platform_destination("TELEGRAM", destination)
        assert error.value.status_code == 422


def test_sn09_connect_supported_platform_for_first_time():
    result = asyncio.run(
        StreamingService.upsert_platform(
            "DISCORD",
            PlatformUpsertRequest(
                destination_id=discord_destination(),
                is_enabled=True,
            ),
            student_user(),
            session=None,
            ownership_verified=True,
        )
    )

    assert result.platform_name == "DISCORD"
    assert result.is_configured is True
    assert result.is_enabled is True
    assert result.masked_destination is not None
    assert len(streaming_service._MEMORY_USER_PLATFORMS) == 1


def test_sn10_first_connection_requires_destination():
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            StreamingService.upsert_platform(
                "TELEGRAM",
                PlatformUpsertRequest(destination_id=None, is_enabled=True),
                student_user(),
                session=None,
            )
        )

    assert error.value.status_code == 422
    assert not streaming_service._MEMORY_USER_PLATFORMS


def test_sn11_update_existing_platform_preserves_destination():
    asyncio.run(
        StreamingService.upsert_platform(
            "DISCORD",
            PlatformUpsertRequest(destination_id=discord_destination(), is_enabled=True),
            student_user(),
            session=None,
            ownership_verified=True,
        )
    )
    stored_before = streaming_service._MEMORY_USER_PLATFORMS[(11, "DISCORD")]

    result = asyncio.run(
        StreamingService.upsert_platform(
            "DISCORD",
            PlatformUpsertRequest(destination_id=None, is_enabled=False),
            student_user(),
            session=None,
        )
    )
    stored_after = streaming_service._MEMORY_USER_PLATFORMS[(11, "DISCORD")]

    assert stored_after["destination_id"] == stored_before["destination_id"]
    assert stored_after["is_enabled"] is False
    assert result.is_enabled is False


def test_sn12_unsupported_platform_is_rejected():
    for platform_name in ("WHATSAPP", "MESSENGER"):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                StreamingService.upsert_platform(
                    platform_name,
                    PlatformUpsertRequest(destination_id="destination", is_enabled=True),
                    student_user(),
                    session=None,
                )
            )
        assert error.value.status_code in (400, 404)
    assert not streaming_service._MEMORY_USER_PLATFORMS


def test_sn13_delete_existing_platform_connection():
    asyncio.run(
        StreamingService.upsert_platform(
            "DISCORD",
            PlatformUpsertRequest(destination_id=discord_destination(), is_enabled=True),
            student_user(),
            session=None,
            ownership_verified=True,
        )
    )
    asyncio.run(
        StreamingService.delete_platform("DISCORD", student_user(), session=None)
    )

    assert (11, "DISCORD") not in streaming_service._MEMORY_USER_PLATFORMS
    dispatcher = NotificationDispatcher(adapters={"DISCORD": FakeDiscordAdapter()})
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            StreamingService.test_platform(
                "DISCORD",
                student_user(),
                dispatcher,
                session=None,
            )
        )
    assert error.value.status_code == 404


def test_sn14_delete_unknown_platform_connection():
    asyncio.run(
        StreamingService.upsert_platform(
            "DISCORD",
            PlatformUpsertRequest(destination_id=discord_destination(), is_enabled=True),
            student_user(),
            session=None,
            ownership_verified=True,
        )
    )
    before = dict(streaming_service._MEMORY_USER_PLATFORMS)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            StreamingService.delete_platform("TELEGRAM", student_user(), session=None)
        )

    assert error.value.status_code == 404
    assert streaming_service._MEMORY_USER_PLATFORMS == before


def test_sn15_generate_telegram_link_challenge():
    adapter = FakeTelegramAdapter()
    dispatcher = NotificationDispatcher(adapters={"TELEGRAM": adapter})

    first = asyncio.run(
        StreamingService.create_telegram_link(student_user(), dispatcher)
    )
    second = asyncio.run(
        StreamingService.create_telegram_link(student_user(), dispatcher)
    )

    assert first.bot_username == "classoverflow_test_bot"
    assert first.deep_link_url.startswith(
        "https://t.me/classoverflow_test_bot?start=cf_"
    )
    assert len(first.verification_token) > 10
    assert first.link_code.startswith("cf_")
    assert first.link_code != second.link_code
    assert first.verification_token != second.verification_token


def test_sn16_reject_expired_mismatched_and_invalid_telegram_tokens(monkeypatch):
    student_id = 11
    link_code, verification_token = create_telegram_link_challenge(student_id)
    adapter = FakeTelegramAdapter(chat_id="987654321")
    dispatcher = NotificationDispatcher(adapters={"TELEGRAM": adapter})

    with pytest.raises(HTTPException) as invalid_error:
        asyncio.run(
            StreamingService.verify_telegram_link(
                TelegramVerifyRequest(verification_token="invalid-token"),
                student_user(),
                dispatcher,
                session=None,
            )
        )
    assert invalid_error.value.status_code == 400

    _, mismatched_token = create_telegram_link_challenge(12)
    with pytest.raises(HTTPException) as mismatch_error:
        asyncio.run(
            StreamingService.verify_telegram_link(
                TelegramVerifyRequest(verification_token=mismatched_token),
                student_user(),
                dispatcher,
                session=None,
            )
        )
    assert mismatch_error.value.status_code == 400

    monkeypatch.setattr(
        "app.services.streaming.security.time.time",
        lambda: 9999999999,
    )
    with pytest.raises(HTTPException) as expired_error:
        asyncio.run(
            StreamingService.verify_telegram_link(
                TelegramVerifyRequest(verification_token=verification_token),
                student_user(),
                dispatcher,
                session=None,
            )
        )
    assert expired_error.value.status_code == 400
    assert (11, "TELEGRAM") not in streaming_service._MEMORY_USER_PLATFORMS


def test_sn17_reject_telegram_verification_before_start():
    link_code, verification_token = create_telegram_link_challenge(11)
    adapter = FakeTelegramAdapter(chat_id=None)
    dispatcher = NotificationDispatcher(adapters={"TELEGRAM": adapter})

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            StreamingService.verify_telegram_link(
                TelegramVerifyRequest(verification_token=verification_token),
                student_user(),
                dispatcher,
                session=None,
            )
        )

    assert error.value.status_code == 404
    assert (11, "TELEGRAM") not in streaming_service._MEMORY_USER_PLATFORMS


def test_sn18_complete_telegram_linking_and_send_welcome():
    link_code, verification_token = create_telegram_link_challenge(11)
    adapter = FakeTelegramAdapter(chat_id="987654321")
    dispatcher = NotificationDispatcher(adapters={"TELEGRAM": adapter})

    result = asyncio.run(
        StreamingService.verify_telegram_link(
            TelegramVerifyRequest(verification_token=verification_token),
            student_user(),
            dispatcher,
            session=None,
        )
    )

    stored = streaming_service._MEMORY_USER_PLATFORMS[(11, "TELEGRAM")]
    assert result.platform_name == "TELEGRAM"
    assert result.is_configured is True
    assert result.is_enabled is True
    assert decrypt_destination(stored["destination_id"]) == "987654321"
    assert len(adapter.sent) == 1
    assert adapter.sent[0][0] == "987654321"
    assert "parse_mode" in adapter.sent[0][1]


def test_sn19_send_test_notification_to_discord():
    asyncio.run(
        StreamingService.upsert_platform(
            "DISCORD",
            PlatformUpsertRequest(destination_id=discord_destination(), is_enabled=True),
            student_user(),
            session=None,
            ownership_verified=True,
        )
    )
    adapter = FakeDiscordAdapter()
    dispatcher = NotificationDispatcher(adapters={"DISCORD": adapter})

    result = asyncio.run(
        StreamingService.test_platform(
            "DISCORD",
            student_user(),
            dispatcher,
            session=None,
        )
    )

    assert result.delivered is True
    assert result.platform_name == "DISCORD"
    assert len(adapter.sent) == 1
    assert adapter.sent[0][0] == "123456789012345678"
    assert "embeds" in adapter.sent[0][1]


def test_sn20_send_test_notification_to_telegram():
    asyncio.run(
        StreamingService.upsert_platform(
            "TELEGRAM",
            PlatformUpsertRequest(destination_id="987654321", is_enabled=True),
            student_user(),
            session=None,
        )
    )
    adapter = FakeTelegramAdapter()
    dispatcher = NotificationDispatcher(adapters={"TELEGRAM": adapter})

    result = asyncio.run(
        StreamingService.test_platform(
            "TELEGRAM",
            student_user(),
            dispatcher,
            session=None,
        )
    )

    assert result.delivered is True
    assert result.platform_name == "TELEGRAM"
    assert len(adapter.sent) == 1
    assert adapter.sent[0][0] == "987654321"
    assert adapter.sent[0][1]["parse_mode"] == "HTML"


def test_sn21_reject_test_notification_for_unconnected_platform():
    adapter = FakeDiscordAdapter()
    dispatcher = NotificationDispatcher(adapters={"DISCORD": adapter})

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            StreamingService.test_platform(
                "DISCORD",
                student_user(),
                dispatcher,
                session=None,
            )
        )

    assert error.value.status_code == 404
    assert adapter.sent == []


def test_sn22_format_announcement_payloads_for_discord_and_telegram():
    event = StreamingEvent(
        course_id=1,
        course_code="CSE-3102",
        course_name="Software Engineering",
        event_type="ANNOUNCEMENT",
        reference_id=7,
        title="Lab moved",
        content="The lab will move to Room 402.",
        author_name="Course Teacher",
    )

    discord = DiscordPayloadFactory().build_payload(event)
    telegram = TelegramPayloadFactory().build_payload(event)

    discord_text = str(discord)
    assert "CSE-3102" in discord_text
    assert "Lab moved" in discord_text
    assert "The lab will move to Room 402." in discord_text
    assert "Course Teacher" in discord_text
    assert "New Announcement" in discord_text

    assert "CSE-3102" in telegram["text"]
    assert "Lab moved" in telegram["text"]
    assert "The lab will move to Room 402." in telegram["text"]
    assert "Course Teacher" in telegram["text"]
    assert telegram["parse_mode"] == "HTML"


def test_sn23_format_assignment_quiz_and_poll_payloads():
    deadline = datetime.now(timezone.utc) + timedelta(days=2)

    assignment = StreamingEvent(
        course_id=1,
        course_code="CSE-3102",
        course_name="Software Engineering",
        event_type="ASSIGNMENT_PUBLISHED",
        reference_id=1,
        title="Assignment 1",
        content="Submit your design.",
        author_name="Course Teacher",
        deadline=deadline,
        total_marks="100",
    )
    quiz = StreamingEvent(
        course_id=1,
        course_code="CSE-3102",
        course_name="Software Engineering",
        event_type="QUIZ_PUBLISHED",
        reference_id=2,
        title="Quiz 1",
        content="Complete all questions.",
        author_name="Course Teacher",
        deadline=deadline,
        duration_minutes=30,
        question_count=20,
        total_marks="50",
    )
    poll = StreamingEvent(
        course_id=1,
        course_code="CSE-3102",
        course_name="Software Engineering",
        event_type="POLL_CREATED",
        reference_id=3,
        title="Choose a lab slot",
        content="Select one option.",
        author_name="Course Teacher",
        deadline=deadline,
    )

    discord = DiscordPayloadFactory()
    for event, expected in (
        (assignment, ("New Assignment Published", "Deadline", "100")),
        (quiz, ("New MCQ Quiz", "Available Until", "20", "30 min", "50")),
        (poll, ("New Class Poll", "Closes")),
    ):
        rendered = str(discord.build_payload(event))
        for value in expected:
            assert value in rendered

    telegram = TelegramPayloadFactory()
    assert "Deadline:" in telegram.build_payload(assignment)["text"]
    assert "20 questions" in telegram.build_payload(quiz)["text"]
    assert "Available until:" in telegram.build_payload(quiz)["text"]
    assert "Closes:" in telegram.build_payload(poll)["text"]


def test_sn24_escape_telegram_html_and_truncate_content():
    event = StreamingEvent(
        course_id=1,
        course_code="<CSE>",
        course_name="Software & Engineering",
        event_type="ANNOUNCEMENT",
        reference_id=8,
        title="<Lab>",
        content="<script>alert('x')</script>" + ("Long content " * 500),
        author_name="<Teacher>",
    )

    payload = TelegramPayloadFactory().build_payload(event)

    assert payload["parse_mode"] == "HTML"
    assert "&lt;CSE&gt;" in payload["text"]
    assert "&lt;Lab&gt;" in payload["text"]
    assert "&lt;script&gt;" in payload["text"]
    assert "Software &amp; Engineering" in payload["text"]
    assert len(payload["text"]) <= 4096


def test_sn25_limit_discord_embed_content_and_fields():
    event = StreamingEvent(
        course_id=1,
        course_code="CSE-3102",
        course_name="Software Engineering",
        event_type="ANNOUNCEMENT",
        reference_id=9,
        title="T" * 500,
        content="D" * 5000,
        author_name="A" * 300,
        deadline=datetime.now(timezone.utc),
    )

    payload = DiscordPayloadFactory().build_payload(event)
    embed = payload["embeds"][0]

    assert len(embed["title"]) <= 256
    assert len(embed["description"]) <= 1803
    assert len(embed["fields"]) >= 2


def test_sn26_list_course_streaming_preferences():
    asyncio.run(
        StreamingService.upsert_platform(
            "DISCORD",
            PlatformUpsertRequest(destination_id=discord_destination(), is_enabled=True),
            student_user(),
            session=None,
            ownership_verified=True,
        )
    )
    asyncio.run(
        StreamingService.update_course_preference(
            1,
            CourseStreamingPreferenceUpdate(platform_name="DISCORD", is_enabled=True),
            student_user(),
            session=None,
        )
    )

    preferences = asyncio.run(
        StreamingService.list_course_preferences(
            1,
            student_user(),
            session=None,
        )
    )
    by_name = {item.platform_name: item for item in preferences}

    assert by_name["DISCORD"].is_connected is True
    assert by_name["DISCORD"].is_enabled is True
    assert by_name["TELEGRAM"].is_connected is False
    assert by_name["TELEGRAM"].is_enabled is False


def test_sn27_enable_preference_only_for_connected_platform():
    with pytest.raises(HTTPException) as disconnected_error:
        asyncio.run(
            StreamingService.update_course_preference(
                1,
                CourseStreamingPreferenceUpdate(platform_name="DISCORD", is_enabled=True),
                student_user(),
                session=None,
            )
        )
    assert disconnected_error.value.status_code == 400

    asyncio.run(
        StreamingService.upsert_platform(
            "DISCORD",
            PlatformUpsertRequest(destination_id=discord_destination(), is_enabled=False),
            student_user(),
            session=None,
            ownership_verified=True,
        )
    )
    with pytest.raises(HTTPException) as disabled_error:
        asyncio.run(
            StreamingService.update_course_preference(
                1,
                CourseStreamingPreferenceUpdate(platform_name="DISCORD", is_enabled=True),
                student_user(),
                session=None,
            )
        )
    assert disabled_error.value.status_code == 400

    asyncio.run(
        StreamingService.upsert_platform(
            "DISCORD",
            PlatformUpsertRequest(destination_id=None, is_enabled=True),
            student_user(),
            session=None,
        )
    )
    result = asyncio.run(
        StreamingService.update_course_preference(
            1,
            CourseStreamingPreferenceUpdate(platform_name="DISCORD", is_enabled=True),
            student_user(),
            session=None,
        )
    )
    assert result.is_connected is True
    assert result.is_enabled is True


def test_sn28_disable_preference_without_disconnecting_platform():
    asyncio.run(
        StreamingService.upsert_platform(
            "DISCORD",
            PlatformUpsertRequest(destination_id=discord_destination(), is_enabled=True),
            student_user(),
            session=None,
            ownership_verified=True,
        )
    )
    asyncio.run(
        StreamingService.update_course_preference(
            1,
            CourseStreamingPreferenceUpdate(platform_name="DISCORD", is_enabled=True),
            student_user(),
            session=None,
        )
    )

    result = asyncio.run(
        StreamingService.update_course_preference(
            1,
            CourseStreamingPreferenceUpdate(platform_name="DISCORD", is_enabled=False),
            student_user(),
            session=None,
        )
    )

    assert result.is_connected is True
    assert result.is_enabled is False
    assert streaming_service._MEMORY_USER_PLATFORMS[(11, "DISCORD")]["is_enabled"] is True


def test_sn29_restrict_preference_access_to_course_members():
    outsider = {
        "user_id": 13,
        "email": "outsider@example.edu",
        "full_name": "Outside Student",
        "role": "student",
    }

    with pytest.raises(HTTPException) as list_error:
        asyncio.run(
            StreamingService.list_course_preferences(1, outsider, session=None)
        )
    assert list_error.value.status_code == 403

    with pytest.raises(HTTPException) as update_error:
        asyncio.run(
            StreamingService.update_course_preference(
                1,
                CourseStreamingPreferenceUpdate(platform_name="DISCORD", is_enabled=True),
                outsider,
                session=None,
            )
        )
    assert update_error.value.status_code == 403


def test_sn30_reject_cr_broadcast_from_unauthorized_users():
    InMemoryStore.course_representatives[1] = "cr@example.edu"
    payload = CRBroadcastRequest(
        title="Deadline reminder",
        message="Submit by Friday.",
        notice_type="DEADLINE_ALERT",
    )
    unauthorized_users = (
        student_user(),
        {
            "user_id": 1,
            "email": "teacher@example.edu",
            "full_name": "Course Teacher",
            "role": "teacher",
        },
        {
            "user_id": 99,
            "email": "admin@example.edu",
            "full_name": "Administrator",
            "role": "admin",
        },
        {
            "user_id": 13,
            "email": "outsider@example.edu",
            "full_name": "Outside Student",
            "role": "student",
        },
    )

    for user in unauthorized_users:
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                StreamingService.broadcast_cr_notice(
                    1,
                    payload,
                    user,
                    session=None,
                    dispatcher=NotificationDispatcher(
                        adapters={"DISCORD": FakeDiscordAdapter()}
                    ),
                )
            )
        assert error.value.status_code == 403


def test_sn31_cr_can_broadcast_deadline_and_schedule_notices(monkeypatch):
    InMemoryStore.course_representatives[1] = "cr@example.edu"
    streaming_service._MEMORY_USER_PLATFORMS[(11, "DISCORD")] = {
        "platform_name": "DISCORD",
        "destination_id": encrypt_destination(discord_destination()),
        "is_enabled": True,
    }
    streaming_service._MEMORY_USER_PLATFORMS[(12, "TELEGRAM")] = {
        "platform_name": "TELEGRAM",
        "destination_id": encrypt_destination("987654321"),
        "is_enabled": True,
    }
    streaming_service._MEMORY_COURSE_PREFS[(1, 11, "DISCORD")] = True
    streaming_service._MEMORY_COURSE_PREFS[(1, 12, "TELEGRAM")] = True
    telegram_adapter = FakeTelegramAdapter()
    discord_adapter = FakeDiscordAdapter()
    dispatcher = NotificationDispatcher(
        adapters={"DISCORD": discord_adapter, "TELEGRAM": telegram_adapter}
    )
    scheduled = []
    monkeypatch.setattr(
        streaming_service,
        "spawn_background",
        lambda coroutine: scheduled.append(coroutine),
    )

    responses = []
    for notice_type, title in (
        ("DEADLINE_ALERT", "Deadline reminder"),
        ("SCHEDULE_UPDATE", "Room changed"),
    ):
        response = asyncio.run(
            StreamingService.broadcast_cr_notice(
                1,
                CRBroadcastRequest(
                    title=title,
                    message="Please check the course update.",
                    notice_type=notice_type,
                ),
                {
                    "user_id": 12,
                    "email": "cr@example.edu",
                    "full_name": "Class Representative",
                    "role": "student",
                },
                session=None,
                dispatcher=dispatcher,
            )
        )
        responses.append(response)

    assert [response.queued_targets for response in responses] == [2, 2]
    assert [response.platforms for response in responses] == [
        ["DISCORD", "TELEGRAM"],
        ["DISCORD", "TELEGRAM"],
    ]
    assert "2 student streams" in responses[0].detail
    assert len(scheduled) == 2
    asyncio.run(_await_coroutines(scheduled))
    assert len(discord_adapter.sent) == 2
    assert len(telegram_adapter.sent) == 2
    assert "Deadline Reminder" in str(discord_adapter.sent[0][1])
    assert "Schedule Update" in str(discord_adapter.sent[1][1])
    assert "Deadline Reminder" in telegram_adapter.sent[0][1]["text"]
    assert "Schedule Update" in telegram_adapter.sent[1][1]["text"]


def _await_coroutines(coroutines):
    async def await_all():
        await asyncio.gather(*coroutines)

    return await_all()


def test_sn32_broadcast_returns_valid_empty_result_without_stream_targets():
    InMemoryStore.course_representatives[1] = "cr@example.edu"

    response = asyncio.run(
        StreamingService.broadcast_cr_notice(
            1,
            CRBroadcastRequest(title="No recipients", message="No streams enabled."),
            {
                "user_id": 12,
                "email": "cr@example.edu",
                "full_name": "Class Representative",
                "role": "student",
            },
            session=None,
        )
    )

    assert response.course_id == 1
    assert response.announcement_id is not None
    assert response.queued_targets == 0
    assert response.platforms == []
    assert "No enrolled students" in response.detail
    assert "Stream" in response.detail
    stream_item = InMemoryStore.announcements[response.announcement_id]
    assert stream_item["course_id"] == 1
    assert stream_item["title"] == "No recipients"
    assert stream_item["content"] == "No streams enabled."
    assert stream_item["author_email"] == "cr@example.edu"
    assert stream_item["author_role"] == "CR"


def test_sn33_target_selection_excludes_disabled_unenrolled_and_unsupported(monkeypatch):
    streaming_service._MEMORY_USER_PLATFORMS.update(
        {
            (11, "DISCORD"): {
                "platform_name": "DISCORD",
                "destination_id": encrypt_destination(discord_destination()),
                "is_enabled": True,
            },
            (12, "DISCORD"): {
                "platform_name": "DISCORD",
                "destination_id": encrypt_destination(discord_destination()),
                "is_enabled": True,
            },
            (11, "TELEGRAM"): {
                "platform_name": "TELEGRAM",
                "destination_id": encrypt_destination("987654321"),
                "is_enabled": False,
            },
            (13, "DISCORD"): {
                "platform_name": "DISCORD",
                "destination_id": encrypt_destination(discord_destination()),
                "is_enabled": True,
            },
        }
    )
    streaming_service._MEMORY_COURSE_PREFS.update(
        {
            (1, 11, "DISCORD"): True,
            (1, 12, "DISCORD"): False,
            (1, 11, "TELEGRAM"): True,
            (1, 13, "DISCORD"): True,
        }
    )
    scheduled = []

    def discard_background(coroutine):
        coroutine.close()
        scheduled.append(True)

    monkeypatch.setattr(streaming_service, "spawn_background", discard_background)
    event = StreamingEvent(
        course_id=1,
        course_code="CSE-3102",
        course_name="Software Engineering",
        event_type="ANNOUNCEMENT",
        reference_id=21,
        title="Update",
        content="Course update",
        author_name="Teacher",
    )

    result = asyncio.run(
        StreamingService._stream_course_event_with_summary(
            event,
            author=student_user(),
            dispatcher=NotificationDispatcher(adapters={"DISCORD": FakeDiscordAdapter()}),
        )
    )
    assert result == (1, ["DISCORD"])

    streaming_service._MEMORY_USER_PLATFORMS[(11, "WHATSAPP")] = {
        "platform_name": "WHATSAPP",
        "destination_id": encrypt_destination("unsupported"),
        "is_enabled": True,
    }
    streaming_service._MEMORY_COURSE_PREFS[(1, 11, "WHATSAPP")] = True
    result = asyncio.run(
        StreamingService._stream_course_event_with_summary(
            event,
            author=student_user(),
            dispatcher=NotificationDispatcher(adapters={"DISCORD": FakeDiscordAdapter()}),
        )
    )
    assert result == (1, ["DISCORD"])
    assert scheduled == [True, True]


class _FakeMappings:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeSqlResult:
    def __init__(self, inserted_id=None, mappings=None):
        self.inserted_id = inserted_id
        self._mappings = mappings or []

    def scalar_one_or_none(self):
        return self.inserted_id

    def mappings(self):
        return _FakeMappings(self._mappings)


class _QueueSession:
    def __init__(self, results):
        self.results = list(results)
        self.statements = []

    async def execute(self, statement, params):
        self.statements.append((str(statement), params))
        return self.results.pop(0)


def test_sn34_duplicate_notification_insert_uses_conflict_deduplication():
    session = _QueueSession(
        [
            _FakeSqlResult(inserted_id=101),
            _FakeSqlResult(inserted_id=None),
        ]
    )
    repository = StreamingRepository(session)
    params = {
        "course_id": 1,
        "triggered_by_user": 12,
        "event_type": "ANNOUNCEMENT",
        "reference_id": 21,
        "message_payload": '{"title":"Update"}',
        "target_platform": "DISCORD",
        "destination_id": encrypt_destination(discord_destination()),
    }

    first = asyncio.run(repository.enqueue_notification(**params))
    repeated = asyncio.run(repository.enqueue_notification(**params))

    assert first == 101
    assert repeated is None
    assert len(session.statements) == 2
    assert all(
        "ON CONFLICT (event_type, reference_id, destination_id) DO NOTHING" in sql
        for sql, _ in session.statements
    )


def test_sn35_queue_supported_course_event_types_with_pending_payloads():
    event_types = (
        "ANNOUNCEMENT",
        "ASSIGNMENT_PUBLISHED",
        "QUIZ_PUBLISHED",
        "POLL_CREATED",
        "DEADLINE_ALERT",
    )
    session = _QueueSession(
        [
            _FakeSqlResult(
                mappings=[
                    {"notification_id": index, "destination_id": f"encrypted-{index}"}
                ]
            )
            for index in range(1, len(event_types) + 1)
        ]
    )
    repository = StreamingRepository(session)

    for index, event_type in enumerate(event_types, start=1):
        inserted = asyncio.run(
            repository.enqueue_notifications_bulk(
                course_id=1,
                triggered_by_user=12,
                event_type=event_type,
                reference_id=index,
                rows=[
                    {
                        "message_payload": json.dumps({"title": f"Event {index}"}),
                        "target_platform": "DISCORD",
                        "destination_id": f"encrypted-{index}",
                    }
                ],
            )
        )
        assert inserted == {f"encrypted-{index}": index}
        sql, params = session.statements[index - 1]
        assert "'PENDING'" in sql
        assert params["course_id"] == 1
        assert params["triggered_by_user"] == 12
        assert params["event_type"] == event_type
        assert params["reference_id"] == index
        assert params[f"payload_0"] == json.dumps({"title": f"Event {index}"})
        assert params["platform_0"] == "DISCORD"
        assert params[f"destination_0"] == f"encrypted-{index}"


def test_sn36_course_event_dispatch_is_scheduled_in_background(monkeypatch):
    streaming_service._MEMORY_USER_PLATFORMS[(11, "DISCORD")] = {
        "platform_name": "DISCORD",
        "destination_id": encrypt_destination(discord_destination()),
        "is_enabled": True,
    }
    streaming_service._MEMORY_COURSE_PREFS[(1, 11, "DISCORD")] = True
    adapter = FakeDiscordAdapter()
    scheduled = []
    monkeypatch.setattr(
        streaming_service,
        "spawn_background",
        lambda coroutine: scheduled.append(coroutine),
    )
    event = StreamingEvent(
        course_id=1,
        course_code="CSE-3102",
        course_name="Software Engineering",
        event_type="ANNOUNCEMENT",
        reference_id=36,
        title="Background test",
        content="Dispatch me",
        author_name="Teacher",
    )
    dispatcher = NotificationDispatcher(adapters={"DISCORD": adapter})

    count = asyncio.run(
        StreamingService.stream_course_event(
            event,
            author=student_user(),
            dispatcher=dispatcher,
        )
    )

    assert count == 1
    assert len(scheduled) == 1
    assert adapter.sent == []
    asyncio.run(_await_coroutines(scheduled))
    assert len(adapter.sent) == 1


def test_sn37_successful_delivery_records_sent_and_resets_circuit():
    adapter = FakeDiscordAdapter()
    breaker = CircuitBreaker(failure_threshold=2)
    breaker.record_failure("DISCORD")
    dispatcher = NotificationDispatcher(
        adapters={"DISCORD": adapter},
        circuit_breaker=breaker,
        max_retries=0,
    )
    final_statuses = []

    delivered = asyncio.run(
        dispatcher.dispatch_single(
            DispatchTarget(37, "DISCORD", discord_destination()),
            {"content": "success"},
            final_statuses=final_statuses,
        )
    )

    assert delivered is True
    assert final_statuses == [
        {"notification_id": 37, "status": "SENT", "retry_count": 0}
    ]
    assert breaker.status("DISCORD") == "CLOSED"


def test_sn38_retry_transient_adapter_failures(monkeypatch):
    class RetryAdapter(FakeDiscordAdapter):
        def __init__(self):
            super().__init__()
            self.results = [
                DeliveryResult(False, error="request timed out", retryable=True),
                DeliveryResult(False, status_code=429, error="rate limited", retryable=True),
                DeliveryResult(False, status_code=503, error="unavailable", retryable=True),
                DeliveryResult(True, status_code=204, retryable=False),
            ]

        async def send(self, destination, payload):
            self.sent.append((destination, payload))
            return self.results.pop(0)

    persisted = []

    async def persist(notification_id, status, retry_count, next_retry_at, user_id, role):
        persisted.append((notification_id, status, retry_count, next_retry_at))

    async def no_sleep(_):
        return None

    monkeypatch.setattr(NotificationDispatcher, "_persist_status", staticmethod(persist))
    monkeypatch.setattr(asyncio, "sleep", no_sleep)
    adapter = RetryAdapter()
    dispatcher = NotificationDispatcher(
        adapters={"DISCORD": adapter},
        circuit_breaker=CircuitBreaker(failure_threshold=5),
        retry_delay_seconds=0,
        max_retries=3,
    )

    delivered = asyncio.run(
        dispatcher.dispatch_single(
            DispatchTarget(38, "DISCORD", discord_destination()),
            {"content": "retry"},
        )
    )

    assert delivered is True
    assert len(adapter.sent) == 4
    assert [(status, retries) for _, status, retries, _ in persisted] == [
        ("RETRYING", 1),
        ("RETRYING", 2),
        ("RETRYING", 3),
        ("SENT", 3),
    ]


def test_sn39_permanent_adapter_failure_is_marked_failed():
    class PermanentFailureAdapter(FakeDiscordAdapter):
        async def send(self, destination, payload):
            self.sent.append((destination, payload))
            return DeliveryResult(
                False,
                status_code=400,
                error="invalid destination",
                retryable=False,
            )

    adapter = PermanentFailureAdapter()
    dispatcher = NotificationDispatcher(
        adapters={"DISCORD": adapter},
        max_retries=3,
    )
    final_statuses = []

    delivered = asyncio.run(
        dispatcher.dispatch_single(
            DispatchTarget(39, "DISCORD", discord_destination()),
            {"content": "fail"},
            final_statuses=final_statuses,
        )
    )

    assert delivered is False
    assert len(adapter.sent) == 1
    assert final_statuses == [
        {"notification_id": 39, "status": "FAILED", "retry_count": 0}
    ]


def test_sn40_circuit_opens_after_failure_threshold():
    breaker = CircuitBreaker(failure_threshold=2, cooldown_seconds=10)

    assert breaker.allow_request("DISCORD") is True
    breaker.record_failure("DISCORD")
    assert breaker.status("DISCORD") == "CLOSED"
    breaker.record_failure("DISCORD")

    assert breaker.status("DISCORD") == "OPEN"
    assert breaker.allow_request("DISCORD") is False


def test_sn41_circuit_transitions_to_half_open_then_closed(monkeypatch):
    import app.services.streaming.circuit_breaker as breaker_module

    clock = [100.0]
    monkeypatch.setattr(breaker_module.time, "monotonic", lambda: clock[0])
    breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=1)
    breaker.record_failure("TELEGRAM")
    assert breaker.status("TELEGRAM") == "OPEN"
    assert breaker.allow_request("TELEGRAM") is False

    clock[0] += 1.1
    assert breaker.status("TELEGRAM") == "HALF_OPEN"
    assert breaker.allow_request("TELEGRAM") is True
    breaker.record_success("TELEGRAM")
    assert breaker.status("TELEGRAM") == "CLOSED"


def test_sn42_dispatch_many_processes_targets_concurrently(monkeypatch):
    class ConcurrentAdapter(FakeDiscordAdapter):
        def __init__(self):
            super().__init__()
            self.active = 0
            self.max_active = 0

        async def send(self, destination, payload):
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            await asyncio.sleep(0)
            self.sent.append((destination, payload))
            self.active -= 1
            return DeliveryResult(True, status_code=204, retryable=False)

    persisted = []

    async def persist_bulk(updates, user_id, role):
        persisted.append(updates)

    monkeypatch.setattr(
        NotificationDispatcher,
        "_persist_statuses_bulk",
        staticmethod(persist_bulk),
    )
    adapter = ConcurrentAdapter()
    dispatcher = NotificationDispatcher(adapters={"DISCORD": adapter})
    targets = [
        DispatchTarget(index, "DISCORD", f"{10**17 + index}")
        for index in (1, 2, 3)
    ]

    asyncio.run(
        dispatcher.dispatch_many(
            targets,
            {"DISCORD": {"content": "parallel"}},
        )
    )

    assert adapter.max_active == 3
    assert len(adapter.sent) == 3
    assert len(persisted) == 1
    assert {row["status"] for row in persisted[0]} == {"SENT"}
    assert {row["notification_id"] for row in persisted[0]} == {1, 2, 3}


def test_sn43_test_delivery_failure_returns_502_without_destination():
    class PermanentFailureAdapter(FakeDiscordAdapter):
        async def send(self, destination, payload):
            self.sent.append((destination, payload))
            return DeliveryResult(
                False,
                status_code=400,
                error="remote endpoint rejected the test message",
                retryable=False,
            )

    asyncio.run(
        StreamingService.upsert_platform(
            "DISCORD",
            PlatformUpsertRequest(destination_id=discord_destination(), is_enabled=True),
            student_user(),
            session=None,
            ownership_verified=True,
        )
    )
    dispatcher = NotificationDispatcher(adapters={"DISCORD": PermanentFailureAdapter()})

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            StreamingService.test_platform(
                "DISCORD",
                student_user(),
                dispatcher,
                session=None,
            )
        )

    assert error.value.status_code == 502
    assert discord_destination() not in str(error.value.detail)


def test_sn44_queue_persistence_failure_still_dispatches(monkeypatch, caplog):
    class NestedTransaction:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

    class FakeSession:
        def begin_nested(self):
            return NestedTransaction()

        async def commit(self):
            return None

    class FailingQueueRepository:
        async def list_course_streaming_targets(self, course_id):
            return [
                {
                    "student_id": 11,
                    "platform_name": "DISCORD",
                    "destination_id": encrypt_destination(discord_destination()),
                }
            ]

        async def enqueue_notifications_bulk(self, **kwargs):
            raise IntegrityError("insert", {}, Exception("queue unavailable"))

    monkeypatch.setattr(
        streaming_service,
        "StreamingRepository",
        lambda session: FailingQueueRepository(),
    )
    scheduled = []
    monkeypatch.setattr(
        streaming_service,
        "spawn_background",
        lambda coroutine: scheduled.append(coroutine),
    )
    adapter = FakeDiscordAdapter()
    event = StreamingEvent(
        course_id=1,
        course_code="CSE-3102",
        course_name="Software Engineering",
        event_type="ANNOUNCEMENT",
        reference_id=44,
        title="Queue outage",
        content="Still dispatch",
        author_name="Teacher",
    )

    count = asyncio.run(
        StreamingService.stream_course_event(
            event,
            author=student_user(),
            session=FakeSession(),
            dispatcher=NotificationDispatcher(adapters={"DISCORD": adapter}),
        )
    )

    assert count == 1
    assert "Could not record ANNOUNCEMENT in notification_queue" in caplog.text
    assert len(scheduled) == 1
    asyncio.run(_await_coroutines(scheduled))
    assert len(adapter.sent) == 1


def test_sn45_primary_course_event_survives_streaming_unavailability(monkeypatch):
    from app.services.announcement_service import AnnouncementService
    from app.services.assignment_service import AssignmentService
    from app.services.poll_service import PollService
    from app.services.quiz_service import QuizService

    async def unavailable(*args, **kwargs):
        raise RuntimeError("streaming unavailable")

    monkeypatch.setattr(StreamingService, "stream_course_event", unavailable)

    asyncio.run(
        AnnouncementService._stream_announcement(
            {
                "announcement_id": 45,
                "course_id": 1,
                "title": "Primary announcement",
                "content": "Saved before streaming.",
            },
            {
                "user_id": 1,
                "email": "teacher@example.edu",
                "role": "teacher",
            },
            None,
        )
    )

    class SummaryRepository:
        def __init__(self, session):
            pass

        async def get_course_summary(self, course_id):
            return {
                "course_id": course_id,
                "course_code": "CSE-3102",
                "course_name": "Software Engineering",
            }

    monkeypatch.setattr(
        "app.repositories.streaming_repository.StreamingRepository",
        SummaryRepository,
    )
    asyncio.run(
        AssignmentService._stream_published_assignment(
            {
                "assignment_id": 1,
                "course_id": 1,
                "title": "Assignment",
                "description": "Assignment content",
            },
            {"user_id": 1, "email": "teacher@example.edu", "role": "teacher"},
            object(),
        )
    )
    asyncio.run(
        QuizService._stream_published_quiz(
            {
                "quiz_id": 1,
                "course_id": 1,
                "title": "Quiz",
                "total_marks": 10,
                "duration_minutes": 10,
            },
            [],
            {"user_id": 1, "email": "teacher@example.edu", "role": "teacher"},
            object(),
        )
    )
    asyncio.run(
        PollService._stream_created_poll(
            {
                "poll_id": 1,
                "course_id": 1,
                "question": "Poll",
                "options": ["A", "B"],
            },
            {"user_id": 12, "email": "cr@example.edu", "role": "student"},
            None,
        )
    )

    InMemoryStore.course_representatives[1] = "cr@example.edu"
    monkeypatch.setattr(
        StreamingService,
        "_stream_course_event_with_summary",
        unavailable,
    )
    asyncio.run(
        StreamingService.broadcast_cr_notice(
            1,
            CRBroadcastRequest(title="CR update", message="Streaming failed."),
            {
                "user_id": 12,
                "email": "cr@example.edu",
                "full_name": "Class Representative",
                "role": "student",
            },
            session=None,
        )
    )


DISCORD_USER_ID = "123456789012345678"
DISCORD_CHAT_ID = "987654321098765432"


@pytest.fixture
def discord_api(monkeypatch):
    """The real Discord adapter talking to a fake Discord; set `reply` to change the answer."""
    api = SimpleNamespace(requests=[], reply=lambda request: httpx.Response(200, json={"id": DISCORD_CHAT_ID}))

    def handle(request):
        api.requests.append(request)
        return api.reply(request)

    @asynccontextmanager
    async def borrow():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            yield client

    monkeypatch.setattr(adapters_module.streaming_http, "borrow", borrow)
    monkeypatch.setattr(adapters_module.settings, "discord_bot_token", "test-bot-token")
    return api


def link_discord(user=None):
    return asyncio.run(
        StreamingService.create_discord_link(
            DiscordLinkRequest(user_id=DISCORD_USER_ID), user or student_user(), NotificationDispatcher()
        )
    )


def verify_discord(token, code, user=None):
    return asyncio.run(
        StreamingService.verify_discord_link(
            DiscordVerifyRequest(verification_token=token, code=code), user or student_user()
        )
    )


def test_discord_inbox_link_sends_a_code_and_saves_the_chat(discord_api):
    link = link_discord()
    opened, message = discord_api.requests
    assert opened.url.path == "/api/v10/users/@me/channels"
    assert json.loads(opened.content) == {"recipient_id": DISCORD_USER_ID}
    assert message.url.path == f"/api/v10/channels/{DISCORD_CHAT_ID}/messages"
    assert message.headers["Authorization"] == "Bot test-bot-token"
    code = json.loads(message.content)["content"].split("**")[1]
    assert code not in link.model_dump_json()

    saved = verify_discord(link.verification_token, f" {code.upper()} ")

    assert saved.is_enabled is True
    assert saved.masked_destination == "Personal messages"
    stored = streaming_service._MEMORY_USER_PLATFORMS[(11, "DISCORD")]
    assert decrypt_destination(stored["destination_id"]) == DISCORD_CHAT_ID


def test_discord_inbox_cannot_be_linked_without_proof(discord_api):
    link = link_discord()
    code = json.loads(discord_api.requests[1].content)["content"].split("**")[1]
    other_student = {**student_user(), "user_id": 12, "email": "cr@example.edu"}
    telegram_code, telegram_token = create_telegram_link_challenge(11)

    for attempt in (
        lambda: verify_discord(link.verification_token, "wrong"),
        lambda: verify_discord(link.verification_token, code, other_student),
        lambda: verify_discord(telegram_token, telegram_code[:20]),
        lambda: asyncio.run(
            StreamingService.upsert_platform(
                "DISCORD",
                PlatformUpsertRequest(destination_id=DISCORD_CHAT_ID, is_enabled=True),
                student_user(),
                session=None,
            )
        ),
    ):
        with pytest.raises(HTTPException) as error:
            attempt()
        assert error.value.status_code in (400, 403)
    assert not streaming_service._MEMORY_USER_PLATFORMS


def test_discord_inbox_link_explains_failures(discord_api, monkeypatch):
    discord_api.reply = lambda request: (
        httpx.Response(200, json={"id": DISCORD_CHAT_ID})
        if request.url.path.endswith("/channels")
        else httpx.Response(403, json={"code": 50007})
    )
    with pytest.raises(HTTPException) as error:
        link_discord()
    assert "cannot message you" in error.value.detail

    monkeypatch.setattr(adapters_module.settings, "discord_bot_token", None)
    with pytest.raises(HTTPException) as error:
        link_discord()
    assert "not set up" in error.value.detail


def link_discord_channel(channel=f"https://discord.com/channels/111111111111111111/{discord_destination()[1:]}"):
    return asyncio.run(
        StreamingService.create_discord_link(
            DiscordLinkRequest(channel=channel), student_user(), NotificationDispatcher()
        )
    )


def last_discord_code(api):
    return json.loads(api.requests[-1].content)["content"].split("**")[1]


def test_discord_server_and_inbox_are_both_kept(discord_api):
    channel = discord_destination()[1:]
    link = link_discord_channel()
    assert [r.url.path for r in discord_api.requests] == [f"/api/v10/channels/{channel}/messages"]
    saved = verify_discord(link.verification_token, last_discord_code(discord_api))
    assert saved.masked_destination == "Server channel"

    link = link_discord()
    saved = verify_discord(link.verification_token, last_discord_code(discord_api))
    assert saved.masked_destination == "Server channel + Personal messages"

    discord_api.requests.clear()
    asyncio.run(StreamingService.test_platform("DISCORD", student_user(), NotificationDispatcher()))
    assert {r.url.path for r in discord_api.requests} == {
        f"/api/v10/channels/{channel}/messages",
        f"/api/v10/channels/{DISCORD_CHAT_ID}/messages",
    }


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"user_id": DISCORD_USER_ID, "channel": DISCORD_CHAT_ID},
        {"channel": f"https://discord.com/channels/@me/{DISCORD_CHAT_ID}"},
        {"channel": f"https://evil.example/channels/{DISCORD_CHAT_ID}/{DISCORD_CHAT_ID}"},
        {"channel": f"{DISCORD_CHAT_ID}/../@me"},
    ],
)
def test_discord_link_rejects_bad_targets(body):
    with pytest.raises(ValidationError):
        DiscordLinkRequest(**body)


def test_discord_shared_channel_gets_each_alert_once(monkeypatch):
    saved = []

    async def persist(updates, *_):
        saved.extend(updates)

    class OneBlockedInbox(FakeDiscordAdapter):
        async def send(self, destination, payload):
            self.sent.append((destination, payload))
            return DeliveryResult(success=destination != "222222222222222222", retryable=False)

    monkeypatch.setattr(NotificationDispatcher, "_persist_statuses_bulk", staticmethod(persist))
    adapter = OneBlockedInbox()
    channel = discord_destination()
    old_webhook = "https://discord.com/api/webhooks/123456789012345678/abcdefghijklmnopqrstuvwxYZ_0123456789"
    asyncio.run(
        NotificationDispatcher(adapters={"DISCORD": adapter}, max_retries=0).dispatch_many(
            [
                DispatchTarget(1, "DISCORD", f"111111111111111111{channel}"),
                DispatchTarget(2, "DISCORD", f"222222222222222222{channel}"),
                DispatchTarget(3, "DISCORD", channel),
                DispatchTarget(4, "DISCORD", old_webhook),
            ],
            {"DISCORD": {"content": "Hi"}},
        )
    )

    assert sorted(destination for destination, _ in adapter.sent) == [
        "111111111111111111",
        "123456789012345678",
        "222222222222222222",
    ]
    assert {item["notification_id"]: item["status"] for item in saved} == {
        1: "SENT",
        2: "FAILED",
        3: "SENT",
        4: "FAILED",
    }


def test_discord_invite_link_uses_the_bots_own_id(discord_api):
    invite = asyncio.run(StreamingService.get_discord_invite(student_user(), NotificationDispatcher()))
    assert f"client_id={DISCORD_CHAT_ID}&scope=bot" in invite.invite_url
    assert "test-bot-token" not in invite.invite_url


def test_blocked_discord_inbox_does_not_stop_the_class(discord_api):
    discord_api.reply = lambda request: httpx.Response(403, json={"code": 50007})
    breaker = CircuitBreaker(failure_threshold=1)
    dispatcher = NotificationDispatcher(circuit_breaker=breaker, retry_delay_seconds=0, max_retries=0)
    target = DispatchTarget(None, "DISCORD", DISCORD_CHAT_ID)

    assert asyncio.run(dispatcher.dispatch_single(target, {"content": "Hi"})) is False
    assert breaker.status("DISCORD") == "CLOSED"


def test_discord_inbox_messages_are_not_all_sent_at_once(monkeypatch):
    active = peak = 0

    async def slow_post(self, url, headers, payload):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)
        active -= 1
        return DeliveryResult(success=True, status_code=200, retryable=False)

    async def send_class():
        adapter = adapters_module.DiscordBotAdapter()
        return await asyncio.gather(*(adapter.send(DISCORD_CHAT_ID, {"content": "Hi"}) for _ in range(60)))

    monkeypatch.setattr(adapters_module.settings, "discord_bot_token", "test-bot-token")
    monkeypatch.setattr(adapters_module.DiscordBotAdapter, "_post", slow_post)
    results = asyncio.run(send_class())
    assert len(results) == 60 and all(result.success for result in results)
    assert peak <= 5
