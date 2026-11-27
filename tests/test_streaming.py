import asyncio
import os
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

os.environ.setdefault("STORAGE_BACKEND", "memory")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-streaming-unit-tests-32bytes")

from app.main import app  # noqa: E402
from app.core.security import create_access_token  # noqa: E402
from app.repositories.in_memory_store import InMemoryStore  # noqa: E402
from app.services.streaming.adapters import DeliveryResult, NotificationAdapter  # noqa: E402
from app.services.streaming.circuit_breaker import CircuitBreaker  # noqa: E402
from app.services.streaming.payload_factory import DiscordPayloadFactory, StreamingEvent  # noqa: E402
from app.services.streaming.security import (  # noqa: E402
    decrypt_destination,
    encrypt_destination,
    mask_destination,
    validate_platform_destination,
)
from app.services.streaming.service import (  # noqa: E402
    DispatchTarget,
    NotificationDispatcher,
    _MEMORY_COURSE_PREFS,
    _MEMORY_USER_PLATFORMS,
    get_notification_dispatcher,
)

SAMPLE_WEBHOOK = (
    "https://discord.com/api/webhooks/123456789012345678/"
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
)


class MockNotificationAdapter(NotificationAdapter):
    platform_name = "DISCORD"

    def __init__(self, fail_times: int = 0):
        self.fail_times = fail_times
        self.calls: list[tuple[str, dict]] = []

    async def send(self, destination: str, payload: dict) -> DeliveryResult:
        self.calls.append((destination, payload))
        if len(self.calls) <= self.fail_times:
            return DeliveryResult(success=False, status_code=503, error="Simulated outage", retryable=True)
        return DeliveryResult(success=True, status_code=204, retryable=False)


def setup_function():
    InMemoryStore.reset()
    InMemoryStore.seed_defaults()
    _MEMORY_USER_PLATFORMS.clear()
    _MEMORY_COURSE_PREFS.clear()


def test_webhook_validation_encryption_and_masking():
    validated = validate_platform_destination("DISCORD", f"  {SAMPLE_WEBHOOK}  ")
    assert validated == SAMPLE_WEBHOOK

    encrypted = encrypt_destination(validated)
    assert encrypted != validated
    assert "discord.com" not in encrypted
    assert decrypt_destination(encrypted) == validated

    masked = mask_destination("DISCORD", encrypted)
    assert "123456789012345678" in masked
    assert "••••6789" in masked
    assert "abcdefghijklmnopqrstuvwxyz" not in masked

    with pytest.raises(HTTPException) as exc:
        validate_platform_destination("DISCORD", "https://evil.example.com/steal")
    assert exc.value.status_code == 422


def test_discord_payload_factory_builds_announcement_and_assignment_embeds():
    factory = DiscordPayloadFactory()
    ann_payload = factory.build_payload(
        StreamingEvent(
            course_id=1,
            course_code="CSE-3102",
            course_name="Software Engineering Lab",
            event_type="ANNOUNCEMENT",
            reference_id=10,
            title="Room changed",
            content="Class moved to Room 402.",
            author_name="gojo.teacher@university.edu",
        )
    )
    assert ann_payload["embeds"][0]["title"] == "Room changed"
    assert "New Announcement" in ann_payload["embeds"][0]["author"]["name"]

    assign_payload = factory.build_payload(
        StreamingEvent(
            course_id=1,
            course_code="CSE-3102",
            course_name="Software Engineering Lab",
            event_type="ASSIGNMENT_PUBLISHED",
            reference_id=20,
            title="SRS Draft",
            content="Submit PDF before deadline.",
            author_name="gojo.teacher@university.edu",
            deadline=datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc),
            total_marks="20",
        )
    )
    assert "New Assignment Published" in assign_payload["embeds"][0]["author"]["name"]
    field_names = {f["name"] for f in assign_payload["embeds"][0]["fields"]}
    assert {"Course", "Posted by", "Deadline", "Total Marks"}.issubset(field_names)


def test_circuit_breaker_and_retry_recovery():
    breaker = CircuitBreaker(failure_threshold=3, cooldown_seconds=30.0)
    assert breaker.allow_request("DISCORD") is True
    breaker.record_failure("DISCORD")
    breaker.record_failure("DISCORD")
    assert breaker.status("DISCORD") == "CLOSED"
    breaker.record_failure("DISCORD")
    assert breaker.status("DISCORD") == "OPEN"
    assert breaker.allow_request("DISCORD") is False

    adapter = MockNotificationAdapter(fail_times=2)
    dispatcher = NotificationDispatcher(
        adapters={"DISCORD": adapter},
        circuit_breaker=CircuitBreaker(failure_threshold=5, cooldown_seconds=1.0),
        retry_delay_seconds=0.01,
        max_retries=3,
    )
    ok = asyncio.run(
        dispatcher.dispatch_single(
            DispatchTarget(notification_id=None, platform_name="DISCORD", destination_url=SAMPLE_WEBHOOK),
            {"content": "hello"},
        )
    )
    assert ok is True
    assert len(adapter.calls) == 3


def test_streaming_api_flow_with_mock_adapter():
    mock_adapter = MockNotificationAdapter()
    mock_dispatcher = NotificationDispatcher(
        adapters={"DISCORD": mock_adapter},
        retry_delay_seconds=0.01,
    )
    app.dependency_overrides[get_notification_dispatcher] = lambda: mock_dispatcher

    try:
        client = TestClient(app)
        student_token = create_access_token("ayanokoji.student@university.edu", "student", user_id=3)
        headers = {"Authorization": f"Bearer {student_token}"}

        # 1. List platforms
        resp = client.get("/api/v1/streaming/platforms", headers=headers)
        assert resp.status_code == 200
        platforms = {p["platform_name"]: p for p in resp.json()["data"]}
        assert platforms["DISCORD"]["supported"] is True
        assert platforms["TELEGRAM"]["coming_soon"] is True

        # 2. Save Discord webhook
        resp = client.put(
            "/api/v1/streaming/platforms/DISCORD",
            json={"destination_id": SAMPLE_WEBHOOK, "is_enabled": True},
            headers=headers,
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["is_configured"] is True
        assert "••••" in resp.json()["data"]["masked_destination"]

        # 3. Test ping
        resp = client.post("/api/v1/streaming/platforms/DISCORD/test", headers=headers)
        assert resp.status_code == 200
        assert resp.json()["data"]["delivered"] is True
        assert len(mock_adapter.calls) == 1

        # 4. Enable Discord for course 1
        resp = client.put(
            "/api/v1/courses/1/streaming-preferences",
            json={"platform_name": "DISCORD", "is_enabled": True},
            headers=headers,
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["is_enabled"] is True

        # 5. Verify course preferences reflect enabled state
        resp = client.get("/api/v1/courses/1/streaming-preferences", headers=headers)
        assert resp.status_code == 200
        course_prefs = {p["platform_name"]: p for p in resp.json()["data"]}
        assert course_prefs["DISCORD"]["is_enabled"] is True
        assert course_prefs["DISCORD"]["is_connected"] is True
    finally:
        app.dependency_overrides.clear()
