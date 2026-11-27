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


def get_payload_factory(platform_name: str) -> NotificationPayloadFactory:
    upper = platform_name.upper()
    if upper == "DISCORD":
        return DiscordPayloadFactory()
    raise ValueError(f"No payload factory registered for platform {upper}")
