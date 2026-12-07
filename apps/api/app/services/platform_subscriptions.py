"""Infinity Billing platform subscriptions: what a business pays Infinity
Billing to use the software.

NEVER mixed with tenant customer collections:
  * payments go only through the platform-managed Selcom Mobile Checkout
    flow (SelcomPaymentProvider), never a tenant-owned gateway;
  * the `transactions` row is transaction_type=PLATFORM_SUBSCRIPTION and is
    hidden from every tenant-facing query (app/db/platform_billing_scope.py);
  * nothing here touches a tenant wallet or ledger.

Lifecycle (all times stored in UTC; dates shown and month arithmetic done in
Africa/Dar_es_Salaam):
  approval            -> TRIAL for `platform_subscription_trial_days` (7),
                         started once, on the transition into approved
  trial ends unpaid   -> TRIAL_EXPIRED (access blocked, data kept)
  verified payment    -> ACTIVE; EXPIRING inside the last 7 days
  paid period ends    -> EXPIRED (access blocked, data kept; no grace period)
  tenant suspended    -> SUSPENDED (an admin decision; a payment never lifts it)
  payment in flight while blocked -> PAYMENT_PENDING (still blocked)

Access is always evaluated from the timestamps (`evaluate`), so it is exact
even if the scheduler is late. The scheduler (`run_tick`) only persists the
evaluated status, writes transition audits and sends reminders.
"""

import calendar
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.enums import (
    COLLECTION_TERMINAL_STATUSES,
    CollectionStatus,
    PaymentProvider,
    TenantStatus,
    TenantVerificationStatus,
    TransactionType,
)
from app.core.errors import ApiError, ConflictError, DomainValidationError, NotFoundError
from app.core.phone import normalize_tz_phone
from app.db.platform_billing_scope import with_platform_billing
from app.integrations.selcom_collection.schemas import OrderStatusData
from app.models.finance import Transaction
from app.models.platform_subscription import (
    PlatformSubscription,
    PlatformSubscriptionNotice,
    PlatformSubscriptionPayment,
    PlatformSubscriptionPlan,
)
from app.models.tenancy import Profile, Tenant
from app.repositories.finance import TransactionRepository
from app.services.audit import write_audit_log
from app.services.platform_sms import emit_tenant_notice
from app.services.platform_sms_templates import (
    SUBSCRIPTION_EXPIRY_REMINDER,
    SUBSCRIPTION_PAYMENT_RECEIVED,
    SUBSCRIPTION_TRIAL_REMINDER,
)
from app.services.selcom_payment_provider import SelcomPaymentFlow, SelcomPaymentProvider

logger = structlog.get_logger("services.platform_subscriptions")

TZ = ZoneInfo("Africa/Dar_es_Salaam")
EXPIRING_WINDOW_DAYS = 7
TRIAL_REMINDER_DAYS = (3, 1, 0)
RENEWAL_REMINDER_DAYS = (7, 3, 1, 0)
# SMS costs money: only these reminder days also go out by SMS.
SMS_REMINDER_DAYS = frozenset({3, 0})
# A still-unresolved attempt younger than this is treated as "the same
# attempt" (double click, refresh, retry) instead of a new STK push.
DUPLICATE_ATTEMPT_WINDOW = timedelta(minutes=10)
STATUS_CHECK_MIN_INTERVAL = timedelta(seconds=8)
STATUS_CHECK_MIN_AGE = timedelta(seconds=10)

PLATFORM_SUBSCRIPTION_FLOW = SelcomPaymentFlow(
    transaction_type=TransactionType.PLATFORM_SUBSCRIPTION,
    # The platform's own Selcom account: the existing reconciliation sweep
    # (by payment_provider) and the shared webhook pick these up unchanged.
    payment_provider=PaymentProvider.SELCOM_COLLECTION,
    reference_prefix="pls-",
    audit_namespace="platform_subscription_payment",
    log_namespace="platform_subscriptions",
)


class SubscriptionStatus(StrEnum):
    TRIAL = "TRIAL"
    TRIAL_EXPIRED = "TRIAL_EXPIRED"
    PAYMENT_PENDING = "PAYMENT_PENDING"
    ACTIVE = "ACTIVE"
    EXPIRING = "EXPIRING"
    EXPIRED = "EXPIRED"
    SUSPENDED = "SUSPENDED"


_BLOCKED = frozenset(
    {
        SubscriptionStatus.TRIAL_EXPIRED,
        SubscriptionStatus.EXPIRED,
        SubscriptionStatus.SUSPENDED,
        SubscriptionStatus.PAYMENT_PENDING,
    }
)

_PENDING_TX = frozenset(s.value for s in CollectionStatus if s not in COLLECTION_TERMINAL_STATUSES)


class PaymentState(StrEnum):
    """What the paying page shows. Derived from the authoritative
    transaction status plus the activation marker; never from the browser."""

    PENDING = "pending"
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REVIEW = "review"


def payment_state(tx_status: str, applied: bool) -> PaymentState:
    if tx_status == CollectionStatus.COMPLETED.value:
        return PaymentState.SUCCESS if applied else PaymentState.REVIEW
    if tx_status in (CollectionStatus.CANCELLED.value, CollectionStatus.USERCANCELLED.value):
        return PaymentState.CANCELLED
    if tx_status in (
        CollectionStatus.FAILED.value,
        CollectionStatus.DECLINED.value,
        CollectionStatus.REJECTED.value,
        CollectionStatus.EXPIRED.value,
    ):
        return PaymentState.FAILED
    if tx_status in (CollectionStatus.AMBIGUOUS.value, CollectionStatus.REQUIRES_REVIEW.value):
        return PaymentState.REVIEW
    return PaymentState.PENDING


