from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PlatformName = Literal["DISCORD", "TELEGRAM", "WHATSAPP", "EMAIL"]
SupportedActivePlatform = Literal["DISCORD", "TELEGRAM"]
CRNoticeType = Literal["DEADLINE_ALERT", "SCHEDULE_UPDATE"]


class PlatformUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination_id: str | None = Field(
        default=None,
        min_length=5,
        max_length=500,
        description="Platform destination (for example a Telegram Chat ID). Omit to keep existing.",
    )
    is_enabled: bool = True


class DiscordLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str | None = Field(default=None, pattern=r"^[0-9]{15,25}$")
    channel: str | None = Field(default=None, max_length=200, description="Channel link or channel ID")

    @field_validator("channel")
    @classmethod
    def channel_id_only(cls, value: str | None) -> str | None:
        if value is None:
            return None
        match = re.fullmatch(
            r"(?:https://(?:ptb\.|canary\.)?discord\.com/channels/[0-9]{15,25}/)?([0-9]{15,25})/?",
            value.strip(),
        )
        if match is None:
            raise ValueError("Paste the link of a Discord server channel")
        return match[1]

    @model_validator(mode="after")
    def exactly_one_target(self) -> "DiscordLinkRequest":
        if (self.user_id is None) == (self.channel is None):
            raise ValueError("Send either user_id or channel")
        return self


class DiscordInviteResponse(BaseModel):
    invite_url: str


class DiscordLinkResponse(BaseModel):
    platform_name: Literal["DISCORD"] = "DISCORD"
    verification_token: str
    expires_in_seconds: int
    detail: str


class DiscordVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verification_token: str = Field(..., min_length=10, max_length=4096)
    code: str = Field(..., min_length=1, max_length=20)


class TelegramLinkResponse(BaseModel):
    platform_name: Literal["TELEGRAM"] = "TELEGRAM"
    bot_username: str
    deep_link_url: str
    link_code: str
    verification_token: str
    expires_in_seconds: int
    detail: str


class TelegramVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verification_token: str = Field(..., min_length=10, max_length=4096)


class WhatsAppLinkResponse(BaseModel):
    platform_name: Literal["WHATSAPP"] = "WHATSAPP"
    deep_link_url: str
    verification_token: str
    expires_in_seconds: int
    detail: str


class WhatsAppVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verification_token: str = Field(..., min_length=10)


class PlatformStatusResponse(BaseModel):
    platform_name: PlatformName
    label: str
    supported: bool
    is_configured: bool
    is_enabled: bool
    masked_destination: str | None = None
    updated_at: datetime | None = None


class CourseStreamingPreferenceItem(BaseModel):
    platform_name: PlatformName
    label: str
    supported: bool
    is_connected: bool
    is_enabled: bool


class CourseStreamingPreferenceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform_name: PlatformName
    is_enabled: bool


class PlatformTestResponse(BaseModel):
    platform_name: PlatformName
    delivered: bool
    detail: str


class CRBroadcastRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="CR Notice", min_length=1, max_length=200)
    message: str = Field(..., min_length=1, max_length=2000)
    notice_type: CRNoticeType = "DEADLINE_ALERT"

    @field_validator("title", "message")
    @classmethod
    def strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value cannot be blank")
        return cleaned


class CRBroadcastResponse(BaseModel):
    course_id: int
    course_code: str
    notice_type: CRNoticeType
    announcement_id: int | None = None
    queued_targets: int
    platforms: list[str]
    detail: str
