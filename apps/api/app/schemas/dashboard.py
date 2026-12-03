"""Tenant dashboard landing-page schemas. Every field here is a real
COUNT()/SUM() against the tenant's own rows (app/services/dashboard.py) —
legitimately 0 on an empty tenant, never a placeholder or sample value.
"""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.core.money import Money


class DashboardSummaryRead(BaseModel):
    online_users: int
    today_collections_tzs: Money
    active_vouchers: int
    routers_online: int
    routers_total: int
    failed_transactions: int
    available_wallet_balance_tzs: Money
    # Same ledger source as today_collections_tzs; the client compares the
    # two days only when yesterday is non-zero, so no percentage is ever
    # derived from a missing baseline.
    today_payment_count: int
    yesterday_collections_tzs: Money
    active_subscriptions: int
    pending_withdrawals: int
    pending_withdrawals_tzs: Money
    network_monitoring_configured: bool


class AttentionItem(BaseModel):
    """One real condition an operator should act on. `code` is a stable
    machine key the client localizes; it never carries free text."""

    code: str
    severity: Literal["critical", "warning", "info"]
    count: int
    href: str


class CollectionsTrendPoint(BaseModel):
    date: date
    collections_tzs: Money


class SessionTrendPoint(BaseModel):
    date: date
    session_count: int


class PackagePerformanceRow(BaseModel):
    package_id: UUID
    package_name: str
    active_subscriptions: int
    total_subscriptions: int
    revenue_tzs: Money
