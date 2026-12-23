from __future__ import annotations

import html
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone

from app.config import settings


@dataclass(frozen=True)
class StreamingEvent:
    course_id: int
    course_code: str
    course_name: str
    event_type: str  # "ANNOUNCEMENT" | "ASSIGNMENT_PUBLISHED" | "QUIZ_PUBLISHED" | "POLL_CREATED" | "DEADLINE_ALERT" | "SCHEDULE_UPDATE" | "TEST_PING"
    reference_id: int | None
    title: str
    content: str
    author_name: str
    triggered_by_user: int | None = None
    deadline: datetime | None = None
    total_marks: str | None = None
    duration_minutes: int | None = None
    question_count: int | None = None


class NotificationPayloadFactory(ABC):
    """Abstract Factory Pattern: builds platform-specific notification payloads."""

    @abstractmethod
    def build_payload(self, event: StreamingEvent) -> dict:
        """Create a ready-to-send payload dict for the target platform."""


class DiscordPayloadFactory(NotificationPayloadFactory):
    _CRIMSON_COLOR = 0x991B1B  # Library Crimson
    _ASSIGNMENT_COLOR = 0x1D4ED8
    _QUIZ_COLOR = 0x0F766E
    _POLL_COLOR = 0x6D28D9
    _DEADLINE_COLOR = 0xB45309
    _SCHEDULE_COLOR = 0x4338CA

    def build_payload(self, event: StreamingEvent) -> dict:
        is_assignment = event.event_type == "ASSIGNMENT_PUBLISHED"
        is_quiz = event.event_type == "QUIZ_PUBLISHED"
        is_poll = event.event_type == "POLL_CREATED"
        is_deadline = event.event_type == "DEADLINE_ALERT"
        is_schedule = event.event_type == "SCHEDULE_UPDATE"
        is_test = event.event_type == "TEST_PING"

        if is_test:
            header = "ClassOverFlow Connection Test"
            color = 0x15803D
        elif is_quiz:
            header = f"[{event.course_code}] New MCQ Quiz Classwork"
            color = self._QUIZ_COLOR
        elif is_poll:
            header = f"[{event.course_code}] New Class Poll"
            color = self._POLL_COLOR
        elif is_assignment:
            header = f"[{event.course_code}] New Assignment Published"
            color = self._ASSIGNMENT_COLOR
        elif is_deadline:
            header = f"[{event.course_code}] CR Notice · Deadline Reminder"
            color = self._DEADLINE_COLOR
        elif is_schedule:
            header = f"[{event.course_code}] CR Notice · Schedule Update"
            color = self._SCHEDULE_COLOR
        else:
            header = f"[{event.course_code}] New Announcement"
            color = self._CRIMSON_COLOR

        description = (event.content or "").strip()
        max_desc_len = 3500 if is_quiz else 1800
        if len(description) > max_desc_len:
            description = description[: max_desc_len - 3] + "..."

        fields = [
            {"name": "Course", "value": f"{event.course_code} — {event.course_name}", "inline": True},
            {"name": "Posted by", "value": event.author_name, "inline": True},
        ]
        if is_quiz and event.question_count is not None:
            fields.append({"name": "Questions", "value": str(event.question_count), "inline": True})
        if is_quiz and event.duration_minutes is not None:
            fields.append({"name": "Duration", "value": f"{event.duration_minutes} min", "inline": True})
        if (is_assignment or is_quiz or is_poll) and event.deadline is not None:
            deadline_utc = (
                event.deadline.replace(tzinfo=timezone.utc)
                if event.deadline.tzinfo is None
                else event.deadline.astimezone(timezone.utc)
            )
            fields.append(
                {
                    "name": "Closes" if is_poll else ("Available Until" if is_quiz else "Deadline"),
                    "value": deadline_utc.strftime("%b %d, %Y at %H:%M UTC"),
                    "inline": True,
                }
            )
        if (is_assignment or is_quiz) and event.total_marks:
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


