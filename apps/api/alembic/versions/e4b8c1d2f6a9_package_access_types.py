"""Package access types

Revision ID: e4b8c1d2f6a9
Revises: d9f3b2a7c4e1
Create Date: 2026-12-06 09:00:00.000000

ADDITIVE ONLY. packages gains `access_types` (text[] NOT NULL) with a
server default of every access type, so every existing package keeps
being sellable exactly where it was before (captive portal purchase,
vouchers and PPPoE). A CHECK keeps the array non-empty and limited to the
known values (app.core.enums.PackageAccessType).

This column is read by every package SELECT, so it MUST be applied to
production before the code that maps it is deployed.

DOWNGRADE drops the constraint and the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e4b8c1d2f6a9"
down_revision: str | None = "d9f3b2a7c4e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "packages",
        sa.Column(
            "access_types",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{hotspot,voucher,pppoe}'::text[]"),
        ),
    )
    op.create_check_constraint(
        "ck_packages_access_types_valid",
        "packages",
        "cardinality(access_types) > 0 "
        "AND access_types <@ ARRAY['hotspot','voucher','pppoe']::text[]",
    )


def downgrade() -> None:
    op.drop_constraint("ck_packages_access_types_valid", "packages", type_="check")
    op.drop_column("packages", "access_types")
