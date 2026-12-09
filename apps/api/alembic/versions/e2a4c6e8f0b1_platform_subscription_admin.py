"""Platform subscription administration: plan versions, custom plans, admin
overrides kept apart from payments, immutable financial history, and the
platform subscription permissions.

  * platform_subscription_plans gains normal_price_tzs (an explicit "normal"
    price; NULL = derived from the 1-month plan as before), archived_at,
    tenant_id + internal_note (a custom plan negotiated for one tenant),
    current_version and created_by.
  * platform_subscription_plan_versions: one row per priced version of a plan
    (label, duration, price, normal price, promotion) with its effective
    window. Version 1 of every existing plan is backfilled from the plan row.
  * platform_subscription_payments gains plan_id, plan_version_id (which
    priced version was bought) and previous_period_end (coverage before
    activation). Existing payments are linked to version 1 only where their
    snapshot still matches it; otherwise they stay NULL (never guessed).
  * platform_subscriptions gains activation_source (TRIAL | PAYMENT |
    ADMIN_OVERRIDE | PROMOTION | LEGACY) and a scheduled plan change.
  * platform_subscription_adjustments: every manual change a Platform Admin
    makes to a tenant's subscription (old/new plan, old/new expiry, reason,
    admin, request id, client IP). Admin overrides live here, never as
    payment rows.

Immutability, enforced by triggers:
  * a payment's plan/amount snapshot never changes, and once applied its
    activation (period, applied_at, paid_at) never changes;
  * a plan's code, duration and owning tenant never change (a different
    duration is a new plan);
  * a plan version is closed once (effective_to) and otherwise never edited;
  * adjustments are never edited;
  * audit_logs rows are never deleted, and their content is never edited
    (tenant_id/actor_id may still become NULL through ON DELETE SET NULL).

Payments, plans and versions reference each other with NO ACTION foreign
keys: a plan that was ever bought cannot be hard-deleted (archive it).

Seeds six permission codes into the RBAC catalog and grants them to
SUPER_ADMIN.

Revision ID: e2a4c6e8f0b1
Revises: d5e7f9a1b3c6
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e2a4c6e8f0b1"
down_revision: str | None = "d5e7f9a1b3c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)

PERMISSIONS: list[tuple[str, str]] = [
    ("platform_subscriptions.view", "View tenants' Infinity Billing subscriptions."),
    (
        "platform_subscriptions.manage",
        "Change, schedule, extend or set the expiry of a tenant's subscription.",
    ),
    (
        "platform_subscriptions.override",
        "Activate a subscription without payment, assign custom plans, shorten paid time.",
    ),
    ("platform_plans.view", "View Infinity Billing subscription plans."),
    ("platform_plans.manage", "Create, price, activate, deactivate and archive plans."),
    ("platform_subscription_payments.view", "View and export subscription payments."),
]

_ACTIVATION_SOURCES = "('TRIAL','PAYMENT','ADMIN_OVERRIDE','PROMOTION','LEGACY')"
_ADJUSTMENT_KINDS = (
    "('CHANGE_PLAN','CORRECTION','SCHEDULE_PLAN','CANCEL_SCHEDULE','EXTEND','ACTIVATE',"
    "'SET_EXPIRY','START_TRIAL','ASSIGN_CUSTOM_PLAN')"
)


def upgrade() -> None:
    # ------------------------------------------------------------ plans
    op.add_column("platform_subscription_plans", sa.Column("normal_price_tzs", sa.Numeric(14, 2)))
    op.add_column(
        "platform_subscription_plans",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "platform_subscription_plans",
        sa.Column(
            "tenant_id", _UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True
        ),
    )
    op.add_column("platform_subscription_plans", sa.Column("internal_note", sa.Text()))
    op.add_column(
        "platform_subscription_plans",
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "platform_subscription_plans",
        sa.Column(
            "created_by", _UUID, sa.ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
        ),
    )
    op.create_check_constraint(
        "ck_platform_plan_normal_price",
        "platform_subscription_plans",
        "normal_price_tzs IS NULL OR normal_price_tzs >= price_tzs",
    )
    op.create_check_constraint(
        "ck_platform_plan_archived_inactive",
        "platform_subscription_plans",
        "archived_at IS NULL OR is_active = false",
    )
    op.create_index(
        "ix_platform_subscription_plans_tenant", "platform_subscription_plans", ["tenant_id"]
    )

    op.create_table(
        "platform_subscription_plan_versions",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "plan_id",
            _UUID,
            sa.ForeignKey("platform_subscription_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("duration_months", sa.Integer(), nullable=False),
        sa.Column("price_tzs", sa.Numeric(14, 2), nullable=False),
        sa.Column("normal_price_tzs", sa.Numeric(14, 2), nullable=True),
        sa.Column("promotion_label", sa.Text(), nullable=True),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "changed_by", _UUID, sa.ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("change_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("plan_id", "version", name="uq_platform_plan_version"),
        sa.CheckConstraint("price_tzs > 0", name="ck_platform_plan_version_price_positive"),
    )
    op.execute(
        """
        INSERT INTO public.platform_subscription_plan_versions
            (plan_id, version, label, duration_months, price_tzs, normal_price_tzs,
             promotion_label, effective_from, change_reason)
        SELECT id, 1, label, duration_months, price_tzs, normal_price_tzs,
               promotion_label, created_at, 'initial version'
        FROM public.platform_subscription_plans
        """
    )

    # ------------------------------------------------------------ payments
    op.add_column(
        "platform_subscription_payments",
        sa.Column(
            "plan_id",
            _UUID,
            sa.ForeignKey("platform_subscription_plans.id", ondelete="NO ACTION"),
            nullable=True,
        ),
    )
    op.add_column(
        "platform_subscription_payments",
        sa.Column(
            "plan_version_id",
            _UUID,
            sa.ForeignKey("platform_subscription_plan_versions.id", ondelete="NO ACTION"),
            nullable=True,
        ),
    )
    op.add_column(
        "platform_subscription_payments",
        sa.Column("previous_period_end", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        """
        UPDATE public.platform_subscription_payments p
        SET plan_id = pl.id
        FROM public.platform_subscription_plans pl
        WHERE pl.code = p.plan_code
        """
    )
    op.execute(
        """
        UPDATE public.platform_subscription_payments p
        SET plan_version_id = v.id
        FROM public.platform_subscription_plan_versions v
        WHERE v.plan_id = p.plan_id AND v.version = 1
          AND v.price_tzs = p.amount_tzs AND v.duration_months = p.duration_months
        """
    )
    op.create_index(
        "ix_platform_subscription_payments_created",
        "platform_subscription_payments",
        ["created_at"],
    )
    op.create_index(
        "ix_platform_subscription_payments_applied",
        "platform_subscription_payments",
        ["applied_at"],
    )

    # ------------------------------------------------------------ subscriptions
    op.add_column("platform_subscriptions", sa.Column("activation_source", sa.Text()))
    op.add_column("platform_subscriptions", sa.Column("scheduled_plan_code", sa.Text()))
    op.add_column(
        "platform_subscriptions",
        sa.Column("scheduled_plan_effective_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        """
        UPDATE public.platform_subscriptions
        SET activation_source = CASE
            WHEN access_exempt THEN 'LEGACY'
            WHEN last_payment_at IS NOT NULL THEN 'PAYMENT'
            WHEN trial_ends_at IS NOT NULL THEN 'TRIAL'
            ELSE NULL END
        """
    )
    op.create_check_constraint(
        "ck_platform_subscription_activation_source",
        "platform_subscriptions",
        f"activation_source IS NULL OR activation_source IN {_ACTIVATION_SOURCES}",
    )

    # ------------------------------------------------------------ adjustments
    op.create_table(
        "platform_subscription_adjustments",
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
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("old_plan_code", sa.Text()),
        sa.Column("new_plan_code", sa.Text()),
        sa.Column("old_expiry", sa.DateTime(timezone=True)),
        sa.Column("new_expiry", sa.DateTime(timezone=True)),
        sa.Column("old_trial_end", sa.DateTime(timezone=True)),
        sa.Column("new_trial_end", sa.DateTime(timezone=True)),
        sa.Column("effective_at", sa.DateTime(timezone=True)),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("tenant_notified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "actor_id", _UUID, sa.ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("request_id", sa.Text()),
        sa.Column("client_ip", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(f"kind IN {_ADJUSTMENT_KINDS}", name="ck_platform_adjustment_kind"),
        sa.CheckConstraint(
            "source IN ('ADMIN_OVERRIDE','PROMOTION')", name="ck_platform_adjustment_source"
        ),
        sa.CheckConstraint("length(btrim(reason)) >= 5", name="ck_platform_adjustment_reason"),
    )
    op.create_index(
        "ix_platform_subscription_adjustments_tenant",
        "platform_subscription_adjustments",
        ["tenant_id", "created_at"],
    )

    for table in ("platform_subscription_plan_versions", "platform_subscription_adjustments"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")

    # ------------------------------------------------------------ immutability
    op.execute(
        """
        CREATE FUNCTION public.platform_payment_history_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
               OR NEW.subscription_id IS DISTINCT FROM OLD.subscription_id
               OR NEW.transaction_id IS DISTINCT FROM OLD.transaction_id
               OR NEW.plan_code IS DISTINCT FROM OLD.plan_code
               OR NEW.plan_label IS DISTINCT FROM OLD.plan_label
               OR NEW.duration_months IS DISTINCT FROM OLD.duration_months
               OR NEW.amount_tzs IS DISTINCT FROM OLD.amount_tzs
               OR NEW.currency IS DISTINCT FROM OLD.currency
               OR NEW.plan_id IS DISTINCT FROM OLD.plan_id
               OR NEW.plan_version_id IS DISTINCT FROM OLD.plan_version_id
               OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION 'platform subscription payment snapshot is immutable'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF OLD.applied_at IS NOT NULL AND (
                   NEW.applied_at IS DISTINCT FROM OLD.applied_at
                OR NEW.paid_at IS DISTINCT FROM OLD.paid_at
                OR NEW.period_start IS DISTINCT FROM OLD.period_start
                OR NEW.period_end IS DISTINCT FROM OLD.period_end
                OR NEW.previous_period_end IS DISTINCT FROM OLD.previous_period_end
                OR NEW.is_renewal IS DISTINCT FROM OLD.is_renewal) THEN
                RAISE EXCEPTION 'an applied platform subscription payment is immutable'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_platform_payment_history_guard
        BEFORE UPDATE ON public.platform_subscription_payments
        FOR EACH ROW EXECUTE FUNCTION public.platform_payment_history_guard();
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.platform_plan_identity_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.code IS DISTINCT FROM OLD.code
               OR NEW.duration_months IS DISTINCT FROM OLD.duration_months
               OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id THEN
                RAISE EXCEPTION 'plan code, duration and tenant are immutable; create a new plan'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_platform_plan_identity_guard
        BEFORE UPDATE ON public.platform_subscription_plans
        FOR EACH ROW EXECUTE FUNCTION public.platform_plan_identity_guard();
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.platform_plan_version_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            -- Allowed: closing an open version once (effective_to NULL -> a
            -- time), and ON DELETE SET NULL of the profile that wrote it.
            IF (to_jsonb(NEW) - 'effective_to' - 'changed_by')
                  IS DISTINCT FROM (to_jsonb(OLD) - 'effective_to' - 'changed_by')
               OR NEW.changed_by IS NOT NULL AND NEW.changed_by IS DISTINCT FROM OLD.changed_by
               OR OLD.effective_to IS NOT NULL
                  AND NEW.effective_to IS DISTINCT FROM OLD.effective_to THEN
                RAISE EXCEPTION 'a plan version is immutable once written'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_platform_plan_version_guard
        BEFORE UPDATE ON public.platform_subscription_plan_versions
        FOR EACH ROW EXECUTE FUNCTION public.platform_plan_version_guard();
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.platform_adjustment_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            -- Only ON DELETE SET NULL of the acting profile may touch a row.
            IF (to_jsonb(NEW) - 'actor_id') IS DISTINCT FROM (to_jsonb(OLD) - 'actor_id')
               OR NEW.actor_id IS NOT NULL AND NEW.actor_id IS DISTINCT FROM OLD.actor_id THEN
                RAISE EXCEPTION 'subscription adjustments are immutable'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_platform_adjustment_guard
        BEFORE UPDATE ON public.platform_subscription_adjustments
        FOR EACH ROW EXECUTE FUNCTION public.platform_adjustment_guard();
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.audit_log_append_only_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'audit_logs is append-only'
                    USING ERRCODE = 'check_violation';
            END IF;
            -- ON DELETE SET NULL of a tenant or profile is the only allowed edit.
            IF (to_jsonb(NEW) - 'tenant_id' - 'actor_id')
                  IS DISTINCT FROM (to_jsonb(OLD) - 'tenant_id' - 'actor_id')
               OR NEW.tenant_id IS NOT NULL AND NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
               OR NEW.actor_id IS NOT NULL AND NEW.actor_id IS DISTINCT FROM OLD.actor_id THEN
                RAISE EXCEPTION 'audit_logs is append-only'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_log_append_only
        BEFORE UPDATE OR DELETE ON public.audit_logs
        FOR EACH ROW EXECUTE FUNCTION public.audit_log_append_only_guard();
        """
    )

    # ------------------------------------------------------------ permissions
    for code, description in PERMISSIONS:
        op.execute(
            sa.text(
                "INSERT INTO public.permissions (code, description) VALUES (:c, :d) "
                "ON CONFLICT (code) DO NOTHING"
            ).bindparams(c=code, d=description)
        )
        op.execute(
            sa.text(
                """
                INSERT INTO public.role_permissions (role_id, permission_id)
                SELECT r.id, p.id FROM public.roles r, public.permissions p
                WHERE r.code = 'SUPER_ADMIN' AND p.code = :c
                ON CONFLICT DO NOTHING
                """
            ).bindparams(c=code)
        )


def downgrade() -> None:
    codes = tuple(c for c, _ in PERMISSIONS)
    op.execute(
        sa.text(
            "DELETE FROM public.role_permissions WHERE permission_id IN "
            "(SELECT id FROM public.permissions WHERE code = ANY(:codes))"
        ).bindparams(codes=list(codes))
    )
    op.execute(
        sa.text("DELETE FROM public.permissions WHERE code = ANY(:codes)").bindparams(
            codes=list(codes)
        )
    )
    op.execute("DROP TRIGGER IF EXISTS trg_audit_log_append_only ON public.audit_logs")
    op.execute("DROP FUNCTION IF EXISTS public.audit_log_append_only_guard()")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_platform_payment_history_guard "
        "ON public.platform_subscription_payments"
    )
    op.execute("DROP FUNCTION IF EXISTS public.platform_payment_history_guard()")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_platform_plan_identity_guard "
        "ON public.platform_subscription_plans"
    )
    op.execute("DROP FUNCTION IF EXISTS public.platform_plan_identity_guard()")
    op.drop_table("platform_subscription_adjustments")
    op.drop_constraint(
        "ck_platform_subscription_activation_source", "platform_subscriptions", type_="check"
    )
    op.drop_column("platform_subscriptions", "scheduled_plan_effective_at")
    op.drop_column("platform_subscriptions", "scheduled_plan_code")
    op.drop_column("platform_subscriptions", "activation_source")
    op.drop_index("ix_platform_subscription_payments_applied", "platform_subscription_payments")
    op.drop_index("ix_platform_subscription_payments_created", "platform_subscription_payments")
    op.drop_column("platform_subscription_payments", "previous_period_end")
    op.drop_column("platform_subscription_payments", "plan_version_id")
    op.drop_column("platform_subscription_payments", "plan_id")
    op.drop_table("platform_subscription_plan_versions")
    op.execute("DROP FUNCTION IF EXISTS public.platform_plan_version_guard()")
    op.execute("DROP FUNCTION IF EXISTS public.platform_adjustment_guard()")
    # Custom (tenant) plans cannot survive without their tenant column.
    op.execute("DELETE FROM public.platform_subscription_plans WHERE tenant_id IS NOT NULL")
    op.drop_index("ix_platform_subscription_plans_tenant", "platform_subscription_plans")
    op.drop_constraint(
        "ck_platform_plan_archived_inactive", "platform_subscription_plans", type_="check"
    )
    op.drop_constraint(
        "ck_platform_plan_normal_price", "platform_subscription_plans", type_="check"
    )
    for col in (
        "created_by",
        "current_version",
        "internal_note",
        "tenant_id",
        "archived_at",
        "normal_price_tzs",
    ):
        op.drop_column("platform_subscription_plans", col)