class TelegramPayloadFactory(NotificationPayloadFactory):
    """Builds HTML-formatted Telegram Bot API sendMessage payloads."""

    def build_payload(self, event: StreamingEvent) -> dict:
        course_code = html.escape(event.course_code)
        course_name = html.escape(event.course_name)
        title = html.escape(event.title)
        author = html.escape(event.author_name)
        raw_content = (event.content or "").strip()

        if event.event_type == "TEST_PING":
            text = (
                f"✅ <b>{title}</b>\n\n"
                f"{html.escape(raw_content or 'You will now receive course alerts here.')}"
            )
        elif event.event_type == "QUIZ_PUBLISHED":
            lines = [
                f"📝 <b>[{course_code}] New MCQ Quiz Classwork</b>",
                f"<b>{title}</b>",
                f"<i>{course_name} • Posted by {author}</i>",
            ]
            meta_parts: list[str] = []
            if event.question_count is not None:
                meta_parts.append(f"{event.question_count} questions")
            if event.total_marks:
                meta_parts.append(f"{html.escape(str(event.total_marks))} marks")
            if event.duration_minutes is not None:
                meta_parts.append(f"{event.duration_minutes} min")
            if meta_parts:
                lines.append(" · ".join(meta_parts))
            if event.deadline is not None:
                deadline_utc = (
                    event.deadline.replace(tzinfo=timezone.utc)
                    if event.deadline.tzinfo is None
                    else event.deadline.astimezone(timezone.utc)
                )
                lines.append(f"⏰ <b>Available until:</b> {deadline_utc.strftime('%b %d, %Y at %H:%M UTC')}")
            header_text = "\n".join(lines)
            if raw_content:
                escaped_content = html.escape(raw_content)
                budget = max(0, 4096 - len(header_text) - 2)
                if len(escaped_content) > budget:
                    escaped_content = escaped_content[: max(0, budget - 3)] + "..."
                text = f"{header_text}\n\n{escaped_content}"
            else:
                text = header_text
        elif event.event_type == "ASSIGNMENT_PUBLISHED":
            lines = [
                f"📘 <b>[{course_code}] New Assignment Published</b>",
                f"<b>{title}</b>",
                f"<i>{course_name} • Posted by {author}</i>",
            ]
            if event.deadline is not None:
                deadline_utc = (
                    event.deadline.replace(tzinfo=timezone.utc)
                    if event.deadline.tzinfo is None
                    else event.deadline.astimezone(timezone.utc)
                )
                lines.append(f"⏰ <b>Deadline:</b> {deadline_utc.strftime('%b %d, %Y at %H:%M UTC')}")
            if event.total_marks:
                lines.append(f"📝 <b>Total Marks:</b> {html.escape(str(event.total_marks))}")
            if raw_content:
                clipped = raw_content[:1400] + ("..." if len(raw_content) > 1400 else "")
                lines.extend(["", html.escape(clipped)])
            text = "\n".join(lines)
        elif event.event_type == "POLL_CREATED":
            lines = [
                f"📊 <b>[{course_code}] New Class Poll</b>",
                f"<b>{title}</b>",
                f"<i>{course_name} • Created by {author}</i>",
            ]
            if event.deadline is not None:
                deadline_utc = (
                    event.deadline.replace(tzinfo=timezone.utc)
                    if event.deadline.tzinfo is None
                    else event.deadline.astimezone(timezone.utc)
                )
                lines.append(f"⏰ <b>Closes:</b> {deadline_utc.strftime('%b %d, %Y at %H:%M UTC')}")
            if raw_content:
                clipped = raw_content[:1800] + ("..." if len(raw_content) > 1800 else "")
                lines.extend(["", html.escape(clipped)])
            text = "\n".join(lines)
        elif event.event_type in ("DEADLINE_ALERT", "SCHEDULE_UPDATE"):
            badge = (
                "⏰ <b>[{code}] CR Notice · Deadline Reminder</b>"
                if event.event_type == "DEADLINE_ALERT"
                else "🗓️ <b>[{code}] CR Notice · Schedule Update</b>"
            ).format(code=course_code)
            clipped = raw_content[:1800] + ("..." if len(raw_content) > 1800 else "")
            text = (
                f"{badge}\n"
                f"<b>{title}</b>\n"
                f"<i>{course_name} • Broadcast by {author}</i>\n\n"
                f"{html.escape(clipped or 'No additional details.')}"
            )
        else:
            clipped = raw_content[:1800] + ("..." if len(raw_content) > 1800 else "")
            text = (
                f"📢 <b>[{course_code}] {title}</b>\n"
                f"<i>{course_name} • Posted by {author}</i>\n\n"
                f"{html.escape(clipped or 'No additional details.')}"
            )

        return {
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "text": text[:4096],
        }


