"""SMS module shapes. No response here ever carries a provider credential,
a full recipient number in the delivery log, or a raw provider payload."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.text import Line

Language = Literal["en", "sw"]


class SmsProviderRead(BaseModel):
    # disabled (platform switch off) | not_configured (no default gateway)
    # | pending_test (default gateway not yet proven) | ready
    state: str
    provider_code: str | None
    provider_name: str | None
    # The tenant's own sender ID on its default gateway.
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

    event: Line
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
    # Staff confirm these people agreed to receive SMS from the business
    # (SwalaSMS and other providers require recipient consent).
    consent_confirmed: bool = False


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
    # The provider's own status name (e.g. "REJECTED_DND"), for support.
    provider_status: str | None = None
    attempts: int = 1
    last_status_at: datetime | None = None
    sender_id: str | None = None


# --- tenant SMS gateways ------------------------------------------------------


class SmsCredentialFieldRead(BaseModel):
    key: str
    secret: bool
    required: bool


class SmsProviderCatalogItem(BaseModel):
    code: str
    name: str
    # available | beta | coming_soon
    availability: str
    website: str | None
    docs_url: str | None
    note: str
    country: str | None = None
    capabilities: list[str] = []
    connectable: bool
    supports_test_environment: bool
    supports_delivery_webhook: bool
    credential_fields: list[SmsCredentialFieldRead]


class SmsGatewayStats(BaseModel):
    sent_30d: int
    delivered_30d: int
    failed_30d: int
    last_message_at: datetime | None


class SmsGatewayRead(BaseModel):
    """Never carries credentials: only which fields are set, masked."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    provider: str
    display_name: str
    sender_id: str
    environment: str
    status: str
    is_default: bool
    credential_hints: dict[str, str | None]
    credentials_updated_at: datetime | None
    last_verified_at: datetime | None
    last_test_at: datetime | None
    last_error: str | None
    created_at: datetime
    # Where the provider should POST delivery reports (if it supports them).
    webhook_url: str | None = None
    # Last 30 days through this gateway; counts only, never content.
    stats: SmsGatewayStats | None = None


class SmsGatewaySenderChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sender_id: str = Field(min_length=3, max_length=11)


class SmsGatewayConnect(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=2, max_length=40, pattern="^[a-z0-9_]+$")
    display_name: str | None = Field(default=None, max_length=60)
    sender_id: str = Field(min_length=3, max_length=11)
    environment: Literal["live", "test"] = "live"
    credentials: dict[str, str] = Field(default_factory=dict, max_length=8)


class SmsGatewayCredentialsReplace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credentials: dict[str, str] = Field(default_factory=dict, max_length=8)
    sender_id: str | None = Field(default=None, min_length=3, max_length=11)


class SmsGatewayTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone: str = Field(min_length=9, max_length=20)
    language: Language = "en"


class SmsGatewayTestResult(BaseModel):
    gateway: SmsGatewayRead
    message: SmsMessageRead


class SmsBalanceRead(BaseModel):
    available: bool
    display: str | None
    error_code: str | None


class SmsGatewaysOverview(BaseModel):
    catalog: list[SmsProviderCatalogItem]
    gateways: list[SmsGatewayRead]
    credential_storage_available: bool
    sms_enabled: bool
    can_manage: bool


class AdminTenantSmsRow(BaseModel):
    """Super Admin view: health and volume only, never credentials."""

    tenant_id: UUID
    tenant_name: str
    provider: str | None
    gateway_status: str | None
    sender_id: str | None
    last_verified_at: datetime | None
    last_error: str | None
    gateways: int
    sent_30d: int
    delivered_30d: int
    failed_30d: int
    not_sent_30d: int
