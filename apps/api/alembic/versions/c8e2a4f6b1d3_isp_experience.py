"""ISP experience: captive portal studio, access points, SMS

Revision ID: c8e2a4f6b1d3
Revises: b7d3f1a2c905
Create Date: 2026-12-04 09:00:00.000000

ADDITIVE ONLY. Six new, empty tables; no existing table or column is
touched, so code already in production is unaffected by this running
ahead of the deploy that uses it.

captive_portal_configs   one per tenant: draft + published snapshot + version
captive_portal_logos     validated raster logos (PNG/JPEG/WebP), stored as bytes
access_points            WiFi devices; status written only by authoritative sources
sms_settings             one per tenant: enabled flag, sender ID request, event prefs
sms_templates            tenant overrides of built-in EN/SW templates
sms_messages             delivery log — masked recipient, no message body

RLS is enabled on every table with NO policies, exactly like
e5a1c2d9f804: Supabase's anon/authenticated roles get nothing, and the API
(service role) scopes every query by tenant itself.

DOWNGRADE drops the six tables (losing only data created through them).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c8e2a4f6b1d3"
down_revision: str | None = "b7d3f1a2c905"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)


def _id() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _tenant(unique: bool = False) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "tenant_id",
        _UUID,
        sa.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        unique=unique,
    )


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


def _profile_fk(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, _UUID, sa.ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True)


_UPDATED_AT_TABLES = ("captive_portal_configs", "access_points", "sms_settings", "sms_templates")
_ALL_TABLES = (
    "captive_portal_configs",
    "captive_portal_logos",
    "access_points",
    "sms_settings",
    "sms_templates",
    "sms_messages",
)


def upgrade() -> None:
    op.create_table(
        "captive_portal_configs",
        _id(),
        _tenant(unique=True),
        sa.Column(
            "draft_config",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("published_config", postgresql.JSONB(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("draft_updated_at", sa.DateTime(timezone=True), nullable=True),
        _profile_fk("draft_updated_by"),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        _profile_fk("published_by"),
        *_timestamps(),
    )

    op.create_table(
        "captive_portal_logos",
        _id(),
        _tenant(),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        _profile_fk("created_by"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "content_type IN ('image/png', 'image/jpeg', 'image/webp')",
            name="ck_captive_portal_logos_raster_only",
        ),
    )
    op.create_index("ix_captive_portal_logos_tenant_id", "captive_portal_logos", ["tenant_id"])

    op.create_table(
        "access_points",
        _id(),
        _tenant(),
        sa.Column(
            "location_id", _UUID, sa.ForeignKey("locations.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column(
            "router_id", _UUID, sa.ForeignKey("routers.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("vendor", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("management_type", sa.Text(), nullable=False),
        sa.Column("mac_address", sa.Text(), nullable=True),
        sa.Column("ip_address", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="unknown"),
        sa.Column("status_source", sa.Text(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("client_count", sa.Integer(), nullable=True),
        sa.Column("sync_state", sa.Text(), nullable=False, server_default="setup_required"),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "mac_address", name="uq_access_points_tenant_mac"),
        sa.CheckConstraint(
            "status IN ('online', 'offline', 'unknown')", name="ck_access_points_status"
        ),
        sa.CheckConstraint(
            "vendor IN ('mikrotik', 'tp_link_omada', 'other')", name="ck_access_points_vendor"
        ),
    )
    op.create_index("ix_access_points_tenant_id", "access_points", ["tenant_id"])

    op.create_table(
        "sms_settings",
        _id(),
        _tenant(unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("requested_sender_id", sa.Text(), nullable=True),
        sa.Column("default_language", sa.Text(), nullable=False, server_default="sw"),
        sa.Column(
            "events", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        *_timestamps(),
    )

    op.create_table(
        "sms_templates",
        _id(),
        _tenant(),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "event", "language", name="uq_sms_templates_event_lang"),
    )

    op.create_table(
        "sms_messages",
        _id(),
        _tenant(),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("recipient_masked", sa.Text(), nullable=False),
        sa.Column("recipient_hash", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("provider_reference", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("segments", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        _profile_fk("created_by"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_sms_messages_tenant_created", "sms_messages", ["tenant_id", "created_at"]
    )

    for table in _ALL_TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
    for table in _UPDATED_AT_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_updated_at
            BEFORE UPDATE ON public.{table}
            FOR EACH ROW
            EXECUTE FUNCTION public.set_updated_at()
            """
        )


def downgrade() -> None:
    for table in reversed(_ALL_TABLES):
        op.drop_table(table)
