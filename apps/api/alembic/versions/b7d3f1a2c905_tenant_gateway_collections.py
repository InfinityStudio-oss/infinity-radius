"""Tenant-owned gateway collections: link a transaction to its gateway

Revision ID: b7d3f1a2c905
Revises: a9c4e2f71b30
Create Date: 2026-12-03 09:00:00.000000

ADDITIVE ONLY. Two nullable columns on `transactions`, no default, no
backfill — every existing row (all Infinity Billing Gateway / Selcom) keeps
NULL, which is exactly right for them, so code already in production is
unaffected by this running ahead of the deploy that uses it.

transactions.gateway_id
    The tenant's own payment gateway integration that took the payment
    (tenant_payment_gateways.id). ON DELETE SET NULL keeps the payment
    record if the integration is later disconnected; the API refuses to
    disconnect an integration while any of its payments is unresolved.
transactions.provider_status
    The provider's own status word, verbatim, beside our normalized status.

Plus a partial index for the reconciliation sweep over tenant-gateway rows.

DOWNGRADE drops the index and both columns (losing only the link and raw
provider status for tenant-gateway payments).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b7d3f1a2c905"
down_revision: str | None = "a9c4e2f71b30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column("gateway_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("transactions", sa.Column("provider_status", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_transactions_gateway_id",
        "transactions",
        "tenant_payment_gateways",
        ["gateway_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_transactions_gateway_id_status",
        "transactions",
        ["gateway_id", "status"],
        postgresql_where=sa.text("gateway_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_transactions_gateway_id_status", table_name="transactions")
    op.drop_constraint("fk_transactions_gateway_id", "transactions", type_="foreignkey")
    op.drop_column("transactions", "provider_status")
    op.drop_column("transactions", "gateway_id")
