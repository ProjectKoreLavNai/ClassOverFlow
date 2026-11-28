import asyncio
import os
from datetime import datetime, timezone

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

os.environ.setdefault("STORAGE_BACKEND", "memory")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-streaming-unit-tests-32bytes")

from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.core.security import create_access_token  # noqa: E402
from app.repositories.in_memory_store import InMemoryStore  # noqa: E402
from app.services.streaming.adapters import (  # noqa: E402
    DeliveryResult,
    NotificationAdapter,
    TelegramBotAdapter,
)
from app.services.streaming.circuit_breaker import CircuitBreaker  # noqa: E402
from app.services.streaming.payload_factory import (  # noqa: E402
    DiscordPayloadFactory,
    StreamingEvent,
    TelegramPayloadFactory,
)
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
        assert platforms["WHATSAPP"]["coming_soon"] is True
        assert platforms["MESSENGER"]["coming_soon"] is True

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


def test_telegram_validation_encryption_masking_and_payload_factory():
    cleaned = validate_platform_destination("TELEGRAM", " 987654321 ")
    assert cleaned == "987654321"

    encrypted = encrypt_destination(cleaned)
    assert encrypted != cleaned
    assert "987654321" not in encrypted
    assert decrypt_destination(encrypted) == cleaned
    assert mask_destination("TELEGRAM", encrypted) == "98••••321"

    with pytest.raises(HTTPException) as exc:
        validate_platform_destination("TELEGRAM", "@username_not_numeric")
    assert exc.value.status_code == 422

    factory = TelegramPayloadFactory()
    ann_payload = factory.build_payload(
        StreamingEvent(
            course_id=1,
            course_code="CSE-3102",
            course_name="Software Engineering & Design <Lab>",
            event_type="ANNOUNCEMENT",
            reference_id=12,
            title="Class <Moved> & Updated",
            content="Room 402 > Room 401.",
            author_name="gojo.teacher@university.edu",
        )
    )
    assert ann_payload["parse_mode"] == "HTML"
    assert "&lt;Moved&gt; &amp; Updated" in ann_payload["text"]
    assert "Room 402 &gt; Room 401." in ann_payload["text"]

    assign_payload = factory.build_payload(
        StreamingEvent(
            course_id=1,
            course_code="CSE-3102",
            course_name="Software Engineering Lab",
            event_type="ASSIGNMENT_PUBLISHED",
            reference_id=24,
            title="UML Lab",
            content="Submit diagram.",
            author_name="gojo.teacher@university.edu",
            deadline=datetime(2026, 12, 5, 15, 30, tzinfo=timezone.utc),
            total_marks="25",
        )
    )
    assert "New Assignment Published" in assign_payload["text"]
    assert "Total Marks:</b> 25" in assign_payload["text"]


def test_telegram_bot_adapter_http_calls(monkeypatch):
    monkeypatch.setattr(settings, "telegram_bot_token", "123456:TEST_TOKEN")
    monkeypatch.setattr(settings, "telegram_bot_username", None)

    def handle_request(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/getMe"):
            return httpx.Response(200, json={"ok": True, "result": {"username": "ClassOverFlowBot"}})
        if "/getUpdates" in url:
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": [
                        {
                            "update_id": 100,
                            "message": {"chat": {"id": 555666777}, "text": "/start cf_abc123"},
                        }
                    ],
                },
            )
        if url.endswith("/sendMessage"):
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
        return httpx.Response(404)

    original_async_client = httpx.AsyncClient

    class PatchedClient(original_async_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handle_request)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)

    adapter = TelegramBotAdapter()
    assert asyncio.run(adapter.get_bot_username()) == "ClassOverFlowBot"
    assert asyncio.run(adapter.find_chat_id_for_start_code("cf_abc123")) == "555666777"
    assert asyncio.run(adapter.find_chat_id_for_start_code("cf_other")) is None

    res = asyncio.run(adapter.send("555666777", {"text": "Hello", "parse_mode": "HTML"}))
    assert res.success is True


def test_telegram_link_verify_and_course_streaming_api_flow():
    class TelegramMockAdapter(MockNotificationAdapter):
        platform_name = "TELEGRAM"

        def __init__(self):
            super().__init__()
            self.start_codes: dict[str, str] = {}

        async def get_bot_username(self) -> str:
            return "ClassOverFlowBot"

        async def find_chat_id_for_start_code(self, link_code: str) -> str | None:
            return self.start_codes.get(link_code)

    tg_adapter = TelegramMockAdapter()
    mock_dispatcher = NotificationDispatcher(
        adapters={"DISCORD": MockNotificationAdapter(), "TELEGRAM": tg_adapter},
        retry_delay_seconds=0.01,
    )
    app.dependency_overrides[get_notification_dispatcher] = lambda: mock_dispatcher

    try:
        client = TestClient(app)
        student_token = create_access_token("ayanokoji.student@university.edu", "student", user_id=3)
        headers = {"Authorization": f"Bearer {student_token}"}

        # 1. Telegram is active in catalog
        resp = client.get("/api/v1/streaming/platforms", headers=headers)
        assert resp.status_code == 200
        platforms = {p["platform_name"]: p for p in resp.json()["data"]}
        assert platforms["TELEGRAM"]["supported"] is True
        assert platforms["TELEGRAM"]["coming_soon"] is False

        # 2. Create 1-click Telegram link
        resp = client.post("/api/v1/streaming/platforms/TELEGRAM/link", headers=headers)
        assert resp.status_code == 200
        link_data = resp.json()["data"]
        assert link_data["deep_link_url"] == f"https://t.me/ClassOverFlowBot?start={link_data['link_code']}"

        # 3. Verify before student presses Start returns 404
        resp = client.post(
            "/api/v1/streaming/platforms/TELEGRAM/verify",
            json={"verification_token": link_data["verification_token"]},
            headers=headers,
        )
        assert resp.status_code == 404

        # 4. Simulate student pressing Start in Telegram
        tg_adapter.start_codes[link_data["link_code"]] = "987654321"
        resp = client.post(
            "/api/v1/streaming/platforms/TELEGRAM/verify",
            json={"verification_token": link_data["verification_token"]},
            headers=headers,
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["is_configured"] is True
        assert resp.json()["data"]["masked_destination"] == "98••••321"
        assert len(tg_adapter.calls) == 1  # Welcome message sent

        # 5. Enable Telegram for course 1 and send test
        resp = client.put(
            "/api/v1/courses/1/streaming-preferences",
            json={"platform_name": "TELEGRAM", "is_enabled": True},
            headers=headers,
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["is_enabled"] is True

        resp = client.post("/api/v1/streaming/platforms/TELEGRAM/test", headers=headers)
        assert resp.status_code == 200
        assert resp.json()["data"]["delivered"] is True
        assert len(tg_adapter.calls) == 2
    finally:
        app.dependency_overrides.clear()
