"""Top-bar services: global search and the notification feed.

Tenant isolation: every query goes through a tenant-scoped repository or
filters on tenant_id explicitly. RBAC: a category is included only when
the caller's role could already open that list through its own endpoint
— search and notifications never widen what a role can see.
"""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import CollectionStatus, SubscriptionStatus
from app.core.pagination import ListParams
from app.core.roles import (
    FINANCE_ROLES,
    FRONTLINE_ROLES,
    GATEWAY_VIEW_ROLES,
    MANAGEMENT_ROLES,
    TENANT_STAFF_ROLES,
)
from app.models.finance import Transaction, Withdrawal, WithdrawalEvent
from app.models.network import Subscription
from app.models.payment_gateways import TenantPaymentGateway
from app.repositories.billing import OfflineVoucherRepository, PackageRepository
from app.repositories.customers import CustomerRepository
from app.repositories.finance import TransactionRepository
from app.repositories.network import RouterRepository
from app.schemas.finance import TransactionRead
from app.schemas.workspace import NotificationFeed, NotificationItem, SearchHit, SearchResults

SEARCH_LIMIT_PER_TYPE = 5
MIN_QUERY = 2
MAX_QUERY = 100

_FAILED = {
    CollectionStatus.FAILED,
    CollectionStatus.DECLINED,
    CollectionStatus.REJECTED,
    CollectionStatus.EXPIRED,
}
_GATEWAY_ATTENTION = ("invalid_credentials", "provider_unavailable", "configuration_incomplete")


def _has(roles: Iterable[str], allowed: Iterable[str]) -> bool:
    allowed_set = {str(r) for r in allowed}
    return any(str(r) in allowed_set for r in roles)


def _full_name(first: str | None, last: str | None) -> str | None:
    name = " ".join(part for part in (first, last) if part)
    return name or None