class PlatformSubscriptionRequiredError(ApiError):
    """402: the tenant's trial or subscription has ended. The frontend shows
    the paywall on this code; the backend refuses the request either way."""

    def __init__(self, status: str) -> None:
        super().__init__(
            code="platform_subscription_required",
            message=(
                "Your Infinity Billing subscription is not active "
                f"({status}). Choose a subscription to continue."
            ),
            status_code=402,
        )


# --------------------------------------------------------------- time & money


def add_months(moment: datetime, months: int) -> datetime:
    """Calendar-month arithmetic in Dar es Salaam local time, end-of-month
    safe (31 Jan + 1 month = 28/29 Feb), returned in UTC."""
    local = moment.astimezone(TZ)
    index = local.month - 1 + months
    year = local.year + index // 12
    month = index % 12 + 1
    day = min(local.day, calendar.monthrange(year, month)[1])
    return local.replace(year=year, month=month, day=day).astimezone(UTC)


def local_date(moment: datetime) -> date:
    return moment.astimezone(TZ).date()


def format_local_date(moment: datetime | None) -> str:
    if moment is None:
        return ""
    d = local_date(moment)
    return f"{d.day} {calendar.month_abbr[d.month]} {d.year}"


def days_until(end: datetime, now: datetime) -> int:
    """Whole local calendar days from today to the end date (0 = today)."""
    return (local_date(end) - local_date(now)).days


def format_tzs(amount: Decimal) -> str:
    return f"{amount.quantize(Decimal('1'), rounding=ROUND_HALF_UP):,}"


# --------------------------------------------------------------- evaluation


@dataclass(frozen=True)
class Evaluation:
    status: SubscriptionStatus | None  # None: no subscription row at all
    access_allowed: bool
    exempt: bool
    trial_ends_at: datetime | None
    paid_until: datetime | None
    # Days left of the current entitlement (trial or paid), local dates.
    days_remaining: int | None


def evaluate(
    sub: PlatformSubscription | None,
    *,
    tenant_status: str | None,
    now: datetime,
    payment_pending: bool = False,
) -> Evaluation:
    if sub is None:
        # Only possible for a tenant never approved since this feature
        # shipped and not backfilled; never a lock-out (see the migration).
        return Evaluation(None, True, False, None, None, None)
    if tenant_status == TenantStatus.SUSPENDED.value:
        return Evaluation(
            SubscriptionStatus.SUSPENDED,
            False,
            sub.access_exempt,
            sub.trial_ends_at,
            sub.current_period_end,
            None,
        )
    paid_until = sub.current_period_end
    if sub.access_exempt:
        return Evaluation(
            SubscriptionStatus.ACTIVE, True, True, sub.trial_ends_at, paid_until, None
        )
    if paid_until is not None and paid_until > now:
        remaining = days_until(paid_until, now)
        in_trial = sub.trial_ends_at is not None and sub.trial_ends_at > now
        if in_trial:
            # Paid during the trial: the trial keeps running, paid time
            # starts when it ends.
            status = SubscriptionStatus.ACTIVE
        elif remaining <= EXPIRING_WINDOW_DAYS:
            status = SubscriptionStatus.EXPIRING
        else:
            status = SubscriptionStatus.ACTIVE
        return Evaluation(status, True, False, sub.trial_ends_at, paid_until, remaining)
    if sub.trial_ends_at is not None and sub.trial_ends_at > now:
        return Evaluation(
            SubscriptionStatus.TRIAL,
            True,
            False,
            sub.trial_ends_at,
            paid_until,
            days_until(sub.trial_ends_at, now),
        )
    base = (
        SubscriptionStatus.EXPIRED if paid_until is not None else SubscriptionStatus.TRIAL_EXPIRED
    )
    if payment_pending:
        base = SubscriptionStatus.PAYMENT_PENDING
    return Evaluation(base, False, False, sub.trial_ends_at, paid_until, 0)


def _persisted_status(ev: Evaluation) -> str:
    """PAYMENT_PENDING is a view over EXPIRED/TRIAL_EXPIRED, never stored."""
    assert ev.status is not None
    return ev.status.value


def _pilot_ids() -> frozenset[str]:
    raw = get_settings().platform_subscriptions_pilot_tenant_ids
    return frozenset(x.strip().lower() for x in raw.split(",") if x.strip())


def billing_enabled_for(tenant_id: UUID) -> bool:
    return get_settings().platform_subscriptions_enabled or str(tenant_id).lower() in _pilot_ids()


def reminder_channels() -> frozenset[str]:
    raw = get_settings().platform_subscription_reminder_channels
    return frozenset(x.strip().lower() for x in raw.split(",") if x.strip())


# --------------------------------------------------------------- plans


@dataclass(frozen=True)
class PlanView:
    code: str
    label: str
    duration_months: int
    price_tzs: Decimal
    normal_price_tzs: Decimal
    savings_tzs: Decimal
    monthly_equivalent_tzs: Decimal
    promotion_label: str | None
    is_active: bool
    sort_order: int


def plan_views(plans: list[PlatformSubscriptionPlan]) -> list[PlanView]:
    """Savings come only from authoritative plan data: the normal price of
    an N-month plan is N x the 1-month plan's price. No 1-month plan, or a
    plan that is not cheaper, shows no saving (never a made-up one)."""
    monthly = next((p for p in plans if p.duration_months == 1), None)
    monthly_price = Decimal(monthly.price_tzs) if monthly is not None else None
    out: list[PlanView] = []
    for p in sorted(plans, key=lambda x: (x.sort_order, x.duration_months)):
        price = Decimal(p.price_tzs)
        normal = monthly_price * p.duration_months if monthly_price is not None else price
        savings = normal - price if normal > price else Decimal("0")
        out.append(
            PlanView(
                code=p.code,
                label=p.label,
                duration_months=p.duration_months,
                price_tzs=price,
                normal_price_tzs=max(normal, price),
                savings_tzs=savings,
                monthly_equivalent_tzs=(price / p.duration_months).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                ),
                promotion_label=p.promotion_label,
                is_active=p.is_active,
                sort_order=p.sort_order,
            )
        )
    return out


