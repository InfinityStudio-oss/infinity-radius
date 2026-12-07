"""Platform subscriptions: what a business pays Infinity Billing to use the
software. Separate from everything a tenant collects from its own
customers.

  * platform_subscription_plans: the four launch plans, seeded here. Prices
    live only on the server. "Normal price" and savings are computed from the
    MONTHLY plan's price, so they can never disagree with it.
  * platform_subscriptions: one row per tenant (tenant_id UNIQUE), holding
    the trial window, the paid coverage window and the legacy exemption flag.
  * platform_subscription_payments: one row per payment attempt, linked 1:1
    to its `transactions` row (transaction_type = PLATFORM_SUBSCRIPTION).
    `applied_at` is the exactly-once activation marker.
  * platform_subscription_notices: reminder and notice outbox. dedupe_key is
    UNIQUE, so a scheduler that runs again never sends a second reminder.

BACKFILL (intentional, explicit):
  Every tenant that already passed approval (status ACTIVE or SUSPENDED)
  gets a row with access_exempt = true and exempt_reason =
  'existing_tenant_backfill'. No trial is applied retroactively and no
  existing tenant can be locked out by this migration or by turning on
  PLATFORM_SUBSCRIPTIONS_ENABLED. A Platform Admin moves an exempt tenant
  onto billing explicitly ("Start trial"). Tenants still pending review
  get nothing here: their row is created when they are approved.

All four tables are platform-only: RLS on, no policies. Additive; the only
existing-data change is the INSERT above.

Revision ID: d5e7f9a1b3c6
Revises: c4d8e2f6a1b9
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "d5e7f9a1b3c6"
down_revision: str | None = "c4d8e2f6a1b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
_TABLES = (
    "platform_subscription_plans",
    "platform_subscriptions",
    "platform_subscription_payments",
    "platform_subscription_notices",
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


def upgrade() -> None:
    op.create_table(
        "platform_subscription_plans",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("code", sa.Text(), nullable=False, unique=True),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("duration_months", sa.Integer(), nullable=False),
        sa.Column("price_tzs", sa.Numeric(14, 2), nullable=False),
        sa.Column("promotion_label", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "updated_by", _UUID, sa.ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
        ),
        *_timestamps(),
        sa.CheckConstraint("price_tzs > 0", name="ck_platform_plan_price_positive"),
        sa.CheckConstraint(
            "duration_months BETWEEN 1 AND 36", name="ck_platform_plan_duration_range"
        ),
    )
    op.execute(
        """
        INSERT INTO public.platform_subscription_plans
            (code, label, duration_months, price_tzs, promotion_label, sort_order)
        VALUES
            ('MONTHLY',    '1 Month',   1,  15000.00, 'Flexible',   10),
            ('QUARTERLY',  '3 Months',  3,  42000.00, NULL,         20),
            ('SEMIANNUAL', '6 Months',  6,  81000.00, NULL,         30),
            ('ANNUAL',     '12 Months', 12, 150000.00, 'Best Value', 40)
        """
    )

    op.create_table(
        "platform_subscriptions",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "tenant_id",
            _UUID,
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        # Last evaluated lifecycle state (TRIAL | TRIAL_EXPIRED | ACTIVE |
        # EXPIRING | EXPIRED | SUSPENDED), kept current by the scheduler for
        # reporting. Access decisions always re-evaluate from the timestamps.
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("plan_code", sa.Text(), nullable=True),
        sa.Column("trial_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("current_period_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_payment_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("access_exempt", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("exempt_reason", sa.Text(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('TRIAL','TRIAL_EXPIRED','ACTIVE','EXPIRING','EXPIRED','SUSPENDED')",
            name="ck_platform_subscription_status",
        ),
    )
    op.create_index(
        "ix_platform_subscriptions_trial_ends_at", "platform_subscriptions", ["trial_ends_at"]
    )
    op.create_index(
        "ix_platform_subscriptions_period_end", "platform_subscriptions", ["current_period_end"]
    )

    op.create_table(
        "platform_subscription_payments",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "tenant_id", _UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "subscription_id",
            _UUID,
            sa.ForeignKey("platform_subscriptions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "transaction_id",
            _UUID,
            sa.ForeignKey("transactions.id", ondelete="NO ACTION"),
            nullable=False,
            unique=True,
        ),
        # Snapshot of the plan at initiation: a later price change never
        # alters what an in-flight payment buys.
        sa.Column("plan_code", sa.Text(), nullable=False),
        sa.Column("plan_label", sa.Text(), nullable=False),
        sa.Column("duration_months", sa.Integer(), nullable=False),
        sa.Column("amount_tzs", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="TZS"),
        sa.Column(
            "requested_by", _UUID, sa.ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=True),
        # Exactly-once marker: set in the same row-locked transaction that
        # extends the subscription.
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        # True when this payment extended a still-running paid period.
        sa.Column("is_renewal", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        # Throttles the on-demand provider status check a polling page may
        # trigger (never more than one per few seconds per payment).
        sa.Column("last_status_check_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint("amount_tzs > 0", name="ck_platform_payment_amount_positive"),
    )
    op.create_index(
        "ix_platform_subscription_payments_tenant_created",
        "platform_subscription_payments",
        ["tenant_id", "created_at"],
    )

    op.create_table(
        "platform_subscription_notices",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "tenant_id", _UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("dedupe_key", sa.Text(), nullable=False, unique=True),
        # queued | sent | failed | skipped
        sa.Column("status", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("values", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
    )
    op.create_index(
        "ix_platform_subscription_notices_status",
        "platform_subscription_notices",
        ["status", "created_at"],
    )

    for table in _TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_updated_at
            BEFORE UPDATE ON public.{table}
            FOR EACH ROW
            EXECUTE FUNCTION public.set_updated_at()
            """
        )

    # The backfill described in the module docstring.
    op.execute(
        """
        INSERT INTO public.platform_subscriptions
            (tenant_id, status, access_exempt, exempt_reason)
        SELECT t.id, 'ACTIVE', true, 'existing_tenant_backfill'
        FROM public.tenants t
        WHERE t.status IN ('ACTIVE', 'SUSPENDED')
        ON CONFLICT (tenant_id) DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_table("platform_subscription_notices")
    op.drop_table("platform_subscription_payments")
    op.drop_table("platform_subscriptions")
    op.drop_table("platform_subscription_plans")
