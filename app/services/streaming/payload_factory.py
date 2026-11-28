from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class StreamingEvent:
    course_id: int
    course_code: str
    course_name: str
    event_type: str  # "ANNOUNCEMENT" | "ASSIGNMENT_PUBLISHED" | "TEST_PING"
    reference_id: int | None
    title: str
    content: str
    author_name: str
    triggered_by_user: int | None = None
    deadline: datetime | None = None
    total_marks: str | None = None


class NotificationPayloadFactory(ABC):
    """Abstract Factory Pattern: builds platform-specific notification payloads."""

    @abstractmethod
    def build_payload(self, event: StreamingEvent) -> dict:
        """Create a ready-to-send payload dict for the target platform."""


class DiscordPayloadFactory(NotificationPayloadFactory):
    _CRIMSON_COLOR = 0x991B1B  # Library Crimson
    _ASSIGNMENT_COLOR = 0x1D4ED8

    def build_payload(self, event: StreamingEvent) -> dict:
        is_assignment = event.event_type == "ASSIGNMENT_PUBLISHED"
        is_test = event.event_type == "TEST_PING"

        if is_test:
            header = "ClassOverFlow Connection Test"
            color = 0x15803D
        elif is_assignment:
            header = f"[{event.course_code}] New Assignment Published"
            color = self._ASSIGNMENT_COLOR
        else:
            header = f"[{event.course_code}] New Announcement"
            color = self._CRIMSON_COLOR

        description = (event.content or "").strip()
        if len(description) > 1800:
            description = description[:1797] + "..."

        fields = [
            {"name": "Course", "value": f"{event.course_code} — {event.course_name}", "inline": True},
            {"name": "Posted by", "value": event.author_name, "inline": True},
        ]
        if is_assignment and event.deadline is not None:
            deadline_utc = (
                event.deadline.replace(tzinfo=timezone.utc)
                if event.deadline.tzinfo is None
                else event.deadline.astimezone(timezone.utc)
            )
            fields.append(
                {
                    "name": "Deadline",
                    "value": deadline_utc.strftime("%b %d, %Y at %H:%M UTC"),
                    "inline": True,
                }
            )
        if is_assignment and event.total_marks:
            fields.append({"name": "Total Marks", "value": str(event.total_marks), "inline": True})

        return {
            "username": "ClassOverFlow",
            "embeds": [
                {
                    "author": {"name": header},
                    "title": event.title[:256],
                    "description": description or "_No additional details._",
                    "color": color,
                    "fields": fields,
                    "footer": {"text": "ClassOverFlow • Centralized Classroom Streaming"},
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            ],
        }


class WhatsAppPayloadFactory(NotificationPayloadFactory):
    """Builds Meta WhatsApp Cloud API message payloads (text or template)."""

    def build_payload(self, event: StreamingEvent) -> dict:
        if event.event_type == "OTP_VERIFICATION":
            body = (
                f"*ClassOverFlow Verification Code:* {event.content}\n"
                "Enter this 6-digit code in your Profile to link WhatsApp streaming.\n"
                "_This code expires in 10 minutes._"
            )
        elif event.event_type == "TEST_PING":
            body = (
                "✅ *ClassOverFlow WhatsApp Streaming Connected!*\n"
                f"{event.content}"
            )
        elif event.event_type == "ASSIGNMENT_PUBLISHED":
            lines = [
                f"📘 *[{event.course_code}] New Assignment Published*",
                f"*{event.title}*",
                f"Course: {event.course_name}",
                f"Posted by: {event.author_name}",
            ]
            if event.deadline is not None:
                deadline_utc = (
                    event.deadline.replace(tzinfo=timezone.utc)
                    if event.deadline.tzinfo is None
                    else event.deadline.astimezone(timezone.utc)
                )
                lines.append(f"Deadline: {deadline_utc.strftime('%b %d, %Y at %H:%M UTC')}")
            if event.total_marks:
                lines.append(f"Total Marks: {event.total_marks}")
            details = (event.content or "").strip()
            if details:
                lines.append("")
                lines.append(details[:1200] + ("..." if len(details) > 1200 else ""))
            body = "\n".join(lines)
        else:
            details = (event.content or "").strip()
            if len(details) > 1400:
                details = details[:1397] + "..."
            body = (
                f"📢 *[{event.course_code}] {event.title}*\n"
                f"_{event.course_name} • {event.author_name}_\n\n"
                f"{details or 'No additional details.'}"
            )

        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "type": "text",
            "text": {
                "preview_url": False,
                "body": body[:4096],
            },
        }


def get_payload_factory(platform_name: str) -> NotificationPayloadFactory:
    upper = platform_name.upper()
    if upper == "DISCORD":
        return DiscordPayloadFactory()
    if upper == "WHATSAPP":
        return WhatsAppPayloadFactory()
    raise ValueError(f"No payload factory registered for platform {upper}")
