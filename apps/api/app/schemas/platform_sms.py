"""Super Admin platform SMS notification settings, templates and log.

No schema here carries a credential, a full phone number or a message
body: credentials are write-only (connect body) and come back as masked
hints; phone numbers come back masked ("+255 7** *** 101").
"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PlatformSmsSender(BaseModel):
    provider: str
    provider_name: str
    sender_id: str | None
    environment: str
    status: str  # not_configured | pending_test | active | failed
    credential_hints: dict[str, Any]
    last_verified_at: datetime | None
    last_test_at: datetime | None
    last_error: str | None
    webhook_url: str | None = None


class PlatformSmsEventRead(BaseModel):
    code: str
    audience: str  # platform_admin | tenant
    enabled: bool
    placeholders: list[str]
    recipients: list[UUID] = Field(default_factory=list)


class PlatformSmsAdminRead(BaseModel):
    profile_id: UUID
    name: str
    phone_masked: str | None
    has_valid_phone: bool
    is_me: bool


class PlatformSmsIndicators(BaseModel):
    pending_client_approvals: int
    pending_withdrawal_approvals: int
    sms_failures_7d: int


class PlatformSmsOverview(BaseModel):
    sms_kill_switch_on: bool  # SMS_ENABLED on this deployment
    credential_storage_available: bool
    enabled: bool
    default_language: str
    sender: PlatformSmsSender
    events: list[PlatformSmsEventRead]
    admins: list[PlatformSmsAdminRead]
    indicators: PlatformSmsIndicators


class PlatformSmsSettingsUpdate(BaseModel):
    enabled: bool
    default_language: Literal["en", "sw"] = "en"
    events: dict[str, bool] = Field(default_factory=dict)
    recipients: dict[str, list[UUID]] = Field(default_factory=dict)


class PlatformSmsSenderConnect(BaseModel):
    provider: Literal["swalasms"] = "swalasms"
    sender_id: str = Field(min_length=3, max_length=11)
    environment: Literal["live", "test"] = "live"
    # Blank = keep the stored value.
    api_key: str | None = Field(default=None, max_length=512)
    webhook_secret: str | None = Field(default=None, max_length=512)


class PlatformSmsTestRequest(BaseModel):
    # Blank = the acting Super Admin's own profile number.
    phone: str | None = Field(default=None, max_length=20)
    language: Literal["en", "sw"] = "en"


class PlatformSmsPhoneUpdate(BaseModel):
    phone: str = Field(min_length=9, max_length=20)


class PlatformSmsPhoneRead(BaseModel):
    phone_masked: str | None


class PlatformSmsTemplateRead(BaseModel):
    event: str
    audience: str
    language: str
    body: str
    is_default: bool
    placeholders: list[str]
    preview: str
    characters: int
    segments: int


class PlatformSmsTemplateSave(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class PlatformSmsTemplatePreviewRequest(BaseModel):
    event: str = Field(max_length=64)
    body: str = Field(min_length=1, max_length=2000)


class PlatformSmsTemplatePreview(BaseModel):
    preview: str
    characters: int
    segments: int


class PlatformSmsNotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    event: str
    audience: str
    status: str
    recipient_masked: str | None
    tenant_id: UUID | None
    tenant_name: str | None = None
    subject_type: str
    subject_id: UUID
    language: str
    provider: str | None
    sender_id: str | None
    provider_reference: str | None
    error_code: str | None
    attempts: int
    resend_count: int
    can_retry: bool = False
    created_at: datetime
    sent_at: datetime | None
    delivered_at: datetime | None


class PlatformSmsBalance(BaseModel):
    available: bool
    display: str | None
    error_code: str | None
