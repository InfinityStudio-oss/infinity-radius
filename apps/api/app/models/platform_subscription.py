"""Infinity Billing's OWN SaaS billing: what a business pays to use the
platform. Never mixed with what a tenant collects from its customers
(app/models/finance.py `Transaction` rows of type COLLECTION/CAPTIVE_PORTAL,
the tenant wallet, tenant-owned gateways).

Platform-only tables (RLS on, no policies). See the d5e7f9a1b3c6 migration.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class PlatformSubscriptionPlan(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "platform_subscription_plans"

    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    duration_months: Mapped[int] = mapped_column(Integer, nullable=False)
    price_tzs: Mapped[str] = mapped_column(Numeric(14, 2), nullable=False)
    promotion_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    # Explicit "normal" (pre-discount) price. NULL: derived from the public
    # 1-month plan, as before. Never below price_tzs (CHECK).
    normal_price_tzs: Mapped[str | None] = mapped_column(Numeric(14, 2), nullable=True)
    # Archived plans are inactive for good and hidden by default. Plans are
    # never hard-deleted once bought (NO ACTION foreign keys from payments).
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set only for a custom plan negotiated for ONE tenant: only that tenant
    # can see or buy it. internal_note is Platform Admin only, never sent to
    # a tenant.
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True
    )
    internal_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )


class PlatformSubscriptionPlanVersion(UUIDPrimaryKeyMixin, Base):
    """One priced version of a plan and the window it applied to. Written
    once; only `effective_to` is set, once, when the next version starts
    (trigger-enforced). Payments point at the version they bought."""

    __tablename__ = "platform_subscription_plan_versions"

    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("platform_subscription_plans.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    duration_months: Mapped[int] = mapped_column(Integer, nullable=False)
    price_tzs: Mapped[str] = mapped_column(Numeric(14, 2), nullable=False)
    normal_price_tzs: Mapped[str | None] = mapped_column(Numeric(14, 2), nullable=True)
    promotion_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    changed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    change_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class PlatformSubscription(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One per tenant. Access is always evaluated from the timestamps
    (app/services/platform_subscriptions.evaluate); `status` is the last
    evaluated state, kept for reporting and transition auditing."""

    __tablename__ = "platform_subscriptions"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    plan_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    trial_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_period_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    current_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_payment_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Existing tenants (backfill) and tenants approved while billing was
    # off: never locked until a Platform Admin starts their trial.
    access_exempt: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    exempt_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # How the current entitlement came about: TRIAL | PAYMENT |
    # ADMIN_OVERRIDE | PROMOTION | LEGACY. An admin grant is never a payment.
    activation_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A plan change a Platform Admin scheduled for later (applied by the
    # scheduler at that time; a payment before then supersedes it).
    scheduled_plan_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    scheduled_plan_effective_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class PlatformSubscriptionPayment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One payment attempt. The money facts (status, provider reference,
    phone) live on the linked `transactions` row, which the shared Selcom
    provider owns; this row holds the plan snapshot and the activation."""

    __tablename__ = "platform_subscription_payments"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("platform_subscriptions.id", ondelete="CASCADE"),
        nullable=False,
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="NO ACTION"),
        nullable=False,
        unique=True,
    )
    plan_code: Mapped[str] = mapped_column(Text, nullable=False)
    plan_label: Mapped[str] = mapped_column(Text, nullable=False)
    duration_months: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_tzs: Mapped[str] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="TZS")
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_renewal: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    last_status_check_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("platform_subscription_plans.id", ondelete="NO ACTION"),
        nullable=True,
    )
    plan_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("platform_subscription_plan_versions.id", ondelete="NO ACTION"),
        nullable=True,
    )
    # Coverage end before this payment was applied ("subscription before").
    previous_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class PlatformSubscriptionNotice(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "platform_subscription_notices"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    dedupe_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="queued")
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    values: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PlatformSubscriptionAdjustment(UUIDPrimaryKeyMixin, Base):
    """A manual change a Platform Admin made to one tenant's subscription.
    Never a payment, never shown to the tenant with its reason. Immutable
    (trigger-enforced)."""

    __tablename__ = "platform_subscription_adjustments"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("platform_subscriptions.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    old_plan_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_plan_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    old_expiry: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    new_expiry: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    old_trial_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    new_trial_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    effective_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    tenant_notified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    request_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    client_ip: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
