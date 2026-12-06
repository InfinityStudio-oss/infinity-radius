"""ISP customer-experience tables: the captive portal studio, access
points, and SMS communications.

Every table carries a NOT NULL tenant_id and has RLS enabled with no
policies (the API connects with the service role and scopes every query
by tenant itself — see app/repositories/base.py). Nothing here is ever
seeded: a tenant's portal, access points and messages exist only once
that tenant creates them.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class CaptivePortalConfig(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One row per tenant: the draft the studio edits, and the snapshot
    hotspot customers actually see.

    `draft_config` and `published_config` are validated documents (see
    app/schemas/captive_studio.py — PortalConfig), never free-form HTML.
    Publishing copies draft -> published and bumps `version`, so editing
    the draft never changes the live portal.
    """

    __tablename__ = "captive_portal_configs"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    draft_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    published_config: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # 0 until first publish; +1 on every publish.
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    draft_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    draft_updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )


class CaptivePortalLogo(UUIDPrimaryKeyMixin, Base):
    """A validated raster logo (PNG / JPEG / WebP only — never SVG, which
    can carry script). Stored in the database rather than a public bucket
    so the bytes served are exactly the bytes that were validated."""

    __tablename__ = "captive_portal_logos"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class AccessPoint(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A device serving WiFi clients — distinct from the MikroTik router
    that runs the hotspot and talks RADIUS.

    `status`, `last_seen_at`, `client_count` and `sync_state` are written
    ONLY by an authoritative source (a controller sync or the Network
    Agent). The API never lets a tenant set them, and a newly added access
    point starts `unknown` — a database row is not proof a device is on.
    """

    __tablename__ = "access_points"
    __table_args__ = (UniqueConstraint("tenant_id", "mac_address"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("locations.id", ondelete="SET NULL"), nullable=True
    )
    router_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("routers.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # mikrotik | tp_link_omada | other — see app/network_controllers/catalog.py
    vendor: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    # router_managed | controller_managed | standalone
    management_type: Mapped[str] = mapped_column(Text, nullable=False)
    mac_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    # online | offline | unknown — authoritative sources only
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="unknown")
    # Which source last wrote `status` (e.g. "network_agent", "omada").
    status_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    client_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # setup_required | pending | synced | error
    sync_state: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="setup_required"
    )
    # The controller's own id for this device, once a sync exists.
    external_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class SmsSettings(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A tenant's SMS preferences. Disabled by default, and every event is
    off until the tenant turns it on."""

    __tablename__ = "sms_settings"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # A sender ID the tenant has asked for. It is only USED once the
    # provider account has it registered — see app/services/sms.py.
    requested_sender_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_language: Mapped[str] = mapped_column(Text, nullable=False, server_default="sw")
    # event code -> bool. Absent means off.
    events: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )


class SmsTemplate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A tenant override of a built-in template for one event + language."""

    __tablename__ = "sms_templates"
    __table_args__ = (UniqueConstraint("tenant_id", "event", "language"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    event: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)


class SmsMessage(UUIDPrimaryKeyMixin, Base):
    """The delivery log. Deliberately stores NO message body and NO full
    recipient number — only a masked number, a keyed hash for support
    look-ups, and the delivery facts."""

    __tablename__ = "sms_messages"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    event: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    recipient_masked: Mapped[str] = mapped_column(Text, nullable=False)
    recipient_hash: Mapped[str] = mapped_column(Text, nullable=False)
    # queued | sent | delivered | failed | rejected | unknown | not_sent
    # (see app.integrations.sms.base.SmsStatus)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    provider_reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A short machine code, never a raw provider payload.
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    segments: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    gateway_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenant_sms_gateways.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The provider's own status name (e.g. NextSMS "REJECTED_DND"), for
    # support. Never a raw payload.
    provider_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    # Unique per tenant when set: the same event for the same source (e.g.
    # one payment) is never sent twice, however often it is triggered.
    idempotency_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_status_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The sender ID the message actually went out under (a gateway's
    # sender can change later).
    sender_id: Mapped[str | None] = mapped_column(Text, nullable=True)


class TenantSmsGateway(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A tenant's own SMS provider account. The credentials are one sealed
    Fernet blob bound to tenant + gateway + "sms:<provider>" (see
    app/services/sms_gateways.py); only masked hints sit beside it. No
    API response, log line or Super Admin view ever carries the blob or
    anything decrypted from it."""

    __tablename__ = "tenant_sms_gateways"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    sender_id: Mapped[str] = mapped_column(Text, nullable=False)
    # live | test
    environment: Mapped[str] = mapped_column(Text, nullable=False, server_default="live")
    # pending_test | active | disabled | failed
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending_test")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    credentials_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    credential_hints: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    credentials_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A short, secret-free description of the last failure.
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
