"""Platform Admin management of Infinity Billing's own subscriptions.

Rules this module keeps (see docs/platform-subscriptions.md):

* Financial history is never rewritten. A payment row keeps the plan, price
  and duration it was bought at (DB trigger-enforced). Plan price changes
  create a new plan version and affect future purchases only.
* An admin change is never a payment. It is recorded as a
  `platform_subscription_adjustments` row (source ADMIN_OVERRIDE or
  PROMOTION) plus an audit log entry, never as a transaction.
* Every tenant change is explicit: a reason (>= 5 characters) is required,
  dates are never changed silently, and shortening paid time needs an
  explicit acknowledgement and the override permission.
* Payment status stays provider-authoritative. There is no way to mark a
  payment COMPLETED by hand; the only admin action on a payment is asking
  the provider again (the same signed order-status query reconciliation
  uses).
* Platform revenue counts only applied payments whose transaction is
  COMPLETED. Tenant customer money is never read here.
"""

import csv
import io
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.enums import CollectionStatus, TenantStatus
from app.core.errors import ApiError, ConflictError, DomainValidationError, NotFoundError
from app.core.platform_permissions import PlatformPermission
from app.db.platform_billing_scope import with_platform_billing
from app.models.finance import Transaction
from app.models.platform_subscription import (
    PlatformSubscription,
    PlatformSubscriptionAdjustment,
    PlatformSubscriptionPayment,
    PlatformSubscriptionPlan,
    PlatformSubscriptionPlanVersion,
)
from app.models.tenancy import Profile, Tenant
from app.schemas.finance import _mask_phone
from app.services.audit import write_audit_log
from app.services.platform_sms_templates import SUBSCRIPTION_UPDATED
from app.services.platform_subscriptions import (
    TZ,
    ActivationSource,
    PlatformSubscriptionService,
    SubscriptionStatus,
    _persisted_status,
    _pilot_ids,
    add_months,
    billing_enabled_for,
    evaluate,
    format_local_date,
    plan_views,
)

MIN_REASON = 5
MAX_EXPORT_ROWS = 10_000
PLAN_CODE_ALPHABET = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")


# --------------------------------------------------------------- types


@dataclass(frozen=True)
class AdminActor:
    """Who is acting, with what permissions, from which request."""

    id: UUID
    permissions: frozenset[str]
    request_id: str | None = None
    client_ip: str | None = None

    def can(self, permission: PlatformPermission) -> bool:
        return permission.value in self.permissions

    def require(self, permission: PlatformPermission) -> None:
        if not self.can(permission):
            raise ApiError(
                code="forbidden",
                message="You do not have permission for this action",
                status_code=403,
            )


class AdminPaymentStatus(StrEnum):
    """What a Platform Admin sees for a payment attempt. Derived from the
    provider-authoritative transaction status plus the activation marker."""

    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    REQUIRES_REVIEW = "REQUIRES_REVIEW"


_TX_FAILED = (
    CollectionStatus.FAILED.value,
    CollectionStatus.DECLINED.value,
    CollectionStatus.REJECTED.value,
)
_TX_CANCELLED = (CollectionStatus.CANCELLED.value, CollectionStatus.USERCANCELLED.value)
_TX_REVIEW = (CollectionStatus.AMBIGUOUS.value, CollectionStatus.REQUIRES_REVIEW.value)
_TX_PENDING = (
    CollectionStatus.CREATED.value,
    CollectionStatus.STK_SENT.value,
    CollectionStatus.PENDING.value,
    CollectionStatus.INPROGRESS.value,
)


def admin_payment_status(tx_status: str, applied: bool) -> AdminPaymentStatus:
    if tx_status == CollectionStatus.COMPLETED.value:
        # Paid at the provider but not applied: a person must look at it.
        return AdminPaymentStatus.COMPLETED if applied else AdminPaymentStatus.REQUIRES_REVIEW
    if tx_status in _TX_CANCELLED:
        return AdminPaymentStatus.CANCELLED
    if tx_status == CollectionStatus.EXPIRED.value:
        return AdminPaymentStatus.EXPIRED
    if tx_status in _TX_FAILED:
        return AdminPaymentStatus.FAILED
    if tx_status in _TX_REVIEW:
        return AdminPaymentStatus.REQUIRES_REVIEW
    return AdminPaymentStatus.PENDING


def _status_condition(value: AdminPaymentStatus) -> Any:
    applied = PlatformSubscriptionPayment.applied_at.is_not(None)
    completed = Transaction.status == CollectionStatus.COMPLETED.value
    return {
        AdminPaymentStatus.COMPLETED: and_(completed, applied),
        AdminPaymentStatus.REQUIRES_REVIEW: or_(
            and_(completed, ~applied), Transaction.status.in_(_TX_REVIEW)
        ),
        AdminPaymentStatus.CANCELLED: Transaction.status.in_(_TX_CANCELLED),
        AdminPaymentStatus.EXPIRED: Transaction.status == CollectionStatus.EXPIRED.value,
        AdminPaymentStatus.FAILED: Transaction.status.in_(_TX_FAILED),
        AdminPaymentStatus.PENDING: Transaction.status.in_(_TX_PENDING),
    }[value]


def _revenue_condition() -> Any:
    """The ONLY definition of platform subscription revenue: applied, and
    the provider-confirmed transaction is COMPLETED."""
    return and_(
        PlatformSubscriptionPayment.applied_at.is_not(None),
        Transaction.status == CollectionStatus.COMPLETED.value,
    )


# --------------------------------------------------------------- dates


def start_of_local_day(d: date) -> datetime:
    return datetime.combine(d, time.min, TZ).astimezone(UTC)


def end_of_local_day(d: date) -> datetime:
    """An admin-chosen expiry date covers that whole Dar es Salaam day."""
    return datetime.combine(d, time(23, 59, 59), TZ).astimezone(UTC)


def local_today(now: datetime) -> date:
    return now.astimezone(TZ).date()


@dataclass(frozen=True)
class DateWindow:
    start: datetime | None
    end: datetime | None  # exclusive


def resolve_window(
    period: str | None, date_from: date | None, date_to: date | None, now: datetime
) -> DateWindow:
    """Preset ranges are Dar es Salaam calendar days."""
    today = local_today(now)
    tomorrow = start_of_local_day(today + timedelta(days=1))
    match (period or "").lower():
        case "today":
            return DateWindow(start_of_local_day(today), tomorrow)
        case "7d":
            return DateWindow(start_of_local_day(today - timedelta(days=6)), tomorrow)
        case "30d":
            return DateWindow(start_of_local_day(today - timedelta(days=29)), tomorrow)
        case "month":
            return DateWindow(start_of_local_day(today.replace(day=1)), tomorrow)
        case "" | "all" | "custom":
            if date_from and date_to and date_from > date_to:
                raise DomainValidationError("The start date must be on or before the end date")
            return DateWindow(
                start_of_local_day(date_from) if date_from else None,
                start_of_local_day(date_to + timedelta(days=1)) if date_to else None,
            )
        case _:
            raise DomainValidationError("Unknown period")


# --------------------------------------------------------------- filters


@dataclass(frozen=True)
class PaymentFilters:
    period: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    plan_code: str | None = None
    status: AdminPaymentStatus | None = None
    tenant_id: UUID | None = None
    provider: str | None = None
    search: str | None = None


