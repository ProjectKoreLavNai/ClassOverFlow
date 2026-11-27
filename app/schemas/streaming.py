from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PlatformName = Literal["DISCORD", "TELEGRAM", "WHATSAPP", "MESSENGER", "EMAIL"]
SupportedActivePlatform = Literal["DISCORD"]


class PlatformUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination_id: str | None = Field(
        default=None,
        min_length=10,
        max_length=500,
        description="Platform destination (e.g. Discord Webhook URL). Omit to keep existing destination.",
    )
    is_enabled: bool = True


class PlatformStatusResponse(BaseModel):
    platform_name: PlatformName
    label: str
    supported: bool
    coming_soon: bool
    is_configured: bool
    is_enabled: bool
    masked_destination: str | None = None
    updated_at: datetime | None = None


class CourseStreamingPreferenceItem(BaseModel):
    platform_name: PlatformName
    label: str
    supported: bool
    coming_soon: bool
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
