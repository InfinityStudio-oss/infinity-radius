"""tenant-owned payment gateways + per-tenant collection gateway choice

Revision ID: e5a1c2d9f804
Revises: b7e3d9c1a548
Create Date: 2026-11-29 12:00:00.000000

ADDITIVE ONLY. Two new tables; no existing table, column, constraint or
row is touched, so the code currently in production is unaffected by
this running ahead of the deploy that uses it.

tenant_payment_gateways
    A tenant's own payment provider account. `encrypted_credentials` is a
    single Fernet token (app/payment_gateways/credentials.py) bound to the
    row's tenant/gateway/provider; `credential_hints` holds only masked
    values. `public_reference` is a random id for the webhook URL so no
    internal UUID is exposed. UNIQUE (tenant_id, provider, environment)
    stops duplicate connections; UNIQUE (id, tenant_id) exists only so
    preferences can reference it with a same-tenant composite foreign key.

tenant_payment_preferences
    One row per tenant, only once the tenant makes an explicit choice.
    CHECK: tenant_gateway <=> default_gateway_id present. The composite
    FK (default_gateway_id, tenant_id) makes it impossible, at the
    database level, to point one tenant's default at another tenant's
    gateway. NO ACTION on that FK: deleting the current default gateway is
    refused unless the same statement also removes the preference (a
    tenant cascade-delete), so a tenant can never be left pointing at a
    gateway that no longer exists.

RLS is enabled on both with NO policies: Supabase's anon/authenticated
roles cannot read or write them at all (the web app never queries tables
directly — everything goes through the API, which connects as a role
that bypasses RLS and scopes every query by tenant itself).

DOWNGRADE drops both tables. That discards connected-gateway
configurations (credentials included), which is the correct outcome for
a rollback: nothing else references these tables, and no payment has
been routed through a tenant-owned gateway (no adapter can collect yet).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e5a1c2d9f804"
down_revision: str | None = "b7e3d9c1a548"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_GATEWAY_STATUSES = (
    "unverified",
    "connected",
    "invalid_credentials",
    "provider_unavailable",
    "configuration_incomplete",
)


def upgrade() -> None:
    op.create_table(
        "tenant_payment_gateways",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("environment", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="unverified", nullable=False),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("encrypted_credentials", sa.Text(), nullable=False),
        sa.Column(
            "credential_hints",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("public_reference", sa.Text(), nullable=False),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_webhook_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("credentials_rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_tenant_payment_gateways"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_tenant_payment_gateways_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["profiles.id"],
            name="fk_tenant_payment_gateways_created_by",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["profiles.id"],
            name="fk_tenant_payment_gateways_updated_by",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("public_reference", name="uq_tenant_payment_gateways_public_reference"),
        sa.UniqueConstraint(
            "tenant_id",
            "provider",
            "environment",
            name="uq_tenant_payment_gateways_tenant_provider_env",
        ),
        sa.UniqueConstraint("id", "tenant_id", name="uq_tenant_payment_gateways_id_tenant"),
        sa.CheckConstraint(
            "environment IN ('sandbox', 'production')",
            name="ck_tenant_payment_gateways_environment",
        ),
        sa.CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in _GATEWAY_STATUSES) + ")",
            name="ck_tenant_payment_gateways_status",
        ),
        sa.CheckConstraint(
            "length(encrypted_credentials) > 0",
            name="ck_tenant_payment_gateways_credentials_present",
        ),
    )
    op.create_index(
        "ix_tenant_payment_gateways_tenant_id", "tenant_payment_gateways", ["tenant_id"]
    )

    op.create_table(
        "tenant_payment_preferences",
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("collection_gateway", sa.Text(), nullable=False),
        sa.Column("default_gateway_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.PrimaryKeyConstraint("tenant_id", name="pk_tenant_payment_preferences"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_tenant_payment_preferences_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["default_gateway_id", "tenant_id"],
            ["tenant_payment_gateways.id", "tenant_payment_gateways.tenant_id"],
            name="fk_tenant_payment_preferences_gateway_same_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["profiles.id"],
            name="fk_tenant_payment_preferences_updated_by",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "collection_gateway IN ('infinity_billing', 'tenant_gateway')",
            name="ck_tenant_payment_preferences_collection_gateway",
        ),
        sa.CheckConstraint(
            "(collection_gateway = 'tenant_gateway') = (default_gateway_id IS NOT NULL)",
            name="ck_tenant_payment_preferences_default_matches_mode",
        ),
    )
    op.create_index(
        "ix_tenant_payment_preferences_default_gateway_id",
        "tenant_payment_preferences",
        ["default_gateway_id"],
    )

    for table in ("tenant_payment_gateways", "tenant_payment_preferences"):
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
    op.drop_table("tenant_payment_preferences")
    op.drop_table("tenant_payment_gateways")
