"""Infinity Billing platform subscription API shapes.

The payment request carries a plan code and a phone number ONLY: no amount,
no duration, no currency. Phone numbers come back masked.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PlatformPlanRead(BaseModel):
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


class PlatformSubscriptionRead(BaseModel):
    billing_enabled: bool
    status: str | None
    access_allowed: bool
    exempt: bool
    plan_code: str | None
    plan_label: str | None
    trial_started_at: datetime | None
    trial_ends_at: datetime | None
    current_period_start: datetime | None
    current_period_end: datetime | None
    days_remaining: int | None
    pending_payment_id: UUID | None
    payments_available: bool


class PlatformPaymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_code: str = Field(min_length=3, max_length=32)
    phone: str = Field(min_length=9, max_length=20)


class PlatformPaymentRead(BaseModel):
    id: UUID
    plan_code: str
    plan_label: str
    duration_months: int
    amount_tzs: Decimal
    currency: str
    state: str  # pending | success | failed | cancelled | review
    transaction_status: str
    phone_masked: str | None
    provider_reference: str | None
    reference: str
    created_at: datetime
    paid_at: datetime | None
    period_start: datetime | None
    period_end: datetime | None
    created: bool = True


class PlatformAdminOverview(BaseModel):
    revenue_today_tzs: Decimal
    revenue_month_tzs: Decimal
    active_paid_tenants: int
    trial_tenants: int
    expired_tenants: int
    suspended_tenants: int
    exempt_tenants: int
    renewals_this_month: int
    enforcement_enabled: bool
    pilot_tenants: int


class PlatformAdminTenantRow(BaseModel):
    tenant_id: UUID
    tenant_name: str
    status: str
    exempt: bool
    exempt_reason: str | None
    billing_enabled: bool
    trial_ends_at: datetime | None
    plan_code: str | None
    current_period_end: datetime | None
    last_payment_at: datetime | None
    last_payment_amount_tzs: Decimal | None


class PlatformPlanUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    price_tzs: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    label: str | None = Field(default=None, min_length=1, max_length=40)
    promotion_label: str | None = Field(default=None, max_length=40)
    clear_promotion: bool = False
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=1000)


class PlatformExtendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: int = Field(ge=1, le=366)
    reason: str = Field(min_length=5, max_length=500)


class PlatformStartTrialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=5, max_length=500)
