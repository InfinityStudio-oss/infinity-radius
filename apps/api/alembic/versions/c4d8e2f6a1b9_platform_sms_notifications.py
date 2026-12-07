"""Platform SMS notifications: Infinity Billing's own SMS sender (for
Platform Admin alerts and tenant account/withdrawal notices) and its
notification outbox.

  * profiles.preferred_language — nullable; set from the sign-up page's
    language. NULL means "not known" (English is used).
  * platform_sms_settings — at most one row (singleton). Credentials are
    one sealed Fernet blob, exactly like tenant SMS gateways; only masked
    hints sit beside it.
  * platform_sms_notifications — one row per (business event, recipient).
    dedupe_key is UNIQUE: the same event can never queue a second SMS for
    the same recipient, however often the workflow, an API retry or a
    worker retry runs. Stores no full phone number and no message body.

Both tables are platform-only: RLS on, no policies (reached only through
FastAPI's table-owner connection). Additive; touches no existing data.

Revision ID: c4d8e2f6a1b9
Revises: b7d2e4f6a8c1
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c4d8e2f6a1b9"
down_revision: str | None = "b7d2e4f6a8c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSON_EMPTY = sa.text("'{}'::jsonb")


def upgrade() -> None:
    op.add_column("profiles", sa.Column("preferred_language", sa.Text(), nullable=True))

    op.create_table(
        "platform_sms_settings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("singleton", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("provider", sa.Text(), nullable=False, server_default="swalasms"),
        sa.Column("sender_id", sa.Text(), nullable=True),
        sa.Column("environment", sa.Text(), nullable=False, server_default="live"),
        sa.Column("gateway_status", sa.Text(), nullable=False, server_default="not_configured"),
        sa.Column("credentials_encrypted", sa.Text(), nullable=True),
        sa.Column(
            "credential_hints", postgresql.JSONB(), nullable=False, server_default=_JSON_EMPTY
        ),
        sa.Column("credentials_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("events", postgresql.JSONB(), nullable=False, server_default=_JSON_EMPTY),
        sa.Column("recipients", postgresql.JSONB(), nullable=False, server_default=_JSON_EMPTY),
        sa.Column("templates", postgresql.JSONB(), nullable=False, server_default=_JSON_EMPTY),
        sa.Column("default_language", sa.Text(), nullable=False, server_default="en"),
        sa.Column(
            "updated_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profiles.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
        sa.UniqueConstraint("singleton", name="uq_platform_sms_settings_singleton"),
        sa.CheckConstraint("singleton", name="ck_platform_sms_settings_singleton"),
    )

    op.create_table(
        "platform_sms_notifications",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("dedupe_key", sa.Text(), nullable=False),
        sa.Column("audience", sa.Text(), nullable=False),
        sa.Column(
            "recipient_profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profiles.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("subject_type", sa.Text(), nullable=False),
        sa.Column("subject_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("values", postgresql.JSONB(), nullable=False, server_default=_JSON_EMPTY),
        sa.Column("recipient_masked", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("sender_id", sa.Text(), nullable=True),
        sa.Column("provider_reference", sa.Text(), nullable=True),
        sa.Column("provider_status", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("segments", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("resend_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.UniqueConstraint("dedupe_key", name="uq_platform_sms_notifications_dedupe_key"),
    )
    op.create_index(
        "ix_platform_sms_notifications_status_next",
        "platform_sms_notifications",
        ["status", "next_attempt_at"],
    )
    op.create_index(
        "ix_platform_sms_notifications_provider_reference",
        "platform_sms_notifications",
        ["provider_reference"],
    )
    op.create_index(
        "ix_platform_sms_notifications_created_at",
        "platform_sms_notifications",
        ["created_at"],
    )

    for table in ("platform_sms_settings", "platform_sms_notifications"):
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
    op.drop_table("platform_sms_notifications")
    op.drop_table("platform_sms_settings")
    op.drop_column("profiles", "preferred_language")
