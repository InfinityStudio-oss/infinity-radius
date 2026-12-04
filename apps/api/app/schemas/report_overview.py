"""Report overview: every number is a real COUNT/SUM over the caller's
own tenant rows in the selected Dar es Salaam date range."""

from datetime import date

from pydantic import BaseModel

from app.core.money import Money


class RangeRead(BaseModel):
    key: str
    start_date: date
    end_date: date
    timezone: str


class RevenueDay(BaseModel):
    date: date
    amount: Money
    count: int


class RevenueReport(BaseModel):
    # Verified COMPLETED payments only.
    total: Money
    count: int
    # Money collected through the Infinity Billing Gateway (credited to the
    # tenant's wallet) vs. the tenant's own gateway (settled by their
    # provider, never in the wallet). Reported apart on purpose.
    infinity_gateway: Money
    own_gateway: Money
    captive_portal: Money
    manual_collections: Money
    daily: list[RevenueDay]


class PaymentsReport(BaseModel):
    completed: int
    pending: int
    under_review: int
    failed: int


class CustomersReport(BaseModel):
    new: int
    total: int


class SubscriptionsReport(BaseModel):
    activated: int
    active_now: int
    expired: int


class VouchersReport(BaseModel):
    generated: int
    redeemed: int
    unused_now: int


class SessionsReport(BaseModel):
    accounting_connected: bool
    started: int
    traffic_bytes: int


class RoutersReport(BaseModel):
    total: int
    online: int
    offline: int
    unknown: int


class GatewayRow(BaseModel):
    provider: str
    count: int
    amount: Money


class WithdrawalsReport(BaseModel):
    requested: int
    successful: int
    successful_amount: Money
    in_progress: int
    failed: int


class ReportOverview(BaseModel):
    range: RangeRead
    revenue: RevenueReport
    payments: PaymentsReport
    customers: CustomersReport
    subscriptions: SubscriptionsReport
    vouchers: VouchersReport
    sessions: SessionsReport
    routers: RoutersReport
    gateways: list[GatewayRow]
    withdrawals: WithdrawalsReport
