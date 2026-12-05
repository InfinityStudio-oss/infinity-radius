"""Tenant SMS gateways, SMS delivery-log columns, PPPoE accounts

Revision ID: d9f3b2a7c4e1
Revises: c8e2a4f6b1d3
Create Date: 2026-12-05 12:00:00.000000

ADDITIVE ONLY. Two new, empty tables and five new NULLABLE (or
defaulted) columns on sms_messages. No existing column is changed or
dropped, so code already in production keeps working if this runs ahead
of the deploy that uses it.

tenant_sms_gateways  one row per tenant SMS provider connection. The
                     provider credentials are ONE sealed Fernet blob
                     (app/payment_gateways/credentials.py, bound to
                     tenant + gateway + "sms:<provider>"); only masked
                     hints are stored beside it.
pppoe_accounts       PPPoE subscribers. The password is stored encrypted
                     (app.core.crypto) so FreeRADIUS can be re-synced; it
                     is shown to staff only once, on create or reset.
                     Usernames are GLOBALLY unique, because FreeRADIUS's
                     radcheck has no tenant column. customer/package/router
                     FKs are NO ACTION (checked at statement end): a row in
                     use cannot be deleted on its own, but deleting a whole
                     tenant still cascades cleanly.

sms_messages gains gateway_id, provider_status (the provider's raw status
name, for support), attempts, idempotency_key (unique per tenant when
set) and last_status_at.

RLS is enabled on both new tables with NO policies, like c8e2a4f6b1d3.

DOWNGRADE drops the two tables and the five columns (losing only data
created through them).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "d9f3b2a7c4e1"
down_revision: str | None = "c8e2a4f6b1d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
_NEW_TABLES = ("tenant_sms_gateways", "pppoe_accounts")


def _timestamps() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "tenant_sms_gateways",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "tenant_id", _UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("sender_id", sa.Text(), nullable=False),
        # live | test (provider test mode: nothing delivered or charged)
        sa.Column("environment", sa.Text(), nullable=False, server_default="live"),
        # pending_test | active | disabled | failed
        sa.Column("status", sa.Text(), nullable=False, server_default="pending_test"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("credentials_encrypted", sa.Text(), nullable=False),
        sa.Column(
            "credential_hints",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("credentials_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_by", _UUID, sa.ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
        ),
        *_timestamps(),
    )
    op.create_index("ix_tenant_sms_gateways_tenant", "tenant_sms_gateways", ["tenant_id"])
    # At most one default per tenant.
    op.create_index(
        "uq_tenant_sms_gateways_default",
        "tenant_sms_gateways",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )

    op.add_column(
        "sms_messages",
        sa.Column(
            "gateway_id",
            _UUID,
            sa.ForeignKey("tenant_sms_gateways.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("sms_messages", sa.Column("provider_status", sa.Text(), nullable=True))
    op.add_column(
        "sms_messages",
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("sms_messages", sa.Column("idempotency_key", sa.Text(), nullable=True))
    op.add_column(
        "sms_messages", sa.Column("last_status_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        "uq_sms_messages_idempotency",
        "sms_messages",
        ["tenant_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "ix_sms_messages_provider_reference",
        "sms_messages",
        ["provider", "provider_reference"],
        postgresql_where=sa.text("provider_reference IS NOT NULL"),
    )

    op.create_table(
        "pppoe_accounts",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "tenant_id", _UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "customer_id",
            _UUID,
            sa.ForeignKey("customers.id"),
            nullable=False,
        ),
        sa.Column("package_id", _UUID, sa.ForeignKey("packages.id"), nullable=False),
        sa.Column("router_id", _UUID, sa.ForeignKey("routers.id"), nullable=False),
        sa.Column("username", sa.Text(), nullable=False, unique=True),
        sa.Column("password_encrypted", sa.Text(), nullable=False),
        # PENDING | ACTIVE | SUSPENDED | EXPIRED | DISABLED
        sa.Column("status", sa.Text(), nullable=False, server_default="PENDING"),
        # pending | synced | failed | setup_required — what RADIUS holds
        sa.Column("radius_sync_status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("radius_sync_error", sa.Text(), nullable=True),
        sa.Column("radius_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("suspended_reason", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by", _UUID, sa.ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
        ),
        *_timestamps(),
    )
    op.create_index("ix_pppoe_accounts_tenant_status", "pppoe_accounts", ["tenant_id", "status"])
    op.create_index("ix_pppoe_accounts_expires", "pppoe_accounts", ["status", "expires_at"])

    for table in _NEW_TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_updated_at
            BEFORE UPDATE ON public.{table}
            FOR EACH ROW
            EXECUTE FUNCTION public.set_updated_at()
            """
        )


def downgrade() -> None:
    op.drop_table("pppoe_accounts")
    op.drop_index("ix_sms_messages_provider_reference", table_name="sms_messages")
    op.drop_index("uq_sms_messages_idempotency", table_name="sms_messages")
    for column in (
        "last_status_at",
        "idempotency_key",
        "attempts",
        "provider_status",
        "gateway_id",
    ):
        op.drop_column("sms_messages", column)
    op.drop_table("tenant_sms_gateways")
