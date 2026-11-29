"""Tenant-owned payment gateways and each tenant's collection-gateway choice.

See app/payment_gateways/ for the adapter framework and credential
encryption, and migration e5a1c2d9f804 for the constraints. Neither table
is exposed to Supabase clients (RLS on, no policies): only the API reads
them, and only through tenant-scoped repositories.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class TenantPaymentGateway(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tenant_payment_gateways"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "provider",
            "environment",
            name="uq_tenant_payment_gateways_tenant_provider_env",
        ),
        # Lets preferences reference (id, tenant_id) — same-tenant FK.
        UniqueConstraint("id", "tenant_id", name="uq_tenant_payment_gateways_id_tenant"),
        Index("ix_tenant_payment_gateways_tenant_id", "tenant_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    # Registry key — app/payment_gateways/registry.py
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    # sandbox | production — GatewayEnvironment
    environment: Mapped[str] = mapped_column(Text, nullable=False)
    # unverified | connected | invalid_credentials | provider_unavailable |
    # configuration_incomplete — the result of the last verification.
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="unverified")
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    # One Fernet token (app/payment_gateways/credentials.py). NEVER serialized.
    encrypted_credentials: Mapped[str] = mapped_column(Text, nullable=False)
    # field key -> masked hint ("••••7Y3K"); full value only for non-secret fields.
    credential_hints: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    # Random, unguessable id used in this gateway's webhook URL instead of
    # any internal UUID.
    public_reference: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_webhook_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    credentials_rotated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )


class TenantPaymentPreference(TimestampMixin, Base):
    """One row per tenant, written only when the tenant makes an explicit
    choice. No row = the tenant has never chosen, which keeps today's
    behaviour (customer payments through the Infinity Billing Gateway)."""

    __tablename__ = "tenant_payment_preferences"
    __table_args__ = (
        # The default gateway must belong to the same tenant — enforced by
        # the database, not just the service.
        ForeignKeyConstraint(
            ["default_gateway_id", "tenant_id"],
            ["tenant_payment_gateways.id", "tenant_payment_gateways.tenant_id"],
            name="fk_tenant_payment_preferences_gateway_same_tenant",
        ),
        Index("ix_tenant_payment_preferences_default_gateway_id", "default_gateway_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # infinity_billing | tenant_gateway
    collection_gateway: Mapped[str] = mapped_column(Text, nullable=False)
    default_gateway_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
