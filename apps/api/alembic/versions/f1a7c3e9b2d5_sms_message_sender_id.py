"""sms_messages.sender_id: the sender a message actually went out under.

Additive and nullable: existing rows keep NULL (unknown), nothing else
changes.

Revision ID: f1a7c3e9b2d5
Revises: e4b8c1d2f6a9
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f1a7c3e9b2d5"
down_revision: str | None = "e4b8c1d2f6a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sms_messages", sa.Column("sender_id", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("sms_messages", "sender_id")
