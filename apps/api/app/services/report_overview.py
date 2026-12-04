"""Tenant report aggregates and CSV exports.

Every query is filtered by the caller's tenant_id and the [start, end)
UTC window of a Dar es Salaam date range (app/services/report_range.py).
Money is only ever counted from verified COMPLETED transactions, and
Infinity Billing Gateway money (wallet-credited) and own-gateway money
(settled by the tenant's provider) are reported separately, never summed
into one "balance".
"""

import csv
import io
from collections.abc import Iterable, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import (
    COLLECTION_TERMINAL_STATUSES,
    CollectionStatus,
    SubscriptionStatus,
    TransactionType,
    VoucherStatus,
    WithdrawalStatus,
)
from app.models.finance import Transaction, Withdrawal
from app.models.network import (
    Customer,
    OfflineVoucher,
    Package,
    Router,
    Subscription,
    UserSession,
)
from app.schemas.report_overview import (
    CustomersReport,
    GatewayRow,
    PaymentsReport,
    RangeRead,
    ReportOverview,
    RevenueDay,
    RevenueReport,
    RoutersReport,
    SessionsReport,
    SubscriptionsReport,
    VouchersReport,
    WithdrawalsReport,
)
from app.services.report_range import EAT, ReportRange

_COMPLETED = CollectionStatus.COMPLETED.value
_UNDER_REVIEW = (CollectionStatus.REQUIRES_REVIEW.value, CollectionStatus.AMBIGUOUS.value)
_FAILED = tuple(
    s.value for s in COLLECTION_TERMINAL_STATUSES if s is not CollectionStatus.COMPLETED
)
_W_IN_PROGRESS = (
    WithdrawalStatus.PENDING_APPROVAL.value,
    WithdrawalStatus.APPROVED.value,
    WithdrawalStatus.PROCESSING.value,
    WithdrawalStatus.AMBIGUOUS.value,
)
_W_FAILED = (
    WithdrawalStatus.FAILED.value,
    WithdrawalStatus.REJECTED.value,
    WithdrawalStatus.REVERSED.value,
)

EXPORT_CATEGORIES = ("payments", "subscriptions", "vouchers", "withdrawals", "customers")
EXPORT_ROW_LIMIT = 10_000


def _money(value: object) -> str:
    return str(Decimal(str(value or 0)).quantize(Decimal("0.01")))


def _mask(phone: str | None) -> str:
    if not phone:
        return ""
    return f"{phone[:5]}****{phone[-3:]}" if len(phone) >= 9 else "****"


def _local(value: datetime | None) -> str:
    return value.astimezone(EAT).strftime("%Y-%m-%d %H:%M") if value else ""


