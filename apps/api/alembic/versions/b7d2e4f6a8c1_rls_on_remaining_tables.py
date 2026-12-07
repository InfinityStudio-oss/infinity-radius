"""Enable row-level security on the four public tables created without it.

withdrawal_events, tenant_settlement_config, tenant_commercial_terms and
alembic_version were created by migrations that never enabled RLS.
Supabase's default privileges grant `anon` and `authenticated` access to
every public table, and the anon key ships in the browser, so on a
database where RLS is off these tables are readable — and writable by
any signed-in user — through Supabase's Data API, bypassing the backend.

(Production was checked on 2026-12-06 and already enforces RLS on them —
the anon key sees zero rows even in alembic_version — so there this is a
no-op. It closes the gap for every other environment built from these
migrations.)

No policies are added: like the other backend-only tables, they are
reached only through FastAPI, whose table-owner connection bypasses RLS.
Enabling RLS is idempotent and touches no data.

Revision ID: b7d2e4f6a8c1
Revises: a3c5e7f9b1d2
Create Date: 2026-12-07
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b7d2e4f6a8c1"
down_revision: str | None = "a3c5e7f9b1d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = (
    "withdrawal_events",
    "tenant_settlement_config",
    "tenant_commercial_terms",
    "alembic_version",
)


def upgrade() -> None:
    for table in _TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    # Deliberately does not turn RLS back off: reopening these tables to the
    # Data API is never a safe rollback.
    pass
