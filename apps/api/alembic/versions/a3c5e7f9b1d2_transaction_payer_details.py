"""transactions.payer_first_name / payer_last_name / payer_email.

The customer details a tenant-owned gateway requires for a payment
(Snippe requires first name, last name and email). Stored on the attempt
so every send of one attempt carries exactly the same body (idempotent
replay). Additive and nullable: existing rows and every other provider
keep NULL.

Revision ID: a3c5e7f9b1d2
Revises: f1a7c3e9b2d5
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a3c5e7f9b1d2"
down_revision: str | None = "f1a7c3e9b2d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("payer_first_name", sa.Text(), nullable=True))
    op.add_column("transactions", sa.Column("payer_last_name", sa.Text(), nullable=True))
    op.add_column("transactions", sa.Column("payer_email", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("transactions", "payer_email")
    op.drop_column("transactions", "payer_last_name")
    op.drop_column("transactions", "payer_first_name")