class WorkspaceService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------- search

    async def search(self, *, tenant_id: UUID, roles: list[str], query: str) -> SearchResults:
        q = query.strip()[:MAX_QUERY]
        if len(q) < MIN_QUERY:
            return SearchResults(query=q, hits=[])
        params = ListParams(page=1, page_size=SEARCH_LIMIT_PER_TYPE, search=q, sort=None)
        hits: list[SearchHit] = []

        if _has(roles, TENANT_STAFF_ROLES):
            customers, _ = await CustomerRepository(self.db).list_paginated(
                tenant_id=tenant_id, params=params
            )
            hits += [
                SearchHit(
                    type="customer",
                    id=c.id,
                    title=_full_name(c.first_name, c.last_name)
                    or c.username
                    or c.customer_number
                    or "—",
                    subtitle=c.customer_number,
                    status=c.status,
                )
                for c in customers
            ]
            routers, _ = await RouterRepository(self.db).list_paginated(
                tenant_id=tenant_id, params=params
            )
            hits += [
                SearchHit(
                    type="router", id=r.id, title=r.name, subtitle=r.management_ip, status=r.status
                )
                for r in routers
            ]
            packages, _ = await PackageRepository(self.db).list_paginated(
                tenant_id=tenant_id, params=params
            )
            hits += [
                SearchHit(
                    type="package",
                    id=p.id,
                    title=p.name,
                    status=p.status,
                    amount=Decimal(p.price_tzs),
                    currency="TZS",
                )
                for p in packages
            ]
            vouchers, _ = await OfflineVoucherRepository(self.db).list_paginated(
                tenant_id=tenant_id, params=params
            )
            hits += [
                SearchHit(type="voucher", id=v.id, title=v.code, status=v.status) for v in vouchers
            ]

        if _has(roles, FRONTLINE_ROLES):
            payments, _ = await TransactionRepository(self.db).list_paginated(
                tenant_id=tenant_id, params=params
            )
            hits += [
                SearchHit(
                    type="payment",
                    id=t.id,
                    title=t.reference,
                    subtitle=TransactionRead.from_transaction(t).payer_phone_masked,
                    status=t.status,
                    amount=Decimal(t.amount),
                    currency=t.currency,
                )
                for t in payments
            ]
        return SearchResults(query=q, hits=hits)

    # ------------------------------------------------------- notifications

    async def notifications(self, *, tenant_id: UUID, roles: list[str]) -> NotificationFeed:
        now = datetime.now(UTC)
        items: list[NotificationItem] = []

        if _has(roles, FRONTLINE_ROLES) or _has(roles, FINANCE_ROLES):
            rows = (
                await self.db.execute(
                    select(Transaction)
                    .where(
                        Transaction.tenant_id == tenant_id,
                        Transaction.updated_at >= now - timedelta(days=7),
                        Transaction.status.in_([*_FAILED, CollectionStatus.COMPLETED]),
                    )
                    .order_by(Transaction.updated_at.desc())
                    .limit(15)
                )
            ).scalars()
            for t in rows:
                completed = t.status == CollectionStatus.COMPLETED
                items.append(
                    NotificationItem(
                        id=f"payment:{t.id}:{t.status}",
                        type="payment_completed" if completed else "payment_failed",
                        occurred_at=(t.completed_at if completed else t.failed_at) or t.updated_at,
                        amount=Decimal(t.amount),
                        currency=t.currency,
                        status=t.status,
                        customer=TransactionRead.from_transaction(t).payer_phone_masked,
                    )
                )

        if _has(roles, FINANCE_ROLES):
            events = (
                await self.db.execute(
                    select(WithdrawalEvent, Withdrawal.amount, Withdrawal.currency)
                    .join(Withdrawal, Withdrawal.id == WithdrawalEvent.withdrawal_id)
                    .where(
                        WithdrawalEvent.tenant_id == tenant_id,
                        Withdrawal.tenant_id == tenant_id,
                        WithdrawalEvent.created_at >= now - timedelta(days=14),
                    )
                    .order_by(WithdrawalEvent.created_at.desc())
                    .limit(10)
                )
            ).all()
            for event, amount, currency in events:
                items.append(
                    NotificationItem(
                        id=f"withdrawal:{event.id}",
                        type="withdrawal_updated",
                        occurred_at=event.created_at,
                        amount=Decimal(amount),
                        currency=currency,
                        status=event.to_status,
                    )
                )

        if _has(roles, TENANT_STAFF_ROLES):
            expiring = (
                await self.db.execute(
                    select(Subscription)
                    .where(
                        Subscription.tenant_id == tenant_id,
                        Subscription.status == SubscriptionStatus.ACTIVE,
                        Subscription.expires_at > now,
                        Subscription.expires_at <= now + timedelta(hours=24),
                    )
                    .order_by(Subscription.expires_at)
                    .limit(10)
                )
            ).scalars()
            for s in expiring:
                assert s.expires_at is not None
                items.append(
                    NotificationItem(
                        id=f"subscription:{s.id}:{s.expires_at.isoformat()}",
                        type="subscription_expiring",
                        occurred_at=s.expires_at - timedelta(hours=24),
                        expires_at=s.expires_at,
                    )
                )

        if _has(roles, GATEWAY_VIEW_ROLES):
            gateways = (
                await self.db.execute(
                    select(TenantPaymentGateway).where(
                        TenantPaymentGateway.tenant_id == tenant_id,
                        TenantPaymentGateway.is_enabled.is_(True),
                        TenantPaymentGateway.status.in_(_GATEWAY_ATTENTION),
                    )
                )
            ).scalars()
            for g in gateways:
                items.append(
                    NotificationItem(
                        id=f"gateway:{g.id}:{g.status}",
                        type="gateway_attention",
                        occurred_at=g.last_verified_at or g.updated_at,
                        status=g.status,
                        name=g.display_name,
                    )
                )

        if _has(roles, MANAGEMENT_ROLES):
            items.extend(await self._platform_subscription_items(tenant_id=tenant_id, now=now))

        items.sort(key=lambda i: i.occurred_at, reverse=True)
        return NotificationFeed(items=items[:30])

    async def _platform_subscription_items(
        self, *, tenant_id: UUID, now: datetime
    ) -> list[NotificationItem]:
        """In-app notices for Infinity Billing's own subscription, computed
        from its live state (so they can never be stale or duplicated)."""
        from app.models.platform_subscription import (
            PlatformSubscription,
            PlatformSubscriptionAdjustment,
            PlatformSubscriptionPayment,
            PlatformSubscriptionPlan,
        )
        from app.services.platform_subscriptions import (
            SubscriptionStatus,
            billing_enabled_for,
            evaluate,
        )

        if not billing_enabled_for(tenant_id):
            return []
        sub = (
            await self.db.execute(
                select(PlatformSubscription).where(PlatformSubscription.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if sub is None or sub.access_exempt:
            return []
        out: list[NotificationItem] = []
        ev = evaluate(sub, tenant_status=None, now=now)
        if ev.status == SubscriptionStatus.TRIAL and sub.trial_ends_at is not None:
            if (ev.days_remaining or 0) <= 3:
                out.append(
                    NotificationItem(
                        id=f"platform_trial:{sub.trial_ends_at.isoformat()}:ending",
                        type="platform_trial_ending",
                        occurred_at=max(sub.trial_ends_at - timedelta(days=3), sub.created_at),
                        expires_at=sub.trial_ends_at,
                    )
                )
        elif ev.status == SubscriptionStatus.TRIAL_EXPIRED and sub.trial_ends_at is not None:
            out.append(
                NotificationItem(
                    id=f"platform_trial:{sub.trial_ends_at.isoformat()}:expired",
                    type="platform_trial_expired",
                    occurred_at=sub.trial_ends_at,
                    expires_at=sub.trial_ends_at,
                )
            )
        elif ev.status == SubscriptionStatus.EXPIRING and sub.current_period_end is not None:
            out.append(
                NotificationItem(
                    id=f"platform_sub:{sub.current_period_end.isoformat()}:expiring",
                    type="platform_subscription_expiring",
                    occurred_at=sub.current_period_end - timedelta(days=7),
                    expires_at=sub.current_period_end,
                )
            )
        elif ev.status == SubscriptionStatus.EXPIRED and sub.current_period_end is not None:
            out.append(
                NotificationItem(
                    id=f"platform_sub:{sub.current_period_end.isoformat()}:expired",
                    type="platform_subscription_expired",
                    occurred_at=sub.current_period_end,
                    expires_at=sub.current_period_end,
                )
            )
        recent = (
            await self.db.execute(
                select(PlatformSubscriptionPayment)
                .where(
                    PlatformSubscriptionPayment.tenant_id == tenant_id,
                    PlatformSubscriptionPayment.applied_at >= now - timedelta(days=7),
                )
                .order_by(PlatformSubscriptionPayment.applied_at.desc())
                .limit(3)
            )
        ).scalars()
        for p in recent:
            assert p.applied_at is not None
            out.append(
                NotificationItem(
                    id=f"platform_payment:{p.id}",
                    type="platform_payment_success",
                    occurred_at=p.applied_at,
                    amount=Decimal(p.amount_tzs),
                    currency=p.currency,
                    name=p.plan_label,
                    expires_at=p.period_end,
                )
            )
        # Admin changes from the last 7 days: plan label and dates only,
        # never the admin's reason or internal notes.
        adjustments = (
            await self.db.execute(
                select(PlatformSubscriptionAdjustment)
                .where(
                    PlatformSubscriptionAdjustment.tenant_id == tenant_id,
                    PlatformSubscriptionAdjustment.tenant_notified.is_(True),
                    PlatformSubscriptionAdjustment.created_at >= now - timedelta(days=7),
                )
                .order_by(PlatformSubscriptionAdjustment.created_at.desc())
                .limit(3)
            )
        ).scalars()
        labels: dict[str, str] | None = None
        for a in adjustments:
            if labels is None:
                labels = dict(
                    (
                        await self.db.execute(
                            select(PlatformSubscriptionPlan.code, PlatformSubscriptionPlan.label)
                        )
                    )
                    .tuples()
                    .all()
                )
            scheduled = a.kind == "SCHEDULE_PLAN"
            out.append(
                NotificationItem(
                    id=f"platform_adjustment:{a.id}",
                    type="platform_plan_scheduled"
                    if scheduled
                    else "platform_subscription_updated",
                    occurred_at=a.created_at,
                    name=labels.get(a.new_plan_code or "") if a.new_plan_code else None,
                    expires_at=a.effective_at if scheduled else (a.new_expiry or a.new_trial_end),
                )
            )
        return out