def _safe_cell(value: object) -> str:
    """Spreadsheet formula injection guard (same rule as report exports)."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _owner_name(p: Profile | None) -> str | None:
    if p is None:
        return None
    name = p.full_name or " ".join(x for x in (p.first_name, p.last_name) if x)
    return name or p.email


# --------------------------------------------------------------- service


class PlatformSubscriptionAdminService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.core = PlatformSubscriptionService(db)

    # ============================================================ lookups

    async def _owners(self, tenant_ids: set[UUID]) -> dict[UUID, Profile]:
        """The tenant's first profile, the same rule notices use."""
        if not tenant_ids:
            return {}
        rows = (
            await self.db.execute(
                select(Profile)
                .where(Profile.tenant_id.in_(tenant_ids))
                .order_by(Profile.tenant_id, Profile.created_at.asc())
            )
        ).scalars()
        out: dict[UUID, Profile] = {}
        for p in rows:
            assert p.tenant_id is not None
            out.setdefault(p.tenant_id, p)
        return out

    async def _plans_by_code(self) -> dict[str, PlatformSubscriptionPlan]:
        rows = (await self.db.execute(select(PlatformSubscriptionPlan))).scalars().all()
        return {p.code: p for p in rows}

    async def _tenant(self, tenant_id: UUID) -> Tenant:
        tenant = await self.db.get(Tenant, tenant_id)
        if tenant is None or tenant.status not in (
            TenantStatus.ACTIVE.value,
            TenantStatus.SUSPENDED.value,
        ):
            raise NotFoundError("Approved business not found")
        return tenant

    async def _locked_sub(self, tenant_id: UUID) -> PlatformSubscription:
        sub = await self.core.get(tenant_id, for_update=True)
        if sub is None:
            raise NotFoundError("This business has no platform subscription")
        return sub

    async def _plan_for_tenant(
        self, code: str, tenant_id: UUID, *, allow_inactive: bool
    ) -> PlatformSubscriptionPlan:
        plan = (
            await self.db.execute(
                select(PlatformSubscriptionPlan).where(
                    PlatformSubscriptionPlan.code == code.strip().upper(),
                    or_(
                        PlatformSubscriptionPlan.tenant_id.is_(None),
                        PlatformSubscriptionPlan.tenant_id == tenant_id,
                    ),
                )
            )
        ).scalar_one_or_none()
        if plan is None or plan.archived_at is not None:
            raise DomainValidationError("Choose an available plan for this business")
        if not plan.is_active and not allow_inactive:
            raise DomainValidationError(
                "This plan is inactive. Activate it first, or use a correction."
            )
        return plan

    # ============================================================ overview

    async def overview(self, *, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        today = local_today(now)
        day_start = start_of_local_day(today)
        month_start = start_of_local_day(today.replace(day=1))

        async def revenue(since: datetime) -> Decimal:
            value = (
                await self.db.execute(
                    with_platform_billing(
                        select(func.coalesce(func.sum(PlatformSubscriptionPayment.amount_tzs), 0))
                        .join(
                            Transaction,
                            Transaction.id == PlatformSubscriptionPayment.transaction_id,
                        )
                        .where(
                            _revenue_condition(), PlatformSubscriptionPayment.applied_at >= since
                        )
                    )
                )
            ).scalar_one()
            return Decimal(value)

        async def count_payments(*conds: Any) -> int:
            return int(
                (
                    await self.db.execute(
                        with_platform_billing(
                            select(func.count())
                            .select_from(PlatformSubscriptionPayment)
                            .join(
                                Transaction,
                                Transaction.id == PlatformSubscriptionPayment.transaction_id,
                            )
                            .where(*conds)
                        )
                    )
                ).scalar_one()
            )

        renewals = await count_payments(
            _revenue_condition(),
            PlatformSubscriptionPayment.applied_at >= month_start,
            PlatformSubscriptionPayment.is_renewal.is_(True),
        )
        pending = await count_payments(Transaction.status.in_(_TX_PENDING))
        review = await count_payments(_status_condition(AdminPaymentStatus.REQUIRES_REVIEW))
        new_paid = await self._new_paid_tenants(month_start, None)

        counts = {s.value: 0 for s in SubscriptionStatus}
        exempt = active_paid = 0
        rows = (
            await self.db.execute(
                select(PlatformSubscription, Tenant.status).join(
                    Tenant, Tenant.id == PlatformSubscription.tenant_id
                )
            )
        ).all()
        for sub, tenant_status in rows:
            ev = evaluate(sub, tenant_status=tenant_status, now=now)
            if ev.exempt and ev.status != SubscriptionStatus.SUSPENDED:
                exempt += 1
                continue
            assert ev.status is not None
            counts[ev.status.value] += 1
            if (
                ev.status in (SubscriptionStatus.ACTIVE, SubscriptionStatus.EXPIRING)
                and sub.current_period_end is not None
                and sub.activation_source == ActivationSource.PAYMENT.value
            ):
                active_paid += 1
        return {
            "revenue_today_tzs": await revenue(day_start),
            "revenue_month_tzs": await revenue(month_start),
            "active_paid_tenants": active_paid,
            "trial_tenants": counts[SubscriptionStatus.TRIAL.value],
            "expired_tenants": counts[SubscriptionStatus.EXPIRED.value]
            + counts[SubscriptionStatus.TRIAL_EXPIRED.value],
            "expiring_soon_tenants": counts[SubscriptionStatus.EXPIRING.value],
            "suspended_tenants": counts[SubscriptionStatus.SUSPENDED.value],
            "exempt_tenants": exempt,
            "renewals_this_month": renewals,
            "new_paid_tenants_this_month": new_paid,
            "pending_payments": pending,
            "payments_requiring_review": review,
            "enforcement_enabled": get_settings().platform_subscriptions_enabled,
            "pilot_tenants": len(_pilot_ids()),
        }

    async def _new_paid_tenants(self, start: datetime | None, end: datetime | None) -> int:
        """Tenants whose FIRST ever revenue payment falls in the window."""
        first = (
            with_platform_billing(
                select(
                    PlatformSubscriptionPayment.tenant_id,
                    func.min(PlatformSubscriptionPayment.applied_at).label("first_paid"),
                )
                .join(Transaction, Transaction.id == PlatformSubscriptionPayment.transaction_id)
                .where(_revenue_condition())
                .group_by(PlatformSubscriptionPayment.tenant_id)
            )
        ).subquery()
        stmt = select(func.count()).select_from(first)
        if start is not None:
            stmt = stmt.where(first.c.first_paid >= start)
        if end is not None:
            stmt = stmt.where(first.c.first_paid < end)
        return int((await self.db.execute(with_platform_billing(stmt))).scalar_one())

    # ============================================================ tenants

    async def list_tenants(
        self,
        *,
        search: str | None,
        status: str | None,
        plan_code: str | None = None,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        now = now or datetime.now(UTC)
        pairs = (
            await self.db.execute(
                select(Tenant, PlatformSubscription)
                .outerjoin(PlatformSubscription, PlatformSubscription.tenant_id == Tenant.id)
                .where(Tenant.status.in_([TenantStatus.ACTIVE.value, TenantStatus.SUSPENDED.value]))
                .order_by(Tenant.name)
            )
        ).all()
        owners = await self._owners({t.id for t, _ in pairs})
        plans = await self._plans_by_code()

        last_paid: dict[UUID, PlatformSubscriptionPayment] = {}
        for p in (
            await self.db.execute(
                with_platform_billing(
                    select(PlatformSubscriptionPayment)
                    .join(Transaction, Transaction.id == PlatformSubscriptionPayment.transaction_id)
                    .where(_revenue_condition())
                    .order_by(PlatformSubscriptionPayment.applied_at.desc())
                )
            )
        ).scalars():
            last_paid.setdefault(p.tenant_id, p)
        last_attempt: dict[UUID, AdminPaymentStatus] = {}
        for p, tx_status in (
            await self.db.execute(
                with_platform_billing(
                    select(PlatformSubscriptionPayment, Transaction.status)
                    .join(Transaction, Transaction.id == PlatformSubscriptionPayment.transaction_id)
                    .order_by(PlatformSubscriptionPayment.created_at.desc())
                )
            )
        ).all():
            if p.tenant_id not in last_attempt:
                last_attempt[p.tenant_id] = admin_payment_status(
                    tx_status, p.applied_at is not None
                )

        needle = (search or "").strip().lower()
        digits = "".join(ch for ch in needle if ch.isdigit())
        wanted = (status or "").strip().upper()
        wanted_plan = (plan_code or "").strip().upper()
        out: list[dict[str, Any]] = []
        for tenant, sub in pairs:
            owner = owners.get(tenant.id)
            phone = (owner.phone if owner else None) or tenant.business_phone
            if needle:
                hay = " ".join(
                    x.lower()
                    for x in (tenant.name, _owner_name(owner) or "", owner.email if owner else "")
                    if x
                )
                phone_digits = "".join(ch for ch in (phone or "") if ch.isdigit())
                if needle not in hay and not (len(digits) >= 4 and digits in phone_digits):
                    continue
            ev = evaluate(sub, tenant_status=tenant.status, now=now)
            row_status = ev.status.value if ev.status else "NONE"
            if wanted:
                if wanted == "EXEMPT":
                    if not ev.exempt:
                        continue
                elif wanted != row_status or (ev.exempt and wanted == "ACTIVE"):
                    continue
            if wanted_plan and (sub is None or (sub.plan_code or "") != wanted_plan):
                continue
            plan = plans.get(sub.plan_code) if sub and sub.plan_code else None
            last = last_paid.get(tenant.id)
            out.append(
                {
                    "tenant_id": tenant.id,
                    "tenant_name": tenant.name,
                    "owner_name": _owner_name(owner),
                    "phone": phone,
                    "status": row_status,
                    "exempt": ev.exempt,
                    "exempt_reason": sub.exempt_reason if sub else None,
                    "billing_enabled": billing_enabled_for(tenant.id),
                    "activation_source": sub.activation_source if sub else None,
                    "plan_code": sub.plan_code if sub else None,
                    "plan_label": plan.label if plan else None,
                    "plan_is_custom": bool(plan and plan.tenant_id),
                    "billing_period_months": plan.duration_months if plan else None,
                    "trial_ends_at": sub.trial_ends_at if sub else None,
                    "current_period_start": sub.current_period_start if sub else None,
                    "current_period_end": sub.current_period_end if sub else None,
                    "days_remaining": ev.days_remaining,
                    "last_payment_at": last.applied_at if last else None,
                    "last_payment_amount_tzs": Decimal(last.amount_tzs) if last else None,
                    "last_payment_status": (
                        last_attempt[tenant.id].value if tenant.id in last_attempt else None
                    ),
                    "scheduled_plan_code": sub.scheduled_plan_code if sub else None,
                    "scheduled_plan_effective_at": (
                        sub.scheduled_plan_effective_at if sub else None
                    ),
                }
            )
        return out

    async def tenant_row(self, tenant_id: UUID) -> dict[str, Any]:
        rows = await self.list_tenants(search=None, status=None)
        match = next((r for r in rows if r["tenant_id"] == tenant_id), None)
        if match is None:
            raise NotFoundError("Approved business not found")
        return match

    async def tenant_detail(
        self, tenant_id: UUID, *, now: datetime | None = None
    ) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        tenant = await self.db.get(Tenant, tenant_id)
        if tenant is None:
            raise NotFoundError("Business not found")
        sub, ev = await self.core.evaluate_tenant(tenant_id, tenant_status=tenant.status, now=now)
        plans = await self._plans_by_code()
        totals = (
            await self.db.execute(
                with_platform_billing(
                    select(
                        func.count(),
                        func.coalesce(func.sum(PlatformSubscriptionPayment.amount_tzs), 0),
                        func.min(PlatformSubscriptionPayment.period_start),
                        func.max(PlatformSubscriptionPayment.applied_at),
                    )
                    .select_from(PlatformSubscriptionPayment)
                    .join(Transaction, Transaction.id == PlatformSubscriptionPayment.transaction_id)
                    .where(PlatformSubscriptionPayment.tenant_id == tenant_id, _revenue_condition())
                )
            )
        ).one()
        payments, _ = await self.list_payments(
            PaymentFilters(tenant_id=tenant_id), limit=20, offset=0
        )
        adjustments = (
            (
                await self.db.execute(
                    select(PlatformSubscriptionAdjustment)
                    .where(PlatformSubscriptionAdjustment.tenant_id == tenant_id)
                    .order_by(PlatformSubscriptionAdjustment.created_at.desc())
                    .limit(50)
                )
            )
            .scalars()
            .all()
        )
        actor_ids = {a.actor_id for a in adjustments if a.actor_id}
        actors: dict[UUID, Profile] = {}
        if actor_ids:
            actors = {
                p.id: p
                for p in (
                    await self.db.execute(select(Profile).where(Profile.id.in_(actor_ids)))
                ).scalars()
            }
        views = {v.code: v for v in plan_views(list(plans.values()))}
        custom = [
            self._plan_admin_row(p, views[p.code], tenant_name=tenant.name)
            for p in plans.values()
            if p.tenant_id == tenant_id
        ]
        plan = plans.get(sub.plan_code) if sub and sub.plan_code else None
        scheduled = plans.get(sub.scheduled_plan_code) if sub and sub.scheduled_plan_code else None
        next_expiry = None
        if ev.status is not None and not ev.exempt:
            next_expiry = (
                sub.current_period_end
                if sub and sub.current_period_end and sub.current_period_end > now
                else (sub.trial_ends_at if sub else None)
            )
        return {
            "tenant_id": tenant.id,
            "tenant_name": tenant.name,
            "tenant_status": tenant.status,
            "has_subscription": sub is not None,
            "billing_enabled": billing_enabled_for(tenant.id),
            "status": ev.status.value if ev.status else None,
            "access_allowed": ev.access_allowed or not billing_enabled_for(tenant.id),
            "exempt": ev.exempt,
            "exempt_reason": sub.exempt_reason if sub else None,
            "activation_source": sub.activation_source if sub else None,
            "plan_code": sub.plan_code if sub else None,
            "plan_label": plan.label if plan else None,
            "plan_is_custom": bool(plan and plan.tenant_id),
            "trial_started_at": sub.trial_started_at if sub else None,
            "trial_ends_at": sub.trial_ends_at if sub else None,
            "paid_subscription_start": totals[2],
            "current_period_start": sub.current_period_start if sub else None,
            "current_period_end": sub.current_period_end if sub else None,
            "last_payment_at": totals[3],
            "total_payments_count": int(totals[0]),
            "total_payments_tzs": Decimal(totals[1]),
            "next_expiry": next_expiry,
            "days_remaining": ev.days_remaining,
            "scheduled_plan_code": sub.scheduled_plan_code if sub else None,
            "scheduled_plan_label": scheduled.label if scheduled else None,
            "scheduled_plan_effective_at": sub.scheduled_plan_effective_at if sub else None,
            "payments": payments,
            "custom_plans": custom,
            "adjustments": [
                {
                    "id": a.id,
                    "kind": a.kind,
                    "source": a.source,
                    "old_plan_code": a.old_plan_code,
                    "new_plan_code": a.new_plan_code,
                    "old_expiry": a.old_expiry,
                    "new_expiry": a.new_expiry,
                    "old_trial_end": a.old_trial_end,
                    "new_trial_end": a.new_trial_end,
                    "effective_at": a.effective_at,
                    "reason": a.reason,
                    "details": a.details or {},
                    "actor_name": _owner_name(actors.get(a.actor_id)) if a.actor_id else None,
                    "created_at": a.created_at,
                }
                for a in adjustments
            ],
        }

    # ============================================================ payments

    def _payments_query(self, f: PaymentFilters, now: datetime) -> Select[Any]:
        paid_or_created = func.coalesce(
            PlatformSubscriptionPayment.paid_at, PlatformSubscriptionPayment.created_at
        )
        stmt = (
            select(PlatformSubscriptionPayment, Transaction, Tenant)
            .join(Transaction, Transaction.id == PlatformSubscriptionPayment.transaction_id)
            .join(Tenant, Tenant.id == PlatformSubscriptionPayment.tenant_id)
            # Defence in depth: a payment and its transaction share a tenant.
            .where(Transaction.tenant_id == PlatformSubscriptionPayment.tenant_id)
        )
        window = resolve_window(f.period, f.date_from, f.date_to, now)
        if window.start is not None:
            stmt = stmt.where(paid_or_created >= window.start)
        if window.end is not None:
            stmt = stmt.where(paid_or_created < window.end)
        if f.plan_code:
            stmt = stmt.where(PlatformSubscriptionPayment.plan_code == f.plan_code.strip().upper())
        if f.status is not None:
            stmt = stmt.where(_status_condition(f.status))
        if f.tenant_id is not None:
            stmt = stmt.where(PlatformSubscriptionPayment.tenant_id == f.tenant_id)
        if f.provider:
            stmt = stmt.where(Transaction.payment_provider == f.provider.strip())
        needle = (f.search or "").strip()
        if needle:
            like = f"%{needle}%"
            digits = "".join(ch for ch in needle if ch.isdigit())
            owner_match = exists().where(
                Profile.tenant_id == Tenant.id,
                or_(
                    Profile.full_name.ilike(like),
                    Profile.first_name.ilike(like),
                    Profile.last_name.ilike(like),
                    Profile.email.ilike(like),
                ),
            )
            conds = [
                Tenant.name.ilike(like),
                owner_match,
                Transaction.reference.ilike(like),
                Transaction.provider_reference.ilike(like),
                Transaction.collection_transid.ilike(like),
            ]
            if len(digits) >= 4:
                # Phones are stored as 255XXXXXXXXX; match the national part.
                tail = digits[-9:] if len(digits) >= 9 else digits
                conds.append(Transaction.payer_phone.like(f"%{tail}%"))
                conds.append(
                    exists().where(Profile.tenant_id == Tenant.id, Profile.phone.like(f"%{tail}%"))
                )
            stmt = stmt.where(or_(*conds))
        return with_platform_billing(stmt)

    def _payment_row(
        self,
        p: PlatformSubscriptionPayment,
        tx: Transaction,
        tenant: Tenant,
        owner: Profile | None,
    ) -> dict[str, Any]:
        return {
            "id": p.id,
            "tenant_id": tenant.id,
            "tenant_name": tenant.name,
            "owner_name": _owner_name(owner),
            "plan_code": p.plan_code,
            "plan_label": p.plan_label,
            "duration_months": p.duration_months,
            "amount_tzs": Decimal(p.amount_tzs),
            "currency": p.currency,
            "status": admin_payment_status(tx.status, p.applied_at is not None).value,
            "transaction_status": tx.status,
            "provider": tx.payment_provider,
            "provider_reference": tx.provider_reference or tx.collection_transid,
            "reference": tx.reference,
            "phone_masked": _mask_phone(tx.payer_phone),
            "created_at": p.created_at,
            "paid_at": p.paid_at,
            "is_renewal": p.is_renewal,
            "activated_until": p.period_end,
        }

    async def list_payments(
        self,
        f: PaymentFilters,
        *,
        limit: int,
        offset: int,
        now: datetime | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        now = now or datetime.now(UTC)
        base = self._payments_query(f, now)
        # The opt-in is per statement: the outer count needs it too.
        count_stmt = with_platform_billing(select(func.count()).select_from(base.subquery()))
        total = int((await self.db.execute(count_stmt)).scalar_one())
        completed_stmt = with_platform_billing(
            base.with_only_columns(
                func.coalesce(func.sum(PlatformSubscriptionPayment.amount_tzs), 0),
                func.count(),
            ).where(_revenue_condition())
        )
        completed_sum, completed_count = (await self.db.execute(completed_stmt)).one()
        rows = (
            await self.db.execute(
                base.order_by(PlatformSubscriptionPayment.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
        owners = await self._owners({t.id for _, _, t in rows})
        items = [self._payment_row(p, tx, t, owners.get(t.id)) for p, tx, t in rows]
        return items, {
            "total": total,
            "completed_count": int(completed_count),
            "completed_amount_tzs": Decimal(completed_sum),
        }

    async def payment_detail(self, payment_id: UUID) -> dict[str, Any]:
        row = (
            await self.db.execute(
                with_platform_billing(
                    select(PlatformSubscriptionPayment, Transaction, Tenant)
                    .join(Transaction, Transaction.id == PlatformSubscriptionPayment.transaction_id)
                    .join(Tenant, Tenant.id == PlatformSubscriptionPayment.tenant_id)
                    .where(
                        PlatformSubscriptionPayment.id == payment_id,
                        Transaction.tenant_id == PlatformSubscriptionPayment.tenant_id,
                    )
                )
            )
        ).first()
        if row is None:
            raise NotFoundError("Subscription payment not found")
        p, tx, tenant = row
        owners = await self._owners({tenant.id})
        version = (
            await self.db.get(PlatformSubscriptionPlanVersion, p.plan_version_id)
            if p.plan_version_id
            else None
        )
        out = self._payment_row(p, tx, tenant, owners.get(tenant.id))
        out.update(
            {
                "plan_version": version.version if version else None,
                "channel": tx.channel,
                "stk_requested_at": tx.stk_requested_at,
                "completed_at": tx.completed_at,
                "failed_at": tx.failed_at,
                "provider_message": tx.provider_message,
                "applied_at": p.applied_at,
                "subscription_before": p.previous_period_end,
                "subscription_after": p.period_end,
                "period_start": p.period_start,
            }
        )
        return out

    async def recheck_payment(self, payment_id: UUID, actor: AdminActor) -> dict[str, Any]:
        """Asks the provider again (signed order-status query). Never sets a
        status by hand: whatever the provider says is what is recorded."""
        detail = await self.payment_detail(payment_id)
        before = detail["transaction_status"]
        if detail["transaction_status"] in _TX_PENDING + _TX_REVIEW:
            payment = await self.db.get(PlatformSubscriptionPayment, payment_id)
            assert payment is not None
            await self.core.provider.reconcile(transaction_id=payment.transaction_id)
        await write_audit_log(
            self.db,
            tenant_id=detail["tenant_id"],
            actor_id=actor.id,
            action="platform_subscription.payment_rechecked",
            target_type="platform_subscription_payment",
            target_id=payment_id,
            metadata={
                "before": before,
                "request_id": actor.request_id,
                "client_ip": actor.client_ip,
            },
        )
        return await self.payment_detail(payment_id)

    async def export_payments_csv(self, f: PaymentFilters) -> str:
        """No credentials, no secrets, no full phone numbers."""
        rows, _ = await self.list_payments(f, limit=MAX_EXPORT_ROWS, offset=0)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "Tenant",
                "Owner",
                "Plan",
                "Duration (months)",
                "Amount",
                "Currency",
                "Payment date",
                "Created",
                "Provider",
                "Provider reference",
                "Internal reference",
                "Status",
                "Phone (masked)",
                "Subscription activated until",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    _safe_cell(r["tenant_name"]),
                    _safe_cell(r["owner_name"]),
                    _safe_cell(r["plan_label"]),
                    r["duration_months"],
                    f"{r['amount_tzs']:.2f}",
                    r["currency"],
                    _iso(r["paid_at"]) or "",
                    _iso(r["created_at"]) or "",
                    _safe_cell(r["provider"]),
                    _safe_cell(r["provider_reference"]),
                    _safe_cell(r["reference"]),
                    r["status"],
                    _safe_cell(r["phone_masked"]),
                    _iso(r["activated_until"]) or "",
                ]
            )
        return buf.getvalue()

    # ============================================================ revenue

    async def revenue_report(
        self,
        *,
        date_from: date | None,
        date_to: date | None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Only applied payments whose transaction is COMPLETED. Bucketed
        by activation time, in Dar es Salaam months."""
        now = now or datetime.now(UTC)
        if date_to is None:
            date_to = local_today(now)
        if date_from is None:
            date_from = (date_to.replace(day=1) - timedelta(days=330)).replace(day=1)
        window = resolve_window("custom", date_from, date_to, now)
        assert window.start is not None and window.end is not None

        def scoped(stmt: Select[Any]) -> Select[Any]:
            return with_platform_billing(
                stmt.join(Transaction, Transaction.id == PlatformSubscriptionPayment.transaction_id)
                .where(_revenue_condition())
                .where(PlatformSubscriptionPayment.applied_at >= window.start)
                .where(PlatformSubscriptionPayment.applied_at < window.end)
            )

        gross, count, avg_months, renewals = (
            await self.db.execute(
                scoped(
                    select(
                        func.coalesce(func.sum(PlatformSubscriptionPayment.amount_tzs), 0),
                        func.count(),
                        func.avg(PlatformSubscriptionPayment.duration_months),
                        func.count().filter(PlatformSubscriptionPayment.is_renewal.is_(True)),
                    ).select_from(PlatformSubscriptionPayment)
                )
            )
        ).one()
        by_plan = (
            await self.db.execute(
                scoped(
                    select(
                        PlatformSubscriptionPayment.plan_code,
                        func.max(PlatformSubscriptionPayment.plan_label),
                        func.count(),
                        func.sum(PlatformSubscriptionPayment.amount_tzs),
                    )
                    .select_from(PlatformSubscriptionPayment)
                    .group_by(PlatformSubscriptionPayment.plan_code)
                    .order_by(func.sum(PlatformSubscriptionPayment.amount_tzs).desc())
                )
            )
        ).all()
        month = func.to_char(
            func.timezone("Africa/Dar_es_Salaam", PlatformSubscriptionPayment.applied_at),
            "YYYY-MM",
        )
        by_month = (
            await self.db.execute(
                scoped(
                    select(month, func.count(), func.sum(PlatformSubscriptionPayment.amount_tzs))
                    .select_from(PlatformSubscriptionPayment)
                    .group_by(month)
                    .order_by(month)
                )
            )
        ).all()
        return {
            "date_from": date_from,
            "date_to": date_to,
            "gross_revenue_tzs": Decimal(gross),
            "payments_count": int(count),
            "new_paid_tenants": await self._new_paid_tenants(window.start, window.end),
            "renewals": int(renewals),
            "average_paid_duration_months": (
                Decimal(avg_months).quantize(Decimal("0.01")) if avg_months is not None else None
            ),
            "by_plan": [
                {
                    "plan_code": code,
                    "plan_label": label,
                    "payments": int(n),
                    "revenue_tzs": Decimal(total),
                }
                for code, label, n, total in by_plan
            ],
            "by_month": [
                {"month": m, "payments": int(n), "revenue_tzs": Decimal(total)}
                for m, n, total in by_month
            ],
        }

    # ============================================================ plans

    def _plan_admin_row(
        self,
        plan: PlatformSubscriptionPlan,
        view: Any,
        *,
        tenant_name: str | None = None,
        purchases: int = 0,
    ) -> dict[str, Any]:
        if plan.archived_at is not None:
            status = "ARCHIVED"
        else:
            status = "ACTIVE" if plan.is_active else "INACTIVE"
        return {
            "id": plan.id,
            "code": plan.code,
            "label": plan.label,
            "duration_months": plan.duration_months,
            "price_tzs": view.price_tzs,
            "normal_price_tzs": view.normal_price_tzs,
            "normal_price_explicit": plan.normal_price_tzs is not None,
            "savings_tzs": view.savings_tzs,
            "monthly_equivalent_tzs": view.monthly_equivalent_tzs,
            "promotion_label": plan.promotion_label,
            "status": status,
            "is_active": plan.is_active,
            "sort_order": plan.sort_order,
            "current_version": plan.current_version,
            "is_custom": plan.tenant_id is not None,
            "tenant_id": plan.tenant_id,
            "tenant_name": tenant_name,
            "internal_note": plan.internal_note,
            "purchases": purchases,
            "archived_at": plan.archived_at,
            "updated_at": plan.updated_at,
        }

    async def list_plans(self, *, include_archived: bool = True) -> list[dict[str, Any]]:
        plans = list((await self.db.execute(select(PlatformSubscriptionPlan))).scalars().all())
        # The savings baseline inside plan_views is the public 1-month plan.
        views = {v.code: v for v in plan_views(plans)}
        purchases: dict[str, int] = {
            code: int(n)
            for code, n in (
                await self.db.execute(
                    with_platform_billing(
                        select(PlatformSubscriptionPayment.plan_code, func.count())
                        .join(
                            Transaction,
                            Transaction.id == PlatformSubscriptionPayment.transaction_id,
                        )
                        .where(_revenue_condition())
                        .group_by(PlatformSubscriptionPayment.plan_code)
                    )
                )
            ).all()
        }
        tenant_names: dict[UUID, str] = {}
        custom_ids = {p.tenant_id for p in plans if p.tenant_id}
        if custom_ids:
            tenant_names = {
                tid: name
                for tid, name in (
                    await self.db.execute(
                        select(Tenant.id, Tenant.name).where(Tenant.id.in_(custom_ids))
                    )
                ).all()
            }
        rows = [
            self._plan_admin_row(
                p,
                views[p.code],
                tenant_name=tenant_names.get(p.tenant_id) if p.tenant_id else None,
                purchases=int(purchases.get(p.code, 0)),
            )
            for p in plans
            if include_archived or p.archived_at is None
        ]
        rows.sort(key=lambda r: (r["is_custom"], r["status"] == "ARCHIVED", r["sort_order"]))
        return rows

    async def plan_history(self, code: str) -> list[dict[str, Any]]:
        plan = await self._plan_by_code(code)
        versions = (
            (
                await self.db.execute(
                    select(PlatformSubscriptionPlanVersion)
                    .where(PlatformSubscriptionPlanVersion.plan_id == plan.id)
                    .order_by(PlatformSubscriptionPlanVersion.version.desc())
                )
            )
            .scalars()
            .all()
        )
        counts: dict[UUID | None, int] = {
            vid: int(n)
            for vid, n in (
                await self.db.execute(
                    with_platform_billing(
                        select(PlatformSubscriptionPayment.plan_version_id, func.count())
                        .join(
                            Transaction,
                            Transaction.id == PlatformSubscriptionPayment.transaction_id,
                        )
                        .where(PlatformSubscriptionPayment.plan_id == plan.id, _revenue_condition())
                        .group_by(PlatformSubscriptionPayment.plan_version_id)
                    )
                )
            ).all()
        }
        return [
            {
                "version": v.version,
                "label": v.label,
                "duration_months": v.duration_months,
                "price_tzs": Decimal(v.price_tzs),
                "normal_price_tzs": (
                    Decimal(v.normal_price_tzs) if v.normal_price_tzs is not None else None
                ),
                "promotion_label": v.promotion_label,
                "effective_from": v.effective_from,
                "effective_to": v.effective_to,
                "change_reason": v.change_reason,
                "purchases": int(counts.get(v.id, 0)),
            }
            for v in versions
        ]

    async def _plan_by_code(
        self, code: str, *, for_update: bool = False
    ) -> PlatformSubscriptionPlan:
        stmt = select(PlatformSubscriptionPlan).where(
            PlatformSubscriptionPlan.code == code.strip().upper()
        )
        if for_update:
            stmt = stmt.with_for_update()
        plan = (await self.db.execute(stmt)).scalar_one_or_none()
        if plan is None:
            raise NotFoundError("Plan not found")
        return plan

    async def _write_version(
        self, plan: PlatformSubscriptionPlan, *, actor: AdminActor, reason: str, now: datetime
    ) -> None:
        self.db.add(
            PlatformSubscriptionPlanVersion(
                plan_id=plan.id,
                version=plan.current_version,
                label=plan.label,
                duration_months=plan.duration_months,
                price_tzs=str(plan.price_tzs),
                normal_price_tzs=(
                    str(plan.normal_price_tzs) if plan.normal_price_tzs is not None else None
                ),
                promotion_label=plan.promotion_label,
                effective_from=now,
                changed_by=actor.id,
                change_reason=reason,
            )
        )
        await self.db.flush()

    @staticmethod
    def _validate_prices(price: Decimal, normal: Decimal | None) -> None:
        if price <= 0 or price != price.quantize(Decimal("0.01")):
            raise DomainValidationError("Price must be a positive TZS amount")
        if normal is not None and normal < price:
            raise DomainValidationError("The normal price cannot be lower than the offer price")

    async def _audit_plan(
        self,
        plan: PlatformSubscriptionPlan,
        action: str,
        actor: AdminActor,
        metadata: dict[str, Any],
    ) -> None:
        await write_audit_log(
            self.db,
            tenant_id=plan.tenant_id,
            actor_id=actor.id,
            action=action,
            target_type="platform_subscription_plan",
            target_id=plan.id,
            metadata={
                "code": plan.code,
                **metadata,
                "request_id": actor.request_id,
                "client_ip": actor.client_ip,
            },
        )

    @staticmethod
    def _plan_snapshot(plan: PlatformSubscriptionPlan) -> dict[str, Any]:
        return {
            "label": plan.label,
            "price_tzs": str(plan.price_tzs),
            "normal_price_tzs": (
                str(plan.normal_price_tzs) if plan.normal_price_tzs is not None else None
            ),
            "promotion_label": plan.promotion_label,
            "sort_order": plan.sort_order,
            "is_active": plan.is_active,
            "version": plan.current_version,
        }

    async def create_plan(
        self,
        *,
        actor: AdminActor,
        code: str | None,
        label: str,
        duration_months: int,
        price_tzs: Decimal,
        normal_price_tzs: Decimal | None,
        promotion_label: str | None,
        sort_order: int,
        is_active: bool,
        reason: str,
        tenant_id: UUID | None = None,
        internal_note: str | None = None,
    ) -> PlatformSubscriptionPlan:
        """A new plan (or a new duration: durations of existing plans never
        change). A custom plan belongs to one tenant and needs the override
        permission."""
        if tenant_id is not None:
            actor.require(PlatformPermission.SUBSCRIPTIONS_OVERRIDE)
            await self._tenant(tenant_id)
        else:
            actor.require(PlatformPermission.PLANS_MANAGE)
        reason = _reason(reason)
        if not 1 <= duration_months <= 36:
            raise DomainValidationError("Duration must be between 1 and 36 months")
        self._validate_prices(price_tzs, normal_price_tzs)
        if code:
            code = code.strip().upper()
            if not 3 <= len(code) <= 32 or not set(code) <= PLAN_CODE_ALPHABET:
                raise DomainValidationError(
                    "Plan code: 3-32 characters, letters, digits, '-' or '_'"
                )
        else:
            if tenant_id is None:
                raise DomainValidationError("A plan code is required")
            code = f"CUSTOM-{str(tenant_id)[:8].upper()}-{duration_months}M"
            suffix = 1
            base = code
            while (
                await self.db.execute(
                    select(func.count()).where(PlatformSubscriptionPlan.code == code)
                )
            ).scalar_one():
                suffix += 1
                code = f"{base}-{suffix}"
        if (
            await self.db.execute(select(func.count()).where(PlatformSubscriptionPlan.code == code))
        ).scalar_one():
            raise ConflictError("A plan with this code already exists")
        now = datetime.now(UTC)
        plan = PlatformSubscriptionPlan(
            code=code,
            label=label.strip(),
            duration_months=duration_months,
            price_tzs=str(price_tzs),
            normal_price_tzs=str(normal_price_tzs) if normal_price_tzs is not None else None,
            promotion_label=(promotion_label or "").strip() or None,
            is_active=is_active,
            sort_order=sort_order,
            tenant_id=tenant_id,
            internal_note=(internal_note or "").strip() or None,
            current_version=1,
            created_by=actor.id,
            updated_by=actor.id,
        )
        self.db.add(plan)
        await self.db.flush()
        await self._write_version(plan, actor=actor, reason=reason, now=now)
        await self._audit_plan(
            plan,
            "platform_plan.created",
            actor,
            {
                "reason": reason,
                "after": self._plan_snapshot(plan),
                "duration_months": duration_months,
                "custom_for_tenant": str(tenant_id) if tenant_id else None,
            },
        )
        return plan

    async def update_plan(
        self,
        *,
        actor: AdminActor,
        code: str,
        reason: str | None,
        label: str | None = None,
        price_tzs: Decimal | None = None,
        normal_price_tzs: Decimal | None = None,
        clear_normal_price: bool = False,
        promotion_label: str | None = None,
        clear_promotion: bool = False,
        sort_order: int | None = None,
        internal_note: str | None = None,
    ) -> PlatformSubscriptionPlan:
        """Edits that affect what a FUTURE buyer sees and pays. A priced
        field change closes the current version and opens a new one;
        existing payments keep the version they bought. Duration is not
        editable (create a new plan instead)."""
        plan = await self._plan_by_code(code, for_update=True)
        actor.require(
            PlatformPermission.SUBSCRIPTIONS_OVERRIDE
            if plan.tenant_id is not None
            else PlatformPermission.PLANS_MANAGE
        )
        if plan.archived_at is not None:
            raise DomainValidationError("An archived plan cannot be edited")
        before = self._plan_snapshot(plan)
        new_label = label.strip() if label is not None else plan.label
        new_price = price_tzs if price_tzs is not None else Decimal(plan.price_tzs)
        if clear_normal_price:
            new_normal: Decimal | None = None
        elif normal_price_tzs is not None:
            new_normal = normal_price_tzs
        else:
            new_normal = (
                Decimal(plan.normal_price_tzs) if plan.normal_price_tzs is not None else None
            )
        if clear_promotion:
            new_promo: str | None = None
        elif promotion_label is not None:
            new_promo = promotion_label.strip() or None
        else:
            new_promo = plan.promotion_label
        self._validate_prices(new_price, new_normal)
        old_normal = Decimal(plan.normal_price_tzs) if plan.normal_price_tzs is not None else None
        versioned = (
            new_label != plan.label
            or new_price != Decimal(plan.price_tzs)
            or new_normal != old_normal
            or new_promo != plan.promotion_label
        )
        if not versioned and sort_order is None and internal_note is None:
            raise DomainValidationError("Nothing to change")
        clean_reason = _reason(reason) if versioned else (reason or "").strip() or None
        now = datetime.now(UTC)
        if versioned:
            current = (
                await self.db.execute(
                    select(PlatformSubscriptionPlanVersion)
                    .where(
                        PlatformSubscriptionPlanVersion.plan_id == plan.id,
                        PlatformSubscriptionPlanVersion.effective_to.is_(None),
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if current is not None:
                current.effective_to = now
            plan.label = new_label
            plan.price_tzs = str(new_price)
            plan.normal_price_tzs = str(new_normal) if new_normal is not None else None
            plan.promotion_label = new_promo
            plan.current_version = plan.current_version + 1
        if sort_order is not None:
            plan.sort_order = sort_order
        if internal_note is not None:
            if plan.tenant_id is None:
                raise DomainValidationError("Only custom plans carry an internal note")
            plan.internal_note = internal_note.strip() or None
        plan.updated_by = actor.id
        await self.db.flush()
        if versioned:
            assert clean_reason is not None
            await self._write_version(plan, actor=actor, reason=clean_reason, now=now)
        price_changed = before["price_tzs"] != str(plan.price_tzs) or (
            before["normal_price_tzs"]
            != (str(plan.normal_price_tzs) if plan.normal_price_tzs else None)
        )
        await self._audit_plan(
            plan,
            "platform_plan.price_changed" if price_changed else "platform_plan.updated",
            actor,
            {"reason": clean_reason, "before": before, "after": self._plan_snapshot(plan)},
        )
        return plan

    async def _ensure_public_plan_remains(self, plan: PlatformSubscriptionPlan) -> None:
        if plan.tenant_id is not None:
            return
        others = (
            await self.db.execute(
                select(func.count()).where(
                    PlatformSubscriptionPlan.is_active.is_(True),
                    PlatformSubscriptionPlan.tenant_id.is_(None),
                    PlatformSubscriptionPlan.id != plan.id,
                )
            )
        ).scalar_one()
        if int(others) == 0:
            raise DomainValidationError("At least one public plan must stay available")

    async def set_plan_active(
        self, *, actor: AdminActor, code: str, active: bool, reason: str
    ) -> PlatformSubscriptionPlan:
        """Deactivated: cannot be bought. Tenants already on it keep their
        coverage until it ends (nothing about their subscription changes)."""
        plan = await self._plan_by_code(code, for_update=True)
        actor.require(
            PlatformPermission.SUBSCRIPTIONS_OVERRIDE
            if plan.tenant_id is not None
            else PlatformPermission.PLANS_MANAGE
        )
        reason = _reason(reason)
        if plan.archived_at is not None:
            raise DomainValidationError("An archived plan cannot be reactivated")
        if plan.is_active == active:
            raise DomainValidationError(
                "This plan is already active" if active else "This plan is already inactive"
            )
        if not active:
            await self._ensure_public_plan_remains(plan)
        plan.is_active = active
        plan.updated_by = actor.id
        await self.db.flush()
        await self._audit_plan(
            plan,
            "platform_plan.activated" if active else "platform_plan.deactivated",
            actor,
            {"reason": reason},
        )
        return plan

    async def archive_plan(
        self, *, actor: AdminActor, code: str, reason: str
    ) -> PlatformSubscriptionPlan:
        """The only "delete": plans are never hard-deleted once they exist
        in history (payments reference them with NO ACTION keys)."""
        plan = await self._plan_by_code(code, for_update=True)
        actor.require(
            PlatformPermission.SUBSCRIPTIONS_OVERRIDE
            if plan.tenant_id is not None
            else PlatformPermission.PLANS_MANAGE
        )
        reason = _reason(reason)
        if plan.archived_at is not None:
            raise DomainValidationError("This plan is already archived")
        if plan.is_active:
            await self._ensure_public_plan_remains(plan)
        plan.is_active = False
        plan.archived_at = datetime.now(UTC)
        plan.updated_by = actor.id
        await self.db.flush()
        await self._audit_plan(plan, "platform_plan.archived", actor, {"reason": reason})
        return plan

    # ============================================================ tenant overrides

    async def _record(
        self,
        *,
        actor: AdminActor,
        sub: PlatformSubscription,
        kind: str,
        source: str,
        reason: str,
        audit_action: str,
        before: dict[str, Any],
        effective_at: datetime | None = None,
        details: dict[str, Any] | None = None,
        notify: frozenset[str] = frozenset(),
        notify_in_app: bool = True,
    ) -> PlatformSubscriptionAdjustment:
        """One immutable adjustment row + one audit entry + the tenant
        notification, all in the caller's transaction."""
        adj = PlatformSubscriptionAdjustment(
            tenant_id=sub.tenant_id,
            subscription_id=sub.id,
            kind=kind,
            source=source,
            old_plan_code=before.get("plan_code"),
            new_plan_code=sub.plan_code if kind != "SCHEDULE_PLAN" else sub.scheduled_plan_code,
            old_expiry=before.get("current_period_end"),
            new_expiry=sub.current_period_end,
            old_trial_end=before.get("trial_ends_at"),
            new_trial_end=sub.trial_ends_at,
            effective_at=effective_at,
            reason=reason,
            details=details or {},
            tenant_notified=notify_in_app,
            actor_id=actor.id,
            request_id=actor.request_id,
            client_ip=actor.client_ip,
        )
        self.db.add(adj)
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=sub.tenant_id,
            actor_id=actor.id,
            action=audit_action,
            target_type="platform_subscription",
            target_id=sub.id,
            metadata={
                "adjustment_id": str(adj.id),
                "kind": kind,
                "source": source,
                "reason": reason,
                "old_plan": adj.old_plan_code,
                "new_plan": adj.new_plan_code,
                "old_expiry": _iso(adj.old_expiry),
                "new_expiry": _iso(adj.new_expiry),
                "old_trial_end": _iso(adj.old_trial_end),
                "new_trial_end": _iso(adj.new_trial_end),
                "effective_at": _iso(effective_at),
                **(details or {}),
                "request_id": actor.request_id,
                "client_ip": actor.client_ip,
            },
        )
        if notify:
            tenant = await self.db.get(Tenant, sub.tenant_id)
            plans = await self._plans_by_code()
            plan = plans.get(sub.plan_code) if sub.plan_code else None
            expiry = sub.current_period_end or sub.trial_ends_at
            if tenant is not None and plan is not None and expiry is not None:
                values = {
                    "plan": plan.label,
                    "expiry": format_local_date(expiry),
                    "date": format_local_date(expiry),
                }
                await self.core._notify(
                    tenant=tenant,
                    kind="subscription_updated",
                    anchor=str(adj.id),
                    values=values,
                    sms_event=SUBSCRIPTION_UPDATED,
                    subject_id=sub.id,
                    channels=notify,
                )
        return adj

    @staticmethod
    def _before(sub: PlatformSubscription) -> dict[str, Any]:
        return {
            "plan_code": sub.plan_code,
            "current_period_end": sub.current_period_end,
            "trial_ends_at": sub.trial_ends_at,
        }

    async def _refresh_status(self, sub: PlatformSubscription, now: datetime) -> None:
        tenant = await self.db.get(Tenant, sub.tenant_id)
        sub.status = _persisted_status(
            evaluate(sub, tenant_status=tenant.status if tenant else None, now=now)
        )
        await self.db.flush()

    @staticmethod
    def _guard_shortening(
        sub: PlatformSubscription,
        new_end: datetime,
        *,
        actor: AdminActor,
        acknowledged: bool,
        now: datetime,
    ) -> bool:
        """Never shorten active coverage silently. Returns True when the
        change shortens it (recorded in the adjustment details)."""
        current = sub.current_period_end
        if current is None or current <= now or new_end >= current:
            return False
        if not acknowledged:
            raise ApiError(
                code="shortens_paid_time",
                message=(
                    "The new expiry is earlier than the current expiry "
                    f"({format_local_date(current)}). Confirm that you intend to shorten it."
                ),
                status_code=409,
            )
        actor.require(PlatformPermission.SUBSCRIPTIONS_OVERRIDE)
        return True

    @staticmethod
    def _refuse_exempt(sub: PlatformSubscription) -> None:
        if sub.access_exempt:
            raise DomainValidationError(
                "This business has legacy full access. Start its trial or activate it first."
            )

    async def change_plan(
        self,
        *,
        actor: AdminActor,
        tenant_id: UUID,
        mode: str,
        plan_code: str,
        reason: str,
        source: str,
        effective_date: date | None,
        expiry_mode: str,
        custom_expiry: date | None,
        acknowledge_shortening: bool,
        notify: frozenset[str],
    ) -> PlatformSubscription:
        """A. SCHEDULE: the plan changes later (default: at the end of the
        current entitlement); dates are untouched.
        B. IMMEDIATE / C. CORRECTION: the plan changes now, and the expiry is
        KEEP (unchanged), RECALCULATE (effective date + plan duration) or
        CUSTOM (an explicit date). Never touches a payment row."""
        actor.require(PlatformPermission.SUBSCRIPTIONS_MANAGE)
        reason = _reason(reason)
        source = _source(source)
        mode = mode.upper()
        expiry_mode = expiry_mode.upper()
        if mode not in ("SCHEDULE", "IMMEDIATE", "CORRECTION"):
            raise DomainValidationError("Unknown change mode")
        await self._tenant(tenant_id)
        sub = await self._locked_sub(tenant_id)
        self._refuse_exempt(sub)
        now = datetime.now(UTC)
        plan = await self._plan_for_tenant(
            plan_code, tenant_id, allow_inactive=(mode == "CORRECTION")
        )
        if plan.tenant_id is not None:
            actor.require(PlatformPermission.SUBSCRIPTIONS_OVERRIDE)
        before = self._before(sub)

        if mode == "SCHEDULE":
            if effective_date is not None:
                effective_at = start_of_local_day(effective_date)
            else:
                end = sub.current_period_end or sub.trial_ends_at
                if end is None or end <= now:
                    raise DomainValidationError(
                        "This business has no current period. Choose an effective date."
                    )
                effective_at = end
            if effective_at <= now:
                raise DomainValidationError("A scheduled change must start in the future")
            if plan.code == sub.plan_code:
                raise DomainValidationError("This business is already on this plan")
            sub.scheduled_plan_code = plan.code
            sub.scheduled_plan_effective_at = effective_at
            await self.db.flush()
            await self._record(
                actor=actor,
                sub=sub,
                kind="SCHEDULE_PLAN",
                source=source,
                reason=reason,
                audit_action="platform_subscription.plan_change_scheduled",
                before=before,
                effective_at=effective_at,
                details={"mode": mode},
                # Nothing about the tenant's access changes yet: in-app only.
                notify=frozenset(),
            )
            return sub

        if expiry_mode not in ("KEEP", "RECALCULATE", "CUSTOM"):
            raise DomainValidationError("Choose how the expiry should be handled")
        if effective_date is None or effective_date >= local_today(now):
            if effective_date is not None and effective_date > local_today(now):
                raise DomainValidationError(
                    "An immediate change starts today. Schedule it to start later."
                )
            start = now
        else:
            if mode != "CORRECTION":
                raise DomainValidationError("Only a correction may be backdated")
            start = start_of_local_day(effective_date)

        shortened = False
        if expiry_mode == "KEEP":
            if sub.current_period_end is None:
                raise DomainValidationError(
                    "This business has no paid period to keep. Recalculate or set the expiry."
                )
        else:
            if expiry_mode == "RECALCULATE":
                new_end = add_months(start, plan.duration_months)
            else:
                if custom_expiry is None:
                    raise DomainValidationError("Choose the new expiry date")
                new_end = end_of_local_day(custom_expiry)
            if new_end <= start:
                raise DomainValidationError("The expiry must be after the effective date")
            shortened = self._guard_shortening(
                sub, new_end, actor=actor, acknowledged=acknowledge_shortening, now=now
            )
            sub.current_period_start = start
            sub.current_period_end = new_end
        sub.plan_code = plan.code
        sub.activation_source = source
        sub.scheduled_plan_code = None
        sub.scheduled_plan_effective_at = None
        await self._refresh_status(sub, now)
        await self._record(
            actor=actor,
            sub=sub,
            kind="CORRECTION" if mode == "CORRECTION" else "CHANGE_PLAN",
            source=source,
            reason=reason,
            audit_action="platform_subscription.plan_changed",
            before=before,
            effective_at=start,
            details={"mode": mode, "expiry_mode": expiry_mode, "shortened": shortened},
            notify=notify,
        )
        return sub

    async def cancel_scheduled_plan(
        self, *, actor: AdminActor, tenant_id: UUID, reason: str
    ) -> PlatformSubscription:
        actor.require(PlatformPermission.SUBSCRIPTIONS_MANAGE)
        reason = _reason(reason)
        sub = await self._locked_sub(tenant_id)
        if not sub.scheduled_plan_code:
            raise DomainValidationError("No plan change is scheduled")
        before = self._before(sub)
        cancelled = sub.scheduled_plan_code
        effective = sub.scheduled_plan_effective_at
        sub.scheduled_plan_code = None
        sub.scheduled_plan_effective_at = None
        await self.db.flush()
        await self._record(
            actor=actor,
            sub=sub,
            kind="CANCEL_SCHEDULE",
            source=ActivationSource.ADMIN_OVERRIDE.value,
            reason=reason,
            audit_action="platform_subscription.plan_change_cancelled",
            before=before,
            effective_at=effective,
            details={"cancelled_plan": cancelled},
            notify_in_app=False,
        )
        return sub

    async def extend(
        self,
        *,
        actor: AdminActor,
        tenant_id: UUID,
        days: int | None,
        months: int | None,
        until: date | None,
        reason: str,
        source: str,
        notify: frozenset[str],
    ) -> PlatformSubscription:
        """+N days / +N months / until a date. Extends the paid period if
        the tenant has one, otherwise the trial, from the later of its
        current end and now. Never shortens (that is set_expiry)."""
        actor.require(PlatformPermission.SUBSCRIPTIONS_MANAGE)
        reason = _reason(reason)
        source = _source(source)
        given = [x for x in (days, months, until) if x is not None]
        if len(given) != 1:
            raise DomainValidationError("Choose days, months or a date")
        if days is not None and not 1 <= days <= 366:
            raise DomainValidationError("Extension must be between 1 and 366 days")
        if months is not None and not 1 <= months <= 24:
            raise DomainValidationError("Extension must be between 1 and 24 months")
        sub = await self._locked_sub(tenant_id)
        self._refuse_exempt(sub)
        now = datetime.now(UTC)
        before = self._before(sub)
        paid = sub.current_period_end is not None
        current = (sub.current_period_end if paid else sub.trial_ends_at) or now
        base = max(current, now)
        if days is not None:
            new_end = base + timedelta(days=days)
        elif months is not None:
            new_end = add_months(base, months)
        else:
            assert until is not None
            new_end = end_of_local_day(until)
            if new_end <= base:
                raise DomainValidationError(
                    "The new date must be after the current expiry. Use Set expiry to shorten."
                )
        if paid:
            sub.current_period_end = new_end
            sub.activation_source = source
        else:
            sub.trial_ends_at = new_end
        await self._refresh_status(sub, now)
        await self._record(
            actor=actor,
            sub=sub,
            kind="EXTEND",
            source=source,
            reason=reason,
            audit_action="platform_subscription.manual_extension",
            before=before,
            details={
                "field": "current_period_end" if paid else "trial_ends_at",
                "days": days,
                "months": months,
                "until": until.isoformat() if until else None,
            },
            notify=notify,
        )
        return sub

    async def activate(
        self,
        *,
        actor: AdminActor,
        tenant_id: UUID,
        plan_code: str,
        until: date | None,
        months: int | None,
        category: str,
        reason: str,
        end_legacy_access: bool,
        acknowledge_shortening: bool,
        notify: frozenset[str],
    ) -> PlatformSubscription:
        """Paid-level access WITHOUT a payment (promotion, support correction,
        complimentary period, test tenant). Marked ADMIN_OVERRIDE or
        PROMOTION; no transaction or payment row is ever created."""
        actor.require(PlatformPermission.SUBSCRIPTIONS_OVERRIDE)
        reason = _reason(reason)
        category = category.upper()
        if category not in ("PROMOTION", "SUPPORT_CORRECTION", "COMPLIMENTARY", "TEST"):
            raise DomainValidationError("Choose why this business is being activated")
        if (until is None) == (months is None):
            raise DomainValidationError("Choose an end date or a number of months")
        await self._tenant(tenant_id)
        sub = await self.core.get(tenant_id, for_update=True)
        if sub is None:
            sub = PlatformSubscription(tenant_id=tenant_id, status=SubscriptionStatus.ACTIVE.value)
            self.db.add(sub)
            await self.db.flush()
        if sub.access_exempt and not end_legacy_access:
            raise DomainValidationError(
                "This business has legacy full access. Confirm that activation ends it."
            )
        plan = await self._plan_for_tenant(plan_code, tenant_id, allow_inactive=True)
        now = datetime.now(UTC)
        before = self._before(sub)
        if months is not None:
            if not 1 <= months <= 36:
                raise DomainValidationError("Months must be between 1 and 36")
            new_end = add_months(now, months)
        else:
            assert until is not None
            new_end = end_of_local_day(until)
        if new_end <= now:
            raise DomainValidationError("The end date must be in the future")
        shortened = self._guard_shortening(
            sub, new_end, actor=actor, acknowledged=acknowledge_shortening, now=now
        )
        was_exempt = sub.access_exempt
        source = (
            ActivationSource.PROMOTION.value
            if category == "PROMOTION"
            else ActivationSource.ADMIN_OVERRIDE.value
        )
        sub.access_exempt = False
        sub.exempt_reason = None
        sub.plan_code = plan.code
        if sub.current_period_end is None or sub.current_period_end <= now:
            sub.current_period_start = now
        sub.current_period_end = new_end
        sub.activation_source = source
        sub.scheduled_plan_code = None
        sub.scheduled_plan_effective_at = None
        await self._refresh_status(sub, now)
        await self._record(
            actor=actor,
            sub=sub,
            kind="ACTIVATE",
            source=source,
            reason=reason,
            audit_action="platform_subscription.manual_activation",
            before=before,
            effective_at=now,
            details={
                "category": category,
                "ended_legacy_access": was_exempt,
                "shortened": shortened,
                "payment_created": False,
            },
            notify=notify,
        )
        return sub

    async def set_expiry(
        self,
        *,
        actor: AdminActor,
        tenant_id: UUID,
        expiry: date,
        reason: str,
        acknowledge_shortening: bool,
        notify: frozenset[str],
    ) -> PlatformSubscription:
        actor.require(PlatformPermission.SUBSCRIPTIONS_MANAGE)
        reason = _reason(reason)
        sub = await self._locked_sub(tenant_id)
        self._refuse_exempt(sub)
        now = datetime.now(UTC)
        before = self._before(sub)
        new_end = end_of_local_day(expiry)
        paid = sub.current_period_end is not None
        if paid:
            shortened = self._guard_shortening(
                sub, new_end, actor=actor, acknowledged=acknowledge_shortening, now=now
            )
            sub.current_period_end = new_end
            sub.activation_source = ActivationSource.ADMIN_OVERRIDE.value
        else:
            current_trial = sub.trial_ends_at
            shortened = bool(current_trial and current_trial > now and new_end < current_trial)
            if shortened and not acknowledge_shortening:
                raise ApiError(
                    code="shortens_paid_time",
                    message="The new date is earlier than the current trial end. Confirm it.",
                    status_code=409,
                )
            sub.trial_ends_at = new_end
        await self._refresh_status(sub, now)
        await self._record(
            actor=actor,
            sub=sub,
            kind="SET_EXPIRY",
            source=ActivationSource.ADMIN_OVERRIDE.value,
            reason=reason,
            audit_action="platform_subscription.manual_expiry",
            before=before,
            details={
                "field": "current_period_end" if paid else "trial_ends_at",
                "shortened": shortened,
            },
            notify=notify,
        )
        return sub

    async def start_trial(
        self, *, actor: AdminActor, tenant_id: UUID, reason: str
    ) -> PlatformSubscription:
        """Moves a legacy/exempt tenant onto billing: a fresh trial from now.
        The only way an exempt tenant becomes lockable without activation."""
        actor.require(PlatformPermission.SUBSCRIPTIONS_MANAGE)
        reason = _reason(reason)
        tenant = await self._tenant(tenant_id)
        sub = await self.core.get(tenant_id, for_update=True)
        if sub is None:
            sub = PlatformSubscription(tenant_id=tenant_id, status=SubscriptionStatus.TRIAL.value)
            self.db.add(sub)
        elif not sub.access_exempt:
            raise DomainValidationError("This business is already on platform billing")
        now = datetime.now(UTC)
        before = self._before(sub)
        sub.access_exempt = False
        sub.exempt_reason = None
        sub.trial_started_at = now
        sub.trial_ends_at = now + timedelta(days=get_settings().platform_subscription_trial_days)
        sub.activation_source = ActivationSource.TRIAL.value
        sub.status = _persisted_status(evaluate(sub, tenant_status=tenant.status, now=now))
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor.id,
            action="platform_subscription.trial_started",
            target_type="platform_subscription",
            target_id=sub.id,
            metadata={
                "manual": True,
                "reason": reason,
                "trial_ends_at": sub.trial_ends_at.isoformat(),
                "request_id": actor.request_id,
                "client_ip": actor.client_ip,
            },
        )
        self.db.add(
            PlatformSubscriptionAdjustment(
                tenant_id=tenant_id,
                subscription_id=sub.id,
                kind="START_TRIAL",
                source=ActivationSource.ADMIN_OVERRIDE.value,
                old_plan_code=before["plan_code"],
                new_plan_code=sub.plan_code,
                old_expiry=before["current_period_end"],
                new_expiry=sub.current_period_end,
                old_trial_end=before["trial_ends_at"],
                new_trial_end=sub.trial_ends_at,
                effective_at=now,
                reason=reason,
                details={},
                tenant_notified=False,
                actor_id=actor.id,
                request_id=actor.request_id,
                client_ip=actor.client_ip,
            )
        )
        await self.db.flush()
        return sub

    async def assign_custom_plan(
        self,
        *,
        actor: AdminActor,
        tenant_id: UUID,
        label: str,
        duration_months: int,
        price_tzs: Decimal,
        internal_note: str | None,
        reason: str,
        activate_until: date | None,
        acknowledge_shortening: bool,
        notify: frozenset[str],
    ) -> tuple[PlatformSubscriptionPlan, PlatformSubscription | None]:
        """A negotiated plan only this tenant can see and buy. With
        `activate_until`, also grants coverage until that date WITHOUT a
        payment (an ADMIN_OVERRIDE activation, recorded as such)."""
        actor.require(PlatformPermission.SUBSCRIPTIONS_OVERRIDE)
        plan = await self.create_plan(
            actor=actor,
            code=None,
            label=label,
            duration_months=duration_months,
            price_tzs=price_tzs,
            normal_price_tzs=None,
            promotion_label=None,
            sort_order=1000,
            is_active=True,
            reason=reason,
            tenant_id=tenant_id,
            internal_note=internal_note,
        )
        sub = await self.core.get(tenant_id, for_update=True)
        if activate_until is not None:
            sub = await self.activate(
                actor=actor,
                tenant_id=tenant_id,
                plan_code=plan.code,
                until=activate_until,
                months=None,
                category="SUPPORT_CORRECTION",
                reason=reason,
                end_legacy_access=True,
                acknowledge_shortening=acknowledge_shortening,
                notify=notify,
            )
        elif sub is not None and not sub.access_exempt:
            # The tenant's next purchase defaults to its negotiated plan.
            before = self._before(sub)
            effective = sub.current_period_end or sub.trial_ends_at
            now = datetime.now(UTC)
            if effective is not None and effective > now:
                sub.scheduled_plan_code = plan.code
                sub.scheduled_plan_effective_at = effective
            else:
                sub.plan_code = plan.code
            await self.db.flush()
            await self._record(
                actor=actor,
                sub=sub,
                kind="ASSIGN_CUSTOM_PLAN",
                source=ActivationSource.ADMIN_OVERRIDE.value,
                reason=reason,
                audit_action="platform_subscription.custom_plan_assigned",
                before=before,
                effective_at=sub.scheduled_plan_effective_at or now,
                details={"plan_code": plan.code, "price_tzs": str(price_tzs)},
                notify=frozenset(),
            )
        return plan, sub


def _reason(reason: str | None) -> str:
    text = (reason or "").strip()
    if len(text) < MIN_REASON:
        raise DomainValidationError("A reason of at least 5 characters is required")
    return text[:500]


def _source(source: str) -> str:
    value = (source or "").strip().upper()
    if value not in (ActivationSource.ADMIN_OVERRIDE.value, ActivationSource.PROMOTION.value):
        raise DomainValidationError("Source must be ADMIN_OVERRIDE or PROMOTION")
    return value


__all__ = [
    "AdminActor",
    "AdminPaymentStatus",
    "PaymentFilters",
    "PlatformSubscriptionAdminService",
    "admin_payment_status",
    "end_of_local_day",
    "resolve_window",
]