# --------------------------------------------------------------- service


class PlatformSubscriptionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.tx_repo = TransactionRepository(db)
        self.provider = SelcomPaymentProvider(
            db, flow=PLATFORM_SUBSCRIPTION_FLOW, finalize_payment=self._activate
        )

    # ---------------------------------------------------------------- reads

    async def get(
        self, tenant_id: UUID, *, for_update: bool = False
    ) -> PlatformSubscription | None:
        stmt = select(PlatformSubscription).where(PlatformSubscription.tenant_id == tenant_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def has_pending_payment(self, tenant_id: UUID) -> bool:
        stmt = with_platform_billing(
            select(func.count())
            .select_from(PlatformSubscriptionPayment)
            .join(Transaction, Transaction.id == PlatformSubscriptionPayment.transaction_id)
            .where(
                PlatformSubscriptionPayment.tenant_id == tenant_id,
                Transaction.status.in_(_PENDING_TX),
            )
        )
        return int((await self.db.execute(stmt)).scalar_one()) > 0

    async def evaluate_tenant(
        self, tenant_id: UUID, *, tenant_status: str | None, now: datetime | None = None
    ) -> tuple[PlatformSubscription | None, Evaluation]:
        now = now or datetime.now(UTC)
        sub = await self.get(tenant_id)
        ev = evaluate(sub, tenant_status=tenant_status, now=now)
        if ev.status in (
            SubscriptionStatus.TRIAL_EXPIRED,
            SubscriptionStatus.EXPIRED,
        ) and await self.has_pending_payment(tenant_id):
            ev = evaluate(sub, tenant_status=tenant_status, now=now, payment_pending=True)
        return sub, ev

    async def plans(self, *, active_only: bool = True) -> list[PlanView]:
        rows = list((await self.db.execute(select(PlatformSubscriptionPlan))).scalars().all())
        views = plan_views(rows)
        return [v for v in views if v.is_active] if active_only else views

    async def history(
        self, tenant_id: UUID
    ) -> list[tuple[PlatformSubscriptionPayment, Transaction]]:
        stmt = with_platform_billing(
            select(PlatformSubscriptionPayment, Transaction)
            .join(Transaction, Transaction.id == PlatformSubscriptionPayment.transaction_id)
            .where(
                PlatformSubscriptionPayment.tenant_id == tenant_id,
                Transaction.tenant_id == tenant_id,
            )
            .order_by(PlatformSubscriptionPayment.created_at.desc())
            .limit(100)
        )
        return [(p, t) for p, t in (await self.db.execute(stmt)).all()]

    # ---------------------------------------------------------------- guard

    async def enforce(self, *, tenant_id: UUID, tenant_status: str | None) -> None:
        """The ONE backend access gate (called from app.core.context for
        every tenant-scoped route that is not on the allow-list). Raises
        402 when the trial/subscription has ended. Never applies to a
        Platform Admin (they have no tenant)."""
        if not billing_enabled_for(tenant_id):
            return
        _, ev = await self.evaluate_tenant(tenant_id, tenant_status=tenant_status)
        if not ev.access_allowed:
            assert ev.status is not None
            raise PlatformSubscriptionRequiredError(ev.status.value)

    # ---------------------------------------------------------------- trial

    async def on_tenant_approved(
        self, *, tenant: Tenant, actor_id: UUID | None, previous_status: str
    ) -> PlatformSubscription | None:
        """Called by AdminTenantService.approve inside its transaction.

        Only on the transition INTO approved, and only if the tenant has no
        subscription row yet: an approval retry (or re-approval after
        "more information required") never restarts or extends a trial.
        With billing off for this tenant, the row is created exempt, so
        turning billing on later can never lock it out unexpectedly."""
        if previous_status == TenantVerificationStatus.APPROVED.value:
            return None
        if await self.get(tenant.id) is not None:
            return None
        now = datetime.now(UTC)
        enabled = billing_enabled_for(tenant.id)
        sub = PlatformSubscription(tenant_id=tenant.id)
        if enabled:
            sub.status = SubscriptionStatus.TRIAL.value
            sub.trial_started_at = now
            sub.trial_ends_at = now + timedelta(
                days=get_settings().platform_subscription_trial_days
            )
        else:
            sub.status = SubscriptionStatus.ACTIVE.value
            sub.access_exempt = True
            sub.exempt_reason = "approved_while_billing_off"
        try:
            async with self.db.begin_nested():
                self.db.add(sub)
                await self.db.flush()
        except IntegrityError:
            return None  # a concurrent approval created it first
        if enabled:
            await write_audit_log(
                self.db,
                tenant_id=tenant.id,
                actor_id=actor_id,
                action="platform_subscription.trial_started",
                target_type="platform_subscription",
                target_id=sub.id,
                metadata={
                    "trial_started_at": now.isoformat(),
                    "trial_ends_at": sub.trial_ends_at.isoformat() if sub.trial_ends_at else None,
                },
            )
        return sub

    # ---------------------------------------------------------------- payment

    async def start_payment(
        self, *, tenant_id: UUID, actor_id: UUID, plan_code: str, phone: str
    ) -> tuple[PlatformSubscriptionPayment, Transaction, bool]:
        """Client sends a plan code and a phone number ONLY. Price, duration
        and currency come from the server's plan. Returns (payment,
        transaction, created): created=False means an identical attempt was
        already in flight and is returned instead of a second STK push."""
        if not billing_enabled_for(tenant_id):
            raise DomainValidationError("Platform subscriptions are not available yet")
        settings = get_settings()
        if not (
            settings.selcom_collection_enabled and settings.selcom_collection_production_enabled
        ):
            raise DomainValidationError(
                "Mobile money payments are temporarily unavailable. Please try again later."
            )
        tenant = await self.db.get(Tenant, tenant_id)
        if tenant is None or tenant.status != TenantStatus.ACTIVE.value:
            raise DomainValidationError("This business account is not active")

        plan = (
            await self.db.execute(
                select(PlatformSubscriptionPlan).where(
                    PlatformSubscriptionPlan.code == plan_code.strip().upper(),
                    PlatformSubscriptionPlan.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if plan is None:
            raise DomainValidationError("Choose one of the available subscription plans")
        amount = Decimal(plan.price_tzs)
        if amount <= 0:  # defence in depth; the table has a CHECK as well
            raise DomainValidationError("This plan cannot be paid for")
        try:
            msisdn = normalize_tz_phone(phone)
        except ValueError as exc:
            raise DomainValidationError(str(exc)) from exc

        # Serializes concurrent attempts (double click, two tabs) for this
        # tenant: the second request waits here, then sees the first.
        sub = await self.get(tenant_id, for_update=True)
        if sub is None:
            sub = PlatformSubscription(
                tenant_id=tenant_id,
                status=SubscriptionStatus.ACTIVE.value,
                access_exempt=True,
                exempt_reason="created_at_payment",
            )
            self.db.add(sub)
            await self.db.flush()
            sub = await self.get(tenant_id, for_update=True)
            assert sub is not None

        now = datetime.now(UTC)
        recent = (
            await self.db.execute(
                with_platform_billing(
                    select(PlatformSubscriptionPayment, Transaction)
                    .join(Transaction, Transaction.id == PlatformSubscriptionPayment.transaction_id)
                    .where(
                        PlatformSubscriptionPayment.tenant_id == tenant_id,
                        Transaction.status.in_(_PENDING_TX),
                        PlatformSubscriptionPayment.created_at >= now - DUPLICATE_ATTEMPT_WINDOW,
                    )
                    .order_by(PlatformSubscriptionPayment.created_at.desc())
                    .limit(1)
                )
            )
        ).first()
        if recent is not None:
            existing, existing_tx = recent
            if existing.plan_code == plan.code and existing_tx.payer_phone == msisdn:
                return existing, existing_tx, False
            raise ConflictError(
                "A subscription payment is already waiting for approval on your phone. "
                "Approve or cancel it first."
            )

        reference = self.provider.new_reference()
        transaction = await self.tx_repo.create(
            tenant_id=tenant_id,
            transaction_type=PLATFORM_SUBSCRIPTION_FLOW.transaction_type.value,
            payment_provider=PLATFORM_SUBSCRIPTION_FLOW.payment_provider.value,
            reference=reference,
            amount=str(amount),
            currency="TZS",
            status=CollectionStatus.CREATED.value,
            payer_phone=msisdn,
        )
        payment = PlatformSubscriptionPayment(
            tenant_id=tenant_id,
            subscription_id=sub.id,
            transaction_id=transaction.id,
            plan_code=plan.code,
            plan_label=plan.label,
            duration_months=plan.duration_months,
            amount_tzs=str(amount),
            currency="TZS",
            requested_by=actor_id,
        )
        self.db.add(payment)
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="platform_subscription.payment_initiated",
            target_type="platform_subscription_payment",
            target_id=payment.id,
            metadata={
                "plan": plan.code,
                "amount": str(amount),
                "transaction_id": str(transaction.id),
            },
        )
        await self.provider.create_order_and_send_stk(
            transaction,
            actor_id=actor_id,
            buyer_name=tenant.name,
            buyer_email=tenant.business_email or f"{msisdn}@customer.invalid",
            msisdn=msisdn,
            amount=amount,
            currency="TZS",
            description=f"Infinity Billing subscription - {plan.label}",
        )
        return payment, transaction, True

    async def get_payment(
        self, *, tenant_id: UUID, payment_id: UUID
    ) -> tuple[PlatformSubscriptionPayment, Transaction]:
        """Ownership-checked: another tenant's payment id is a 404."""
        row = (
            await self.db.execute(
                with_platform_billing(
                    select(PlatformSubscriptionPayment, Transaction)
                    .join(Transaction, Transaction.id == PlatformSubscriptionPayment.transaction_id)
                    .where(
                        PlatformSubscriptionPayment.id == payment_id,
                        PlatformSubscriptionPayment.tenant_id == tenant_id,
                        Transaction.tenant_id == tenant_id,
                    )
                )
            )
        ).first()
        if row is None:
            raise NotFoundError("Subscription payment not found")
        return row[0], row[1]

    async def poll_payment(
        self, *, tenant_id: UUID, payment_id: UUID
    ) -> tuple[PlatformSubscriptionPayment, Transaction]:
        """What the paying page polls. While unresolved, it may ask the
        provider for the authoritative status (signed order-status query,
        the same code path as reconciliation), at most once every few
        seconds per payment. The browser never talks to the provider."""
        payment, transaction = await self.get_payment(tenant_id=tenant_id, payment_id=payment_id)
        now = datetime.now(UTC)
        due = (
            transaction.status in _PENDING_TX
            and transaction.stk_requested_at is not None
            and now - transaction.stk_requested_at >= STATUS_CHECK_MIN_AGE
            and (
                payment.last_status_check_at is None
                or now - payment.last_status_check_at >= STATUS_CHECK_MIN_INTERVAL
            )
        )
        if due:
            payment.last_status_check_at = now
            await self.db.flush()
            await self.provider.reconcile(transaction_id=transaction.id)
            payment, transaction = await self.get_payment(
                tenant_id=tenant_id, payment_id=payment_id
            )
        return payment, transaction

    # ---------------------------------------------------------------- activation

    async def _activate(self, transaction: Transaction, status_data: OrderStatusData) -> None:
        """Runs ONLY from SelcomPaymentProvider.apply_order_status after an
        authenticated order-status query matched order_id, amount and
        currency exactly, inside the same row-locked transaction as the
        COMPLETED transition. Any error here rolls that transition back.

        Exactly once: the payment row is locked and `applied_at` is checked
        and set in this same transaction, so a webhook replay, a duplicate
        reconcile, a worker retry or a page refresh never extends twice."""
        payment = (
            await self.db.execute(
                select(PlatformSubscriptionPayment)
                .where(PlatformSubscriptionPayment.transaction_id == transaction.id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if payment is None:
            raise RuntimeError(f"No platform subscription payment for transaction {transaction.id}")
        if payment.tenant_id != transaction.tenant_id:
            raise RuntimeError("Platform subscription payment does not belong to this tenant")
        if payment.applied_at is not None:
            return
        if Decimal(payment.amount_tzs) != Decimal(transaction.amount):
            raise RuntimeError("Platform subscription payment amount differs from its transaction")

        sub = (
            await self.db.execute(
                select(PlatformSubscription)
                .where(PlatformSubscription.id == payment.subscription_id)
                .with_for_update()
            )
        ).scalar_one()
        if sub.tenant_id != payment.tenant_id:
            raise RuntimeError("Platform subscription does not belong to this tenant")

        now = datetime.now(UTC)
        previous_end = sub.current_period_end
        renewal = previous_end is not None and previous_end > now and not sub.access_exempt
        if renewal:
            assert previous_end is not None
            start = previous_end  # early renewal keeps the remaining paid time
        elif sub.trial_ends_at is not None and sub.trial_ends_at > now and not sub.access_exempt:
            start = sub.trial_ends_at  # paying during the trial keeps the trial days
        else:
            start = now  # expired (or legacy): starts at the payment time
        end = add_months(start, payment.duration_months)

        if not renewal:
            sub.current_period_start = start
        sub.current_period_end = end
        sub.plan_code = payment.plan_code
        sub.last_payment_at = now
        if sub.access_exempt:
            # Paying opts a legacy tenant into billing: from now on its
            # access follows what it paid for.
            sub.access_exempt = False
            sub.exempt_reason = None
        tenant = await self.db.get(Tenant, sub.tenant_id)
        ev = evaluate(sub, tenant_status=tenant.status if tenant else None, now=now)
        sub.status = _persisted_status(ev)

        payment.paid_at = now
        payment.period_start = start
        payment.period_end = end
        payment.applied_at = now
        payment.is_renewal = renewal
        await self.db.flush()

        common = {
            "payment_id": str(payment.id),
            "transaction_id": str(transaction.id),
            "plan": payment.plan_code,
            "amount": str(payment.amount_tzs),
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
        }
        await write_audit_log(
            self.db,
            tenant_id=sub.tenant_id,
            actor_id=None,
            action="platform_subscription.payment_completed",
            target_type="platform_subscription_payment",
            target_id=payment.id,
            metadata=common,
        )
        await write_audit_log(
            self.db,
            tenant_id=sub.tenant_id,
            actor_id=None,
            action=(
                "platform_subscription.extended" if renewal else "platform_subscription.activated"
            ),
            target_type="platform_subscription",
            target_id=sub.id,
            metadata=common,
        )
        if tenant is not None:
            values = {
                "amount": format_tzs(Decimal(payment.amount_tzs)),
                "plan": payment.plan_label,
                "expiry": format_local_date(end),
                "date": format_local_date(end),
                "reference": transaction.provider_reference
                or status_data.transid
                or status_data.reference
                or transaction.reference,
            }
            await self._notify(
                tenant=tenant,
                kind="payment_success",
                anchor=str(payment.id),
                values=values,
                sms_event=SUBSCRIPTION_PAYMENT_RECEIVED,
                subject_id=payment.id,
                always=True,
            )

    # ---------------------------------------------------------------- notices

    async def _owner(self, tenant_id: UUID) -> Profile | None:
        return (
            (
                await self.db.execute(
                    select(Profile)
                    .where(Profile.tenant_id == tenant_id)
                    .order_by(Profile.created_at.asc())
                    .limit(1)
                )
            )
            .scalars()
            .first()
        )

    async def _notify(
        self,
        *,
        tenant: Tenant,
        kind: str,
        anchor: str,
        values: dict[str, str],
        sms_event: str | None,
        subject_id: UUID,
        always: bool = False,
        send_sms: bool = True,
    ) -> None:
        """Queues the email notice (sent by the scheduler) and the SMS (via
        the platform SMS outbox). Both deduplicated by (kind, anchor), so a
        re-run never notifies twice. Never raises into the caller's
        financial transaction: a failure here is logged and dropped."""
        channels = reminder_channels() if not always else frozenset({"email", "sms"})
        owner = await self._owner(tenant.id)
        if "email" in channels and owner is not None and owner.email:
            notice = PlatformSubscriptionNotice(
                tenant_id=tenant.id,
                kind=kind,
                channel="email",
                dedupe_key=f"{kind}:{tenant.id}:{anchor}:email",
                status="queued",
                values={**values, "business": tenant.name},
            )
            try:
                async with self.db.begin_nested():
                    self.db.add(notice)
                    await self.db.flush()
            except IntegrityError:
                pass  # already queued once
            except Exception:  # noqa: BLE001 — a notice never breaks billing
                logger.warning("platform_subscriptions.notice_failed", kind=kind, exc_info=True)
        if send_sms and sms_event is not None and "sms" in channels:
            await emit_tenant_notice(
                self.db,
                event=sms_event,
                tenant=tenant,
                recipient=owner,
                dedupe_base=f"{kind}:{tenant.id}:{anchor}",
                subject_type="platform_subscription",
                subject_id=subject_id,
                values=values,
            )

    async def deliver_email_notices(self, *, limit: int = 50) -> int:
        from app.integrations.resend.service import ResendEmailService

        rows = list(
            (
                await self.db.execute(
                    select(PlatformSubscriptionNotice)
                    .where(
                        PlatformSubscriptionNotice.channel == "email",
                        PlatformSubscriptionNotice.status == "queued",
                    )
                    .order_by(PlatformSubscriptionNotice.created_at)
                    .limit(limit)
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            return 0
        email = ResendEmailService()
        for notice in rows:
            owner = await self._owner(notice.tenant_id)
            if owner is None or not owner.email:
                notice.status = "skipped"
                notice.error_code = "no_recipient"
                continue
            result = await email.send_platform_subscription_email(
                to=owner.email,
                kind=notice.kind,
                language="sw" if owner.preferred_language == "sw" else "en",
                values={k: str(v) for k, v in (notice.values or {}).items()},
            )
            notice.status = "sent" if result.sent else "failed"
            notice.sent_at = datetime.now(UTC) if result.sent else None
            notice.error_code = None if result.sent else "email_send_failed"
        await self.db.flush()
        return len(rows)

    # ---------------------------------------------------------------- scheduler

    async def run_tick(self, *, now: datetime | None = None) -> dict[str, int]:
        """Celery Beat (via web's internal route). Idempotent: status changes
        are only written when the evaluated status differs from the stored
        one, and every reminder has a unique dedupe key per entitlement end
        date and day, so running this every few minutes sends nothing
        twice."""
        now = now or datetime.now(UTC)
        counts = {"evaluated": 0, "transitions": 0, "reminders": 0}
        rows = (
            await self.db.execute(
                select(PlatformSubscription, Tenant)
                .join(Tenant, Tenant.id == PlatformSubscription.tenant_id)
                .where(
                    PlatformSubscription.access_exempt.is_(False),
                    or_(
                        PlatformSubscription.trial_ends_at.is_not(None),
                        PlatformSubscription.current_period_end.is_not(None),
                    ),
                )
            )
        ).all()
        for sub, tenant in rows:
            if not billing_enabled_for(tenant.id):
                continue
            counts["evaluated"] += 1
            ev = evaluate(sub, tenant_status=tenant.status, now=now)
            new_status = _persisted_status(ev)
            if new_status != sub.status:
                old = sub.status
                sub.status = new_status
                counts["transitions"] += 1
                await self._on_transition(sub, tenant, old, new_status)
            if tenant.status == TenantStatus.ACTIVE.value:
                counts["reminders"] += await self._reminders(sub, tenant, ev, now)
        await self.db.flush()
        return counts

    async def _on_transition(
        self, sub: PlatformSubscription, tenant: Tenant, old: str, new: str
    ) -> None:
        action = {
            SubscriptionStatus.TRIAL_EXPIRED.value: "platform_subscription.trial_expired",
            SubscriptionStatus.EXPIRED.value: "platform_subscription.expired",
            SubscriptionStatus.EXPIRING.value: "platform_subscription.expiring",
        }.get(new, "platform_subscription.status_changed")
        await write_audit_log(
            self.db,
            tenant_id=tenant.id,
            actor_id=None,
            action=action,
            target_type="platform_subscription",
            target_id=sub.id,
            metadata={"from": old, "to": new},
        )
        if new == SubscriptionStatus.TRIAL_EXPIRED.value and sub.trial_ends_at is not None:
            await self._notify(
                tenant=tenant,
                kind="trial_expired",
                anchor=local_date(sub.trial_ends_at).isoformat(),
                values={"date": format_local_date(sub.trial_ends_at)},
                sms_event=None,
                subject_id=sub.id,
            )
        elif new == SubscriptionStatus.EXPIRED.value and sub.current_period_end is not None:
            await self._notify(
                tenant=tenant,
                kind="subscription_expired",
                anchor=local_date(sub.current_period_end).isoformat(),
                values={"date": format_local_date(sub.current_period_end)},
                sms_event=None,
                subject_id=sub.id,
            )

    async def _reminders(
        self, sub: PlatformSubscription, tenant: Tenant, ev: Evaluation, now: datetime
    ) -> int:
        if ev.status == SubscriptionStatus.TRIAL and sub.trial_ends_at is not None:
            days = days_until(sub.trial_ends_at, now)
            if days not in TRIAL_REMINDER_DAYS:
                return 0
            end = format_local_date(sub.trial_ends_at)
            await self._notify(
                tenant=tenant,
                kind="trial_reminder",
                anchor=f"{local_date(sub.trial_ends_at).isoformat()}:{days}",
                values={"date": end, "trial_end": end, "days": str(days)},
                sms_event=SUBSCRIPTION_TRIAL_REMINDER,
                subject_id=sub.id,
                send_sms=days in SMS_REMINDER_DAYS,
            )
            return 1
        if (
            ev.status in (SubscriptionStatus.ACTIVE, SubscriptionStatus.EXPIRING)
            and sub.current_period_end is not None
            and (sub.trial_ends_at is None or sub.trial_ends_at <= now)
        ):
            days = days_until(sub.current_period_end, now)
            if days not in RENEWAL_REMINDER_DAYS:
                return 0
            end = format_local_date(sub.current_period_end)
            await self._notify(
                tenant=tenant,
                kind="renewal_reminder",
                anchor=f"{local_date(sub.current_period_end).isoformat()}:{days}",
                values={"date": end, "expiry": end, "days": str(days)},
                sms_event=SUBSCRIPTION_EXPIRY_REMINDER,
                subject_id=sub.id,
                send_sms=days in SMS_REMINDER_DAYS,
            )
            return 1
        return 0

    # ---------------------------------------------------------------- admin

    async def admin_overview(self, *, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        local_now = now.astimezone(TZ)
        day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
        month_start = local_now.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        ).astimezone(UTC)

        async def revenue(since: datetime) -> Decimal:
            value = (
                await self.db.execute(
                    select(
                        func.coalesce(func.sum(PlatformSubscriptionPayment.amount_tzs), 0)
                    ).where(PlatformSubscriptionPayment.applied_at >= since)
                )
            ).scalar_one()
            return Decimal(value)

        renewals = (
            await self.db.execute(
                select(func.count()).where(
                    PlatformSubscriptionPayment.applied_at >= month_start,
                    PlatformSubscriptionPayment.is_renewal.is_(True),
                )
            )
        ).scalar_one()
        counts = {s.value: 0 for s in SubscriptionStatus}
        exempt = 0
        rows = (
            await self.db.execute(
                select(PlatformSubscription, Tenant.status).join(
                    Tenant, Tenant.id == PlatformSubscription.tenant_id
                )
            )
        ).all()
        active_paid = 0
        for sub, tenant_status in rows:
            ev = evaluate(sub, tenant_status=tenant_status, now=now)
            if ev.exempt and ev.status != SubscriptionStatus.SUSPENDED:
                exempt += 1
                continue
            assert ev.status is not None
            counts[ev.status.value] += 1
            if ev.status in (SubscriptionStatus.ACTIVE, SubscriptionStatus.EXPIRING) and (
                sub.current_period_end is not None
            ):
                active_paid += 1
        return {
            "revenue_today_tzs": await revenue(day_start),
            "revenue_month_tzs": await revenue(month_start),
            "active_paid_tenants": active_paid,
            "trial_tenants": counts[SubscriptionStatus.TRIAL.value],
            "expired_tenants": counts[SubscriptionStatus.EXPIRED.value]
            + counts[SubscriptionStatus.TRIAL_EXPIRED.value],
            "suspended_tenants": counts[SubscriptionStatus.SUSPENDED.value],
            "exempt_tenants": exempt,
            "renewals_this_month": int(renewals),
            "enforcement_enabled": get_settings().platform_subscriptions_enabled,
            "pilot_tenants": len(_pilot_ids()),
        }

    async def admin_list(
        self, *, search: str | None, status: str | None, now: datetime | None = None
    ) -> list[dict[str, Any]]:
        now = now or datetime.now(UTC)
        stmt = (
            select(Tenant, PlatformSubscription)
            .outerjoin(PlatformSubscription, PlatformSubscription.tenant_id == Tenant.id)
            .where(Tenant.status.in_([TenantStatus.ACTIVE.value, TenantStatus.SUSPENDED.value]))
            .order_by(Tenant.name)
        )
        if search:
            stmt = stmt.where(Tenant.name.ilike(f"%{search.strip()}%"))
        last_payments: dict[UUID, PlatformSubscriptionPayment] = {}
        for p in (
            await self.db.execute(
                select(PlatformSubscriptionPayment)
                .where(PlatformSubscriptionPayment.applied_at.is_not(None))
                .order_by(PlatformSubscriptionPayment.applied_at.desc())
            )
        ).scalars():
            last_payments.setdefault(p.tenant_id, p)
        out: list[dict[str, Any]] = []
        for tenant, sub in (await self.db.execute(stmt)).all():
            ev = evaluate(sub, tenant_status=tenant.status, now=now)
            row_status = ev.status.value if ev.status else "NONE"
            if status:
                wanted = status.upper()
                if wanted == "EXEMPT":
                    if not ev.exempt:
                        continue
                elif wanted != row_status or (ev.exempt and wanted == "ACTIVE"):
                    continue
            last = last_payments.get(tenant.id)
            out.append(
                {
                    "tenant_id": tenant.id,
                    "tenant_name": tenant.name,
                    "status": row_status,
                    "exempt": ev.exempt,
                    "exempt_reason": sub.exempt_reason if sub else None,
                    "billing_enabled": billing_enabled_for(tenant.id),
                    "trial_ends_at": sub.trial_ends_at if sub else None,
                    "plan_code": sub.plan_code if sub else None,
                    "current_period_end": sub.current_period_end if sub else None,
                    "last_payment_at": last.applied_at if last else None,
                    "last_payment_amount_tzs": Decimal(last.amount_tzs) if last else None,
                }
            )
        return out

    async def admin_update_plan(
        self,
        *,
        code: str,
        actor_id: UUID,
        price_tzs: Decimal | None,
        label: str | None,
        promotion_label: str | None,
        clear_promotion: bool,
        is_active: bool | None,
        sort_order: int | None,
    ) -> PlatformSubscriptionPlan:
        plan = (
            await self.db.execute(
                select(PlatformSubscriptionPlan)
                .where(PlatformSubscriptionPlan.code == code.upper())
                .with_for_update()
            )
        ).scalar_one_or_none()
        if plan is None:
            raise NotFoundError("Plan not found")
        before = {
            "price_tzs": str(plan.price_tzs),
            "label": plan.label,
            "promotion_label": plan.promotion_label,
            "is_active": plan.is_active,
            "sort_order": plan.sort_order,
        }
        if price_tzs is not None:
            if price_tzs <= 0 or price_tzs != price_tzs.quantize(Decimal("0.01")):
                raise DomainValidationError("Price must be a positive TZS amount")
            plan.price_tzs = str(price_tzs)
        if label is not None:
            plan.label = label.strip()
        if clear_promotion:
            plan.promotion_label = None
        elif promotion_label is not None:
            plan.promotion_label = promotion_label.strip() or None
        if is_active is not None:
            if not is_active:
                others = (
                    await self.db.execute(
                        select(func.count()).where(
                            PlatformSubscriptionPlan.is_active.is_(True),
                            PlatformSubscriptionPlan.id != plan.id,
                        )
                    )
                ).scalar_one()
                if int(others) == 0:
                    raise DomainValidationError("At least one plan must stay available")
            plan.is_active = is_active
        if sort_order is not None:
            plan.sort_order = sort_order
        plan.updated_by = actor_id
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=None,
            actor_id=actor_id,
            action="platform_subscription.plan_updated",
            target_type="platform_subscription_plan",
            target_id=plan.id,
            metadata={
                "code": plan.code,
                "before": before,
                "after": {
                    "price_tzs": str(plan.price_tzs),
                    "label": plan.label,
                    "promotion_label": plan.promotion_label,
                    "is_active": plan.is_active,
                    "sort_order": plan.sort_order,
                },
            },
        )
        return plan

    async def admin_extend(
        self, *, tenant_id: UUID, actor_id: UUID, days: int, reason: str
    ) -> PlatformSubscription:
        """Manual extension: never silent. Extends the paid period if the
        tenant has ever paid, otherwise the trial, from whichever is later
        of its current end and now."""
        if not 1 <= days <= 366:
            raise DomainValidationError("Extension must be between 1 and 366 days")
        if len(reason.strip()) < 5:
            raise DomainValidationError("A reason is required")
        sub = await self.get(tenant_id, for_update=True)
        if sub is None:
            raise NotFoundError("This business has no platform subscription")
        if sub.access_exempt:
            raise DomainValidationError(
                "This business has legacy access. Start its trial before extending."
            )
        now = datetime.now(UTC)
        if sub.current_period_end is not None:
            field = "current_period_end"
            before = sub.current_period_end
            sub.current_period_end = max(before, now) + timedelta(days=days)
            after = sub.current_period_end
        else:
            field = "trial_ends_at"
            before = sub.trial_ends_at or now
            sub.trial_ends_at = max(before, now) + timedelta(days=days)
            after = sub.trial_ends_at
        tenant = await self.db.get(Tenant, tenant_id)
        sub.status = _persisted_status(
            evaluate(sub, tenant_status=tenant.status if tenant else None, now=now)
        )
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="platform_subscription.manual_extension",
            target_type="platform_subscription",
            target_id=sub.id,
            metadata={
                "field": field,
                "days": days,
                "reason": reason.strip(),
                "before": before.isoformat(),
                "after": after.isoformat(),
            },
        )
        return sub

    async def admin_start_trial(
        self, *, tenant_id: UUID, actor_id: UUID, reason: str
    ) -> PlatformSubscription:
        """Moves a legacy/exempt tenant onto billing: a fresh trial from
        now. The only way an exempt tenant ever becomes lockable."""
        if len(reason.strip()) < 5:
            raise DomainValidationError("A reason is required")
        tenant = await self.db.get(Tenant, tenant_id)
        if tenant is None or tenant.status not in (
            TenantStatus.ACTIVE.value,
            TenantStatus.SUSPENDED.value,
        ):
            raise NotFoundError("Approved business not found")
        sub = await self.get(tenant_id, for_update=True)
        if sub is None:
            sub = PlatformSubscription(tenant_id=tenant_id, status=SubscriptionStatus.TRIAL.value)
            self.db.add(sub)
        elif not sub.access_exempt:
            raise DomainValidationError("This business is already on platform billing")
        now = datetime.now(UTC)
        sub.access_exempt = False
        sub.exempt_reason = None
        sub.trial_started_at = now
        sub.trial_ends_at = now + timedelta(days=get_settings().platform_subscription_trial_days)
        sub.status = _persisted_status(evaluate(sub, tenant_status=tenant.status, now=now))
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="platform_subscription.trial_started",
            target_type="platform_subscription",
            target_id=sub.id,
            metadata={
                "manual": True,
                "reason": reason.strip(),
                "trial_ends_at": sub.trial_ends_at.isoformat(),
            },
        )
        return sub


async def run_scheduler(db: AsyncSession) -> dict[str, int]:
    """One scheduler run: transitions + reminders, then the email outbox.
    Commits its own work."""
    service = PlatformSubscriptionService(db)
    counts = await service.run_tick()
    await db.commit()
    counts["emails"] = await service.deliver_email_notices()
    await db.commit()
    return counts


__all__ = [
    "PLATFORM_SUBSCRIPTION_FLOW",
    "Evaluation",
    "PaymentState",
    "PlanView",
    "PlatformSubscriptionRequiredError",
    "PlatformSubscriptionService",
    "SubscriptionStatus",
    "add_months",
    "billing_enabled_for",
    "evaluate",
    "format_local_date",
    "payment_state",
    "plan_views",
    "run_scheduler",
]
