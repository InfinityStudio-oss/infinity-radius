"""SMS module shapes. No response here ever carries a provider credential,
a full recipient number in the delivery log, or a raw provider payload."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Language = Literal["en", "sw"]


class SmsProviderRead(BaseModel):
    # disabled | not_configured | coming_soon | ready
    state: str
    provider_code: str | None
    provider_name: str | None
    # The sender ID registered on the platform's provider account.
    sender_id: str | None


class SmsEventRead(BaseModel):
    code: str
    trigger: str
    recipient: str
    placeholders: list[str]
    enabled: bool


class SmsUsage(BaseModel):
    month_start: datetime
    sent: int
    delivered: int
    failed: int
    not_sent: int
    segments: int


class SmsSettingsRead(BaseModel):
    enabled: bool
    requested_sender_id: str | None
    default_language: Language


class SmsOverview(BaseModel):
    provider: SmsProviderRead
    settings: SmsSettingsRead
    events: list[SmsEventRead]
    usage: SmsUsage
    can_manage: bool


class SmsSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    requested_sender_id: str | None = Field(default=None, max_length=11)
    default_language: Language = "sw"
    # Only known event codes are accepted; see app/services/sms_templates.py.
    events: dict[str, bool] = Field(default_factory=dict)


class SmsTemplateRead(BaseModel):
    event: str
    language: Language
    body: str
    is_default: bool
    placeholders: list[str]
    preview: str
    segments: int


class SmsTemplateUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=1000)


class SmsTemplatePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: str
    body: str = Field(min_length=1, max_length=1000)


class SmsTemplatePreview(BaseModel):
    preview: str
    segments: int


class SmsSendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: Literal["network_notice", "support_update"]
    language: Language
    message: str = Field(min_length=1, max_length=300)
    recipients: list[str] = Field(min_length=1, max_length=50)


class SmsSendResult(BaseModel):
    queued: int
    sent: int
    failed: int


class SmsMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    event: str
    language: str
    recipient_masked: str
    status: str
    provider: str
    provider_reference: str | None
    error_code: str | None
    segments: int
    sent_at: datetime | None
    delivered_at: datetime | None
    created_at: datetime
