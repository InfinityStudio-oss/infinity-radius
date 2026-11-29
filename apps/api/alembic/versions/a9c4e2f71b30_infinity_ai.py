"""Infinity AI: conversations, messages, action proposals, usage, settings, KB

Revision ID: a9c4e2f71b30
Revises: e5a1c2d9f804
Create Date: 2026-11-29 21:00:00.000000

ADDITIVE ONLY. Six new tables; no existing table, column, constraint or
row is touched, so code already in production is unaffected by this
running ahead of the deploy that uses it.

ai_conversations / ai_messages
    Assistant history, scoped by user (and tenant for operator scope).
    Only visible user text and final assistant answers are stored.
ai_action_proposals
    Actions the assistant suggested; executed only on explicit user
    confirmation (see app/services/ai/actions.py).
ai_usage_events
    Metrics only (status, latency, token counts) — never prompt text.
ai_tenant_settings
    Per-tenant enable switch and daily allowance.
ai_knowledge_entries
    Tenant-written FAQ/support knowledge the assistant may quote.

RLS is enabled on all six with NO policies: Supabase's anon/authenticated
roles cannot read or write them; only the API (which scopes every query
by the verified caller) can.

DOWNGRADE drops the six tables, discarding AI history and tenant KB
entries only. Nothing else references them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a9c4e2f71b30"
down_revision: str | None = "e5a1c2d9f804"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
_DOC_TYPES = (
    "faq",
    "package_info",
    "support_contact",
    "operating_hours",
    "installation",
    "service_area",
    "payment_instructions",
    "other",
)


def _id() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("id", _UUID, server_default=sa.text("gen_random_uuid()"), nullable=False)


def _ts(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "ai_conversations",
        _id(),
        sa.Column("tenant_id", _UUID, nullable=True),
        sa.Column("user_id", _UUID, nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), server_default="en", nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_ai_conversations"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_ai_conversations_tenant", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["profiles.id"], name="fk_ai_conversations_user", ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "scope IN ('operator', 'super_admin')", name="ck_ai_conversations_scope"
        ),
        sa.CheckConstraint("language IN ('en', 'sw')", name="ck_ai_conversations_language"),
        sa.CheckConstraint(
            "(scope = 'operator') = (tenant_id IS NOT NULL)",
            name="ck_ai_conversations_tenant_scope",
        ),
    )
    op.create_index(
        "ix_ai_conversations_user_updated", "ai_conversations", ["user_id", "updated_at"]
    )

    op.create_table(
        "ai_messages",
        _id(),
        sa.Column("conversation_id", _UUID, nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "sources",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("language", sa.Text(), nullable=True),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_ai_messages"),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["ai_conversations.id"],
            name="fk_ai_messages_conversation",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_ai_messages_role"),
    )
    op.create_index(
        "ix_ai_messages_conversation_created", "ai_messages", ["conversation_id", "created_at"]
    )

    op.create_table(
        "ai_action_proposals",
        _id(),
        sa.Column("tenant_id", _UUID, nullable=True),
        sa.Column("user_id", _UUID, nullable=False),
        sa.Column("conversation_id", _UUID, nullable=True),
        sa.Column("action_type", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), server_default="proposed", nullable=False),
        _ts("created_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_ai_action_proposals"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_ai_action_proposals_tenant", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["profiles.id"], name="fk_ai_action_proposals_user", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["ai_conversations.id"],
            name="fk_ai_action_proposals_conversation",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "status IN ('proposed', 'executed', 'rejected', 'expired', 'failed')",
            name="ck_ai_action_proposals_status",
        ),
    )
    op.create_index("ix_ai_action_proposals_user", "ai_action_proposals", ["user_id"])

    op.create_table(
        "ai_usage_events",
        _id(),
        sa.Column("tenant_id", _UUID, nullable=True),
        sa.Column("user_id", _UUID, nullable=True),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("tool_calls", sa.Integer(), server_default="0", nullable=False),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_ai_usage_events"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_ai_usage_events_tenant", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["profiles.id"], name="fk_ai_usage_events_user", ondelete="SET NULL"
        ),
        sa.CheckConstraint(
            "status IN ('success', 'error', 'blocked', 'rate_limited')",
            name="ck_ai_usage_events_status",
        ),
    )
    op.create_index("ix_ai_usage_events_created", "ai_usage_events", ["created_at"])
    op.create_index(
        "ix_ai_usage_events_tenant_created", "ai_usage_events", ["tenant_id", "created_at"]
    )
    op.create_index("ix_ai_usage_events_user_created", "ai_usage_events", ["user_id", "created_at"])

    op.create_table(
        "ai_tenant_settings",
        sa.Column("tenant_id", _UUID, nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("daily_message_limit", sa.Integer(), nullable=True),
        _ts("updated_at"),
        sa.Column("updated_by", _UUID, nullable=True),
        sa.PrimaryKeyConstraint("tenant_id", name="pk_ai_tenant_settings"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_ai_tenant_settings_tenant", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["profiles.id"],
            name="fk_ai_tenant_settings_updated_by",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "daily_message_limit IS NULL OR daily_message_limit >= 0",
            name="ck_ai_tenant_settings_limit",
        ),
    )

    op.create_table(
        "ai_knowledge_entries",
        _id(),
        sa.Column("tenant_id", _UUID, nullable=False),
        sa.Column("doc_type", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("customer_visible", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=True),
        sa.Column("created_by", _UUID, nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_ai_knowledge_entries"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_ai_knowledge_entries_tenant", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["profiles.id"],
            name="fk_ai_knowledge_entries_created_by",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "doc_type IN (" + ", ".join(f"'{d}'" for d in _DOC_TYPES) + ")",
            name="ck_ai_knowledge_entries_doc_type",
        ),
        sa.CheckConstraint("length(title) BETWEEN 1 AND 160", name="ck_ai_knowledge_entries_title"),
        sa.CheckConstraint("length(body) BETWEEN 1 AND 4000", name="ck_ai_knowledge_entries_body"),
    )
    op.create_index("ix_ai_knowledge_entries_tenant", "ai_knowledge_entries", ["tenant_id"])

    for table in (
        "ai_conversations",
        "ai_messages",
        "ai_action_proposals",
        "ai_usage_events",
        "ai_tenant_settings",
        "ai_knowledge_entries",
    ):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
    for table in ("ai_conversations", "ai_knowledge_entries"):
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_updated_at
            BEFORE UPDATE ON public.{table}
            FOR EACH ROW
            EXECUTE FUNCTION public.set_updated_at()
            """
        )


def downgrade() -> None:
    op.drop_table("ai_knowledge_entries")
    op.drop_table("ai_tenant_settings")
    op.drop_table("ai_usage_events")
    op.drop_table("ai_action_proposals")
    op.drop_table("ai_messages")
    op.drop_table("ai_conversations")