def _safe_cell(value: object) -> str:
    """Neutralizes spreadsheet formula injection: a cell that starts with
    = + - @ (or a tab/CR) is prefixed with an apostrophe so Excel/Sheets
    show it as text instead of executing it."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


class ReportOverviewService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _scalar(self, stmt: Select[Any]) -> Any:
        return (await self.db.execute(stmt)).scalar_one()

    async def overview(self, *, tenant_id: UUID, window: ReportRange) -> ReportOverview:
        start, end = window.start, window.end
        tx = Transaction
        in_range_completed = and_(
            tx.tenant_id == tenant_id,
            tx.status == _COMPLETED,
            tx.completed_at >= start,
            tx.completed_at < end,
        )

        def total_where(*conds: Any) -> Select[Any]:
            return select(func.coalesce(func.sum(tx.amount), 0)).where(in_range_completed, *conds)

        revenue_total = await self._scalar(total_where())
        revenue_count = await self._scalar(
            select(func.count()).select_from(tx).where(in_range_completed)
        )
        own = await self._scalar(total_where(tx.gateway_id.is_not(None)))
        infinity = await self._scalar(total_where(tx.gateway_id.is_(None)))
        captive = await self._scalar(
            total_where(tx.transaction_type == TransactionType.CAPTIVE_PORTAL.value)
        )
        manual = await self._scalar(
            total_where(tx.transaction_type == TransactionType.COLLECTION.value)
        )

        local_day = func.date(func.timezone("Africa/Dar_es_Salaam", tx.completed_at))
        by_day = {
            row[0]: (row[1], row[2])
            for row in (
                await self.db.execute(
                    select(local_day, func.sum(tx.amount), func.count())
                    .where(in_range_completed)
                    .group_by(local_day)
                )
            ).all()
        }
        daily = [
            RevenueDay(
                date=day,
                amount=_money(by_day.get(day, (0, 0))[0]),
                count=int(by_day.get(day, (0, 0))[1]),
            )
            for day in window.days()
        ]

        created_in_range = and_(
            tx.tenant_id == tenant_id, tx.created_at >= start, tx.created_at < end
        )
        status_counts = dict(
            (s, int(n))
            for s, n in (
                await self.db.execute(
                    select(tx.status, func.count()).where(created_in_range).group_by(tx.status)
                )
            ).all()
        )
        payments = PaymentsReport(
            completed=status_counts.get(_COMPLETED, 0),
            under_review=sum(status_counts.get(s, 0) for s in _UNDER_REVIEW),
            failed=sum(status_counts.get(s, 0) for s in _FAILED),
            pending=sum(
                n
                for s, n in status_counts.items()
                if s != _COMPLETED and s not in _UNDER_REVIEW and s not in _FAILED
            ),
        )

        customers = CustomersReport(
            new=await self._scalar(
                select(func.count())
                .select_from(Customer)
                .where(
                    Customer.tenant_id == tenant_id,
                    Customer.created_at >= start,
                    Customer.created_at < end,
                )
            ),
            total=await self._scalar(
                select(func.count()).select_from(Customer).where(Customer.tenant_id == tenant_id)
            ),
        )

        sub = Subscription
        subscriptions = SubscriptionsReport(
            activated=await self._scalar(
                select(func.count())
                .select_from(sub)
                .where(
                    sub.tenant_id == tenant_id, sub.activated_at >= start, sub.activated_at < end
                )
            ),
            active_now=await self._scalar(
                select(func.count())
                .select_from(sub)
                .where(sub.tenant_id == tenant_id, sub.status == SubscriptionStatus.ACTIVE)
            ),
            expired=await self._scalar(
                select(func.count())
                .select_from(sub)
                .where(
                    sub.tenant_id == tenant_id,
                    sub.expires_at >= start,
                    sub.expires_at < end,
                    sub.expires_at < func.now(),
                )
            ),
        )

        v = OfflineVoucher
        vouchers = VouchersReport(
            generated=await self._scalar(
                select(func.count())
                .select_from(v)
                .where(v.tenant_id == tenant_id, v.created_at >= start, v.created_at < end)
            ),
            redeemed=await self._scalar(
                select(func.count())
                .select_from(v)
                .where(v.tenant_id == tenant_id, v.redeemed_at >= start, v.redeemed_at < end)
            ),
            unused_now=await self._scalar(
                select(func.count())
                .select_from(v)
                .where(v.tenant_id == tenant_id, v.status == VoucherStatus.UNUSED)
            ),
        )

        us = UserSession
        any_session = await self._scalar(
            select(func.count()).select_from(
                select(us.id).where(us.tenant_id == tenant_id).limit(1).subquery()
            )
        )
        session_row = (
            await self.db.execute(
                select(func.count(), func.coalesce(func.sum(us.bytes_in + us.bytes_out), 0)).where(
                    us.tenant_id == tenant_id, us.started_at >= start, us.started_at < end
                )
            )
        ).one()
        sessions = SessionsReport(
            accounting_connected=bool(any_session),
            started=int(session_row[0]),
            traffic_bytes=int(session_row[1]),
        )

        router_counts = dict(
            (s, int(n))
            for s, n in (
                await self.db.execute(
                    select(Router.status, func.count())
                    .where(Router.tenant_id == tenant_id)
                    .group_by(Router.status)
                )
            ).all()
        )
        routers = RoutersReport(
            total=sum(router_counts.values()),
            online=router_counts.get("online", 0),
            offline=router_counts.get("offline", 0),
            unknown=sum(n for s, n in router_counts.items() if s not in ("online", "offline")),
        )

        provider = func.coalesce(tx.payment_provider, "UNKNOWN")
        gateways = [
            GatewayRow(provider=p, count=int(n), amount=_money(a))
            for p, n, a in (
                await self.db.execute(
                    select(provider, func.count(), func.sum(tx.amount))
                    .where(in_range_completed)
                    .group_by(provider)
                    .order_by(func.sum(tx.amount).desc())
                )
            ).all()
        ]

        w = Withdrawal
        w_in_range = and_(w.tenant_id == tenant_id, w.created_at >= start, w.created_at < end)
        w_row = (
            await self.db.execute(
                select(
                    func.count(),
                    func.count().filter(w.status == WithdrawalStatus.SUCCESS.value),
                    func.coalesce(
                        func.sum(
                            case((w.status == WithdrawalStatus.SUCCESS.value, w.amount), else_=0)
                        ),
                        0,
                    ),
                    func.count().filter(w.status.in_(_W_IN_PROGRESS)),
                    func.count().filter(w.status.in_(_W_FAILED)),
                ).where(w_in_range)
            )
        ).one()
        withdrawals = WithdrawalsReport(
            requested=int(w_row[0]),
            successful=int(w_row[1]),
            successful_amount=_money(w_row[2]),
            in_progress=int(w_row[3]),
            failed=int(w_row[4]),
        )

        return ReportOverview(
            range=RangeRead(
                key=window.key,
                start_date=window.start_date,
                end_date=window.end_date,
                timezone="Africa/Dar_es_Salaam",
            ),
            revenue=RevenueReport(
                total=_money(revenue_total),
                count=int(revenue_count),
                infinity_gateway=_money(infinity),
                own_gateway=_money(own),
                captive_portal=_money(captive),
                manual_collections=_money(manual),
                daily=daily,
            ),
            payments=payments,
            customers=customers,
            subscriptions=subscriptions,
            vouchers=vouchers,
            sessions=sessions,
            routers=routers,
            gateways=gateways,
            withdrawals=withdrawals,
        )

    # --- CSV ---------------------------------------------------------------

    async def export_csv(self, *, tenant_id: UUID, window: ReportRange, category: str) -> str:
        start, end = window.start, window.end
        header: Sequence[str]
        rows: Iterable[Sequence[object]]
        if category == "payments":
            header = (
                "created_at",
                "completed_at",
                "reference",
                "type",
                "provider",
                "status",
                "amount",
                "currency",
                "payer_phone",
                "provider_reference",
            )
            tx_result = await self.db.execute(
                select(Transaction)
                .where(
                    Transaction.tenant_id == tenant_id,
                    Transaction.created_at >= start,
                    Transaction.created_at < end,
                )
                .order_by(Transaction.created_at)
                .limit(EXPORT_ROW_LIMIT)
            )
            rows = (
                (
                    _local(t.created_at),
                    _local(t.completed_at),
                    t.reference,
                    t.transaction_type or "",
                    t.payment_provider or "",
                    t.status,
                    _money(t.amount),
                    t.currency,
                    _mask(t.payer_phone),
                    t.provider_reference or "",
                )
                for t in tx_result.scalars()
            )
        elif category == "subscriptions":
            header = (
                "created_at",
                "customer_phone",
                "package",
                "status",
                "activated_at",
                "expires_at",
            )
            sub_result = await self.db.execute(
                select(Subscription, Customer.phone, Package.name)
                .join(
                    Customer,
                    and_(Customer.id == Subscription.customer_id, Customer.tenant_id == tenant_id),
                )
                .join(
                    Package,
                    and_(Package.id == Subscription.package_id, Package.tenant_id == tenant_id),
                )
                .where(
                    Subscription.tenant_id == tenant_id,
                    Subscription.created_at >= start,
                    Subscription.created_at < end,
                )
                .order_by(Subscription.created_at)
                .limit(EXPORT_ROW_LIMIT)
            )
            rows = (
                (
                    _local(s.created_at),
                    _mask(phone),
                    pkg,
                    s.status,
                    _local(s.activated_at),
                    _local(s.expires_at),
                )
                for s, phone, pkg in sub_result.all()
            )
        elif category == "vouchers":
            # Codes are bearer credentials — never exported, only their state.
            header = ("created_at", "status", "redeemed_at", "code_last4")
            voucher_result = await self.db.execute(
                select(OfflineVoucher)
                .where(
                    OfflineVoucher.tenant_id == tenant_id,
                    OfflineVoucher.created_at >= start,
                    OfflineVoucher.created_at < end,
                )
                .order_by(OfflineVoucher.created_at)
                .limit(EXPORT_ROW_LIMIT)
            )
            rows = (
                (_local(v.created_at), v.status, _local(v.redeemed_at), v.code[-4:])
                for v in voucher_result.scalars()
            )
        elif category == "withdrawals":
            header = (
                "created_at",
                "status",
                "amount",
                "currency",
                "completed_at",
                "provider_reference",
            )
            withdrawal_result = await self.db.execute(
                select(Withdrawal)
                .where(
                    Withdrawal.tenant_id == tenant_id,
                    Withdrawal.created_at >= start,
                    Withdrawal.created_at < end,
                )
                .order_by(Withdrawal.created_at)
                .limit(EXPORT_ROW_LIMIT)
            )
            rows = (
                (
                    _local(w.created_at),
                    w.status,
                    _money(w.amount),
                    w.currency,
                    _local(w.completed_at),
                    w.provider_reference or "",
                )
                for w in withdrawal_result.scalars()
            )
        elif category == "customers":
            header = ("created_at", "customer_number", "name", "phone", "status")
            customer_result = await self.db.execute(
                select(Customer)
                .where(
                    Customer.tenant_id == tenant_id,
                    Customer.created_at >= start,
                    Customer.created_at < end,
                )
                .order_by(Customer.created_at)
                .limit(EXPORT_ROW_LIMIT)
            )
            rows = (
                (
                    _local(c.created_at),
                    c.customer_number,
                    " ".join(p for p in (c.first_name, c.last_name) if p),
                    _mask(c.phone),
                    c.status,
                )
                for c in customer_result.scalars()
            )
        else:
            raise ValueError(f"Unknown export category '{category}'")

        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(header)
        for row in rows:
            writer.writerow([_safe_cell(cell) for cell in row])
        return buffer.getvalue()
