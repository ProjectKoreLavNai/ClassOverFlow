from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PlatformName = Literal["DISCORD", "TELEGRAM", "WHATSAPP", "MESSENGER", "EMAIL"]
SupportedActivePlatform = Literal["DISCORD", "WHATSAPP"]


class PlatformUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=500,
        description="Platform destination (Discord Webhook URL or E.164 WhatsApp number). Omit to keep existing.",
    )
    is_enabled: bool = True
    otp_code: str | None = Field(
        default=None,
        min_length=6,
        max_length=6,
        description="6-digit OTP code required when linking or changing a WhatsApp number.",
    )
    verification_token: str | None = Field(
        default=None,
        description="Signed verification token returned by the WhatsApp OTP request endpoint.",
    )


class WhatsAppOtpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination_id: str = Field(
        min_length=8,
        max_length=30,
        description="WhatsApp phone number in international E.164 format (e.g. +8801712345678).",
    )


class WhatsAppOtpResponse(BaseModel):
    platform_name: Literal["WHATSAPP"] = "WHATSAPP"
    masked_destination: str
    verification_token: str
    expires_in_seconds: int
    detail: str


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