class EmailPayloadFactory(NotificationPayloadFactory):
    """Builds the subject and HTML body for announcement and CR notice emails."""

    def build_payload(self, event: StreamingEvent) -> dict:
        content = (event.content or "").strip() or "No additional details."
        # Every student gets a copy in one provider request, so a huge text would break it for all.
        if len(content) > 10_000:
            content = content[:10_000] + "...\n\nRead the rest on the course page."
        content = html.escape(content)
        return {
            "subject": " ".join(f"[{event.course_code}] {event.title}".split()),
            "html": (
                f"<h2>{html.escape(event.title)}</h2>"
                f"<p>{html.escape(event.course_code)} – {html.escape(event.course_name)}<br>"
                f"Posted by {html.escape(event.author_name)}</p>"
                f'<p style="white-space:pre-wrap">{content}</p>'
                "<p><small>You turned on email alerts for this course. "
                "To stop them, untick Email under Stream alerts on the course page.</small></p>"
            ),
        }


class WhatsAppPayloadFactory(NotificationPayloadFactory):
    """Builds approved-template messages, the only kind WhatsApp allows outside a 24-hour chat.

    A custom template must have exactly two body variables: {{1}} course and {{2}} update.
    Meta's sample ``hello_world`` template has none, so it only proves that delivery works.
    """

    _LABELS = {
        "ASSIGNMENT_PUBLISHED": "New assignment",
        "QUIZ_PUBLISHED": "New quiz",
        "POLL_CREATED": "New poll",
        "DEADLINE_ALERT": "Deadline reminder",
        "SCHEDULE_UPDATE": "Schedule update",
        "TEST_PING": "Connection test",
    }

    @staticmethod
    def _variable(value: str, limit: int) -> str:
        # WhatsApp rejects variables that are empty or contain newlines, tabs or long space runs.
        cleaned = " ".join(value.split()) or "-"
        return cleaned if len(cleaned) <= limit else cleaned[: limit - 3] + "..."

    @staticmethod
    def _deadline(event: StreamingEvent) -> str:
        if event.deadline is None:
            return ""
        deadline_utc = (
            event.deadline.replace(tzinfo=timezone.utc)
            if event.deadline.tzinfo is None
            else event.deadline.astimezone(timezone.utc)
        )
        return deadline_utc.strftime("%b %d, %Y at %H:%M UTC")

    def _build_free_text(self, event: StreamingEvent) -> dict:
        label = self._LABELS.get(event.event_type, "New announcement")
        lines = [f"*[{event.course_code}] {label}*", event.title, f"Posted by {event.author_name}"]
        if event.deadline is not None:
            lines.append(f"Due: {self._deadline(event)}")
        content = (event.content or "").strip()
        if content and event.event_type != "QUIZ_PUBLISHED":
            lines += ["", content if len(content) <= 1800 else content[:1797] + "..."]
        return {
            "messaging_product": "whatsapp",
            "type": "text",
            "text": {"body": "\n".join(lines)[:4096]},
        }

    def build_payload(self, event: StreamingEvent) -> dict:
        if settings.whatsapp_free_text:
            return self._build_free_text(event)
        template: dict = {
            "name": settings.whatsapp_template_name,
            "language": {"code": settings.whatsapp_template_language},
        }
        if settings.whatsapp_template_name != "hello_world":
            update = f"{self._LABELS.get(event.event_type, 'New announcement')}: {event.title}"
            if event.deadline is not None:
                update += f" (due {self._deadline(event)})"
            if (event.content or "").strip() and event.event_type != "QUIZ_PUBLISHED":
                update += f" - {event.content}"
            template["components"] = [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": self._variable(event.course_code, 60)},
                        {"type": "text", "text": self._variable(update, 600)},
                    ],
                }
            ]
        return {"messaging_product": "whatsapp", "type": "template", "template": template}


def get_payload_factory(platform_name: str) -> NotificationPayloadFactory:
    upper = platform_name.upper()
    if upper == "DISCORD":
        return DiscordPayloadFactory()
    if upper == "TELEGRAM":
        return TelegramPayloadFactory()
    if upper == "EMAIL":
        return EmailPayloadFactory()
    if upper == "WHATSAPP":
        return WhatsAppPayloadFactory()
    raise ValueError(f"No payload factory registered for platform {upper}")
