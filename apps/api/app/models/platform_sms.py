"""Infinity Billing's OWN SMS sender and its notification outbox.

Tenant SMS (app/models/experience.py) always goes through the tenant's
own provider account. These tables are the platform's: the account
Infinity Billing uses to alert Platform Admins (new sign-ups, withdrawals
awaiting approval) and to tell a tenant about its own account and
withdrawals. No tenant can read or change them (RLS on, no policies; the
API exposes them to SUPER_ADMIN only).
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class PlatformSmsSettings(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """The single platform SMS configuration row (singleton). The
    credentials are one sealed Fernet blob (app/services/platform_sms.py);
    no API response, log line or audit entry carries it or anything
    decrypted from it — only masked hints."""

    __tablename__ = "platform_sms_settings"

    singleton: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    provider: Mapped[str] = mapped_column(Text, nullable=False, server_default="swalasms")
    sender_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # live | test (SwalaSMS: decided by the key prefix, checked on connect)
    environment: Mapped[str] = mapped_column(Text, nullable=False, server_default="live")
    # not_configured | pending_test | active | failed
    gateway_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="not_configured"
    )
    credentials_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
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
    # A short, secret-free code describing the last failure.
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # event code -> bool. Absent = the event's platform default.
    events: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    # admin event code -> [profile id, ...]. Only SUPER_ADMIN profiles with a
    # valid phone are accepted (checked on save AND again at send time).
    recipients: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    # event code -> {"en": body, "sw": body}: Super Admin overrides of the
    # built-in templates, validated against the event's placeholder list.
    templates: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    default_language: Mapped[str] = mapped_column(Text, nullable=False, server_default="en")
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )


class PlatformSmsNotification(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One SMS for one recipient about one business event — the outbox row
    AND the delivery log. Written inside the business transaction (so it
    exists exactly when the business change committed), delivered after
    commit by the worker. Stores no full phone number and no message body:
    the number is read from the recipient's profile at send time."""

    __tablename__ = "platform_sms_notifications"

    event: Mapped[str] = mapped_column(Text, nullable=False)
    # UNIQUE: e.g. "withdrawal_approval_required:<id>:v1:<profile id>".
    dedupe_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    # platform_admin | tenant
    audience: Mapped[str] = mapped_column(Text, nullable=False)
    recipient_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True
    )
    # tenant | withdrawal — what the SMS is about (linked in the log).
    subject_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    # The template's placeholder values (business name, amount, reference).
    values: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    recipient_masked: Mapped[str | None] = mapped_column(Text, nullable=True)
    # queued | sent | delivered | failed | rejected | unknown | not_sent
    status: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    sender_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    segments: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # Manual "Retry SMS" count; part of the provider Idempotency-Key, so a
    # deliberate resend is a new message while worker retries never are.
    resend_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
