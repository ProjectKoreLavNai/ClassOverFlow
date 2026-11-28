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
    WhatsAppCloudAdapter,
)
from app.services.streaming.circuit_breaker import CircuitBreaker  # noqa: E402
from app.services.streaming.payload_factory import (  # noqa: E402
    DiscordPayloadFactory,
    StreamingEvent,
    WhatsAppPayloadFactory,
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


def test_whatsapp_validation_encryption_masking_and_payload_factory():
    normalized = validate_platform_destination("WHATSAPP", " +880 1712-345678 ")
    assert normalized == "+8801712345678"

    encrypted = encrypt_destination(normalized)
    assert encrypted != normalized
    assert "8801712345678" not in encrypted
    assert decrypt_destination(encrypted) == normalized
    assert mask_destination("WHATSAPP", encrypted) == "+880••••5678"

    with pytest.raises(HTTPException) as exc:
        validate_platform_destination("WHATSAPP", "01712345678")
    assert exc.value.status_code == 422

    factory = WhatsAppPayloadFactory()
    ann_payload = factory.build_payload(
        StreamingEvent(
            course_id=1,
            course_code="CSE-3102",
            course_name="Software Engineering Lab",
            event_type="ANNOUNCEMENT",
            reference_id=11,
            title="Lab Quiz Tomorrow",
            content="Bring your laptop.",
            author_name="gojo.teacher@university.edu",
        )
    )
    assert ann_payload["messaging_product"] == "whatsapp"
    assert ann_payload["type"] == "text"
    assert "[CSE-3102] Lab Quiz Tomorrow" in ann_payload["text"]["body"]

    assign_payload = factory.build_payload(
        StreamingEvent(
            course_id=1,
            course_code="CSE-3102",
            course_name="Software Engineering Lab",
            event_type="ASSIGNMENT_PUBLISHED",
            reference_id=22,
            title="Design Patterns Report",
            content="Upload PDF.",
            author_name="gojo.teacher@university.edu",
            deadline=datetime(2026, 12, 5, 15, 30, tzinfo=timezone.utc),
            total_marks="30",
        )
    )
    assert "New Assignment Published" in assign_payload["text"]["body"]
    assert "Total Marks: 30" in assign_payload["text"]["body"]


def test_whatsapp_cloud_adapter_sends_and_handles_meta_errors(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_access_token", "meta-test-token")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "9988776655")
    monkeypatch.setattr(settings, "whatsapp_api_version", "v21.0")
    monkeypatch.setattr(settings, "whatsapp_template_name", None)

    captured = {}

    def handle_success(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = request.read().decode("utf-8")
        return httpx.Response(200, json={"messages": [{"id": "wamid.123"}]})

    original_async_client = httpx.AsyncClient

    class PatchedClient(original_async_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handle_success)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)

    adapter = WhatsAppCloudAdapter()
    payload = WhatsAppPayloadFactory().build_payload(
        StreamingEvent(
            course_id=1,
            course_code="CSE-3102",
            course_name="SE Lab",
            event_type="ANNOUNCEMENT",
            reference_id=1,
            title="Notice",
            content="Class at 10 AM",
            author_name="Prof",
        )
    )
    res = asyncio.run(adapter.send("+8801712345678", payload))
    assert res.success is True
    assert captured["url"] == "https://graph.facebook.com/v21.0/9988776655/messages"
    assert captured["auth"] == "Bearer meta-test-token"
    assert '"to":"8801712345678"' in captured["body"].replace(" ", "")

    class AllowlistErrorClient(original_async_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(
                lambda req: httpx.Response(
                    400,
                    json={"error": {"code": 131030, "message": "Recipient not in allowed list"}},
                )
            )
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", AllowlistErrorClient)
    err_res = asyncio.run(adapter.send("+8801712345678", payload))
    assert err_res.success is False
    assert err_res.retryable is False
    assert "allowlist" in (err_res.error or "").lower()


def test_whatsapp_otp_and_course_streaming_api_flow():
    class WhatsAppMockAdapter(MockNotificationAdapter):
        platform_name = "WHATSAPP"

    wa_adapter = WhatsAppMockAdapter()
    mock_dispatcher = NotificationDispatcher(
        adapters={"DISCORD": MockNotificationAdapter(), "WHATSAPP": wa_adapter},
        retry_delay_seconds=0.01,
    )
    app.dependency_overrides[get_notification_dispatcher] = lambda: mock_dispatcher

    try:
        client = TestClient(app)
        student_token = create_access_token("ayanokoji.student@university.edu", "student", user_id=3)
        headers = {"Authorization": f"Bearer {student_token}"}

        # 1. WhatsApp is active in catalog
        resp = client.get("/api/v1/streaming/platforms", headers=headers)
        assert resp.status_code == 200
        platforms = {p["platform_name"]: p for p in resp.json()["data"]}
        assert platforms["WHATSAPP"]["supported"] is True
        assert platforms["WHATSAPP"]["coming_soon"] is False

        # 2. Saving WhatsApp without OTP must fail
        resp = client.put(
            "/api/v1/streaming/platforms/WHATSAPP",
            json={"destination_id": "+8801712345678", "is_enabled": True},
            headers=headers,
        )
        assert resp.status_code == 422

        # 3. Request 6-digit OTP
        resp = client.post(
            "/api/v1/streaming/platforms/WHATSAPP/otp",
            json={"destination_id": "+8801712345678"},
            headers=headers,
        )
        assert resp.status_code == 200
        otp_data = resp.json()["data"]
        verification_token = otp_data["verification_token"]
        assert otp_data["masked_destination"] == "+880••••5678"
        assert len(wa_adapter.calls) == 1
        sent_body = wa_adapter.calls[0][1]["text"]["body"]
        # Extract 6-digit code sent to WhatsApp
        otp_code = [tok for tok in sent_body.split() if tok.isdigit() and len(tok) == 6][0]

        # 4. Wrong OTP rejected
        resp = client.put(
            "/api/v1/streaming/platforms/WHATSAPP",
            json={
                "destination_id": "+8801712345678",
                "is_enabled": True,
                "otp_code": "000000" if otp_code != "000000" else "999999",
                "verification_token": verification_token,
            },
            headers=headers,
        )
        assert resp.status_code == 400

        # 5. Correct OTP links & encrypts WhatsApp number
        resp = client.put(
            "/api/v1/streaming/platforms/WHATSAPP",
            json={
                "destination_id": "+8801712345678",
                "is_enabled": True,
                "otp_code": otp_code,
                "verification_token": verification_token,
            },
            headers=headers,
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["is_configured"] is True
        assert resp.json()["data"]["masked_destination"] == "+880••••5678"

        # 6. Enable WhatsApp for course 1
        resp = client.put(
            "/api/v1/courses/1/streaming-preferences",
            json={"platform_name": "WHATSAPP", "is_enabled": True},
            headers=headers,
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["is_enabled"] is True
        assert resp.json()["data"]["is_connected"] is True

        # 7. Test ping works
        resp = client.post("/api/v1/streaming/platforms/WHATSAPP/test", headers=headers)
        assert resp.status_code == 200
        assert resp.json()["data"]["delivered"] is True
        assert len(wa_adapter.calls) == 2
    finally:
        app.dependency_overrides.clear()
