"""Infinity Billing platform subscription API shapes.

The payment request carries a plan code and a phone number ONLY: no amount,
no duration, no currency. Phone numbers come back masked.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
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
    is_custom: bool = False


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
    last_payment_at: datetime | None = None
    # A plan change a Platform Admin scheduled (never the admin's reason).
    scheduled_plan_label: str | None = None
    scheduled_plan_effective_at: datetime | None = None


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
    # "not_sent": failed before any payment prompt reached the phone (the
    # provider refused to start it), so nothing could have been charged.
    failure_kind: str | None = None


class PlatformAdminOverview(BaseModel):
    revenue_today_tzs: Decimal
    revenue_month_tzs: Decimal
    active_paid_tenants: int
    trial_tenants: int
    expired_tenants: int
    expiring_soon_tenants: int
    suspended_tenants: int
    exempt_tenants: int
    renewals_this_month: int
    new_paid_tenants_this_month: int
    pending_payments: int
    payments_requiring_review: int
    enforcement_enabled: bool
    pilot_tenants: int


class PlatformAdminTenantRow(BaseModel):
    tenant_id: UUID
    tenant_name: str
    owner_name: str | None
    phone: str | None
    status: str
    exempt: bool
    exempt_reason: str | None
    billing_enabled: bool
    activation_source: str | None
    plan_code: str | None
    plan_label: str | None
    plan_is_custom: bool
    billing_period_months: int | None
    trial_ends_at: datetime | None
    current_period_start: datetime | None
    current_period_end: datetime | None
    days_remaining: int | None
    last_payment_at: datetime | None
    last_payment_amount_tzs: Decimal | None
    last_payment_status: str | None
    scheduled_plan_code: str | None
    scheduled_plan_effective_at: datetime | None


class PlatformAdminPaymentRow(BaseModel):
    id: UUID
    tenant_id: UUID
    tenant_name: str
    owner_name: str | None
    plan_code: str
    plan_label: str
    duration_months: int
    amount_tzs: Decimal
    currency: str
    status: str
    transaction_status: str
    provider: str | None
    provider_reference: str | None
    reference: str
    phone_masked: str | None
    created_at: datetime
    paid_at: datetime | None
    is_renewal: bool
    activated_until: datetime | None


class PlatformAdminPaymentDetail(PlatformAdminPaymentRow):
    plan_version: int | None
    channel: str | None
    stk_requested_at: datetime | None
    completed_at: datetime | None
    failed_at: datetime | None
    provider_message: str | None
    applied_at: datetime | None
    subscription_before: datetime | None
    subscription_after: datetime | None
    period_start: datetime | None


class PlatformAdminPaymentPage(BaseModel):
    items: list[PlatformAdminPaymentRow]
    total: int
    completed_count: int
    completed_amount_tzs: Decimal
    limit: int
    offset: int


class PlatformAdminPlanRow(BaseModel):
    id: UUID
    code: str
    label: str
    duration_months: int
    price_tzs: Decimal
    normal_price_tzs: Decimal
    normal_price_explicit: bool
    savings_tzs: Decimal
    monthly_equivalent_tzs: Decimal
    promotion_label: str | None
    status: str  # ACTIVE | INACTIVE | ARCHIVED
    is_active: bool
    sort_order: int
    current_version: int
    is_custom: bool
    tenant_id: UUID | None
    tenant_name: str | None
    internal_note: str | None  # Platform Admin only; never in tenant shapes
    purchases: int
    archived_at: datetime | None
    updated_at: datetime


class PlatformPlanVersionRead(BaseModel):
    version: int
    label: str
    duration_months: int
    price_tzs: Decimal
    normal_price_tzs: Decimal | None
    promotion_label: str | None
    effective_from: datetime
    effective_to: datetime | None
    change_reason: str | None
    purchases: int


class PlatformAdjustmentRead(BaseModel):
    id: UUID
    kind: str
    source: str
    old_plan_code: str | None
    new_plan_code: str | None
    old_expiry: datetime | None
    new_expiry: datetime | None
    old_trial_end: datetime | None
    new_trial_end: datetime | None
    effective_at: datetime | None
    reason: str
    details: dict[str, Any]
    actor_name: str | None
    created_at: datetime


class PlatformAdminTenantDetail(BaseModel):
    tenant_id: UUID
    tenant_name: str
    tenant_status: str
    has_subscription: bool
    billing_enabled: bool
    status: str | None
    access_allowed: bool
    exempt: bool
    exempt_reason: str | None
    activation_source: str | None
    plan_code: str | None
    plan_label: str | None
    plan_is_custom: bool
    trial_started_at: datetime | None
    trial_ends_at: datetime | None
    paid_subscription_start: datetime | None
    current_period_start: datetime | None
    current_period_end: datetime | None
    last_payment_at: datetime | None
    total_payments_count: int
    total_payments_tzs: Decimal
    next_expiry: datetime | None
    days_remaining: int | None
    scheduled_plan_code: str | None
    scheduled_plan_label: str | None
    scheduled_plan_effective_at: datetime | None
    payments: list[PlatformAdminPaymentRow]
    custom_plans: list[PlatformAdminPlanRow]
    adjustments: list[PlatformAdjustmentRead]


class RevenueByPlan(BaseModel):
    plan_code: str
    plan_label: str
    payments: int
    revenue_tzs: Decimal


class RevenueByMonth(BaseModel):
    month: str
    payments: int
    revenue_tzs: Decimal


class PlatformRevenueReport(BaseModel):
    date_from: date
    date_to: date
    gross_revenue_tzs: Decimal
    payments_count: int
    new_paid_tenants: int
    renewals: int
    average_paid_duration_months: Decimal | None
    by_plan: list[RevenueByPlan]
    by_month: list[RevenueByMonth]


class PlatformPermissionsRead(BaseModel):
    permissions: list[str]


# ------------------------------------------------------------------ requests
#
# `confirm: true` is required on every high-impact action, so an accidental
# single click (or a replayed form) can never change a subscription.

ReasonText = Annotated[str, Field(min_length=5, max_length=500)]
_Source = Literal["ADMIN_OVERRIDE", "PROMOTION"]


class _Notify(BaseModel):
    """In-app is always on for tenant-visible changes; email and SMS are
    opt-in per action."""

    notify_email: bool = False
    notify_sms: bool = False

    def channels(self) -> frozenset[str]:
        out = set()
        if self.notify_email:
            out.add("email")
        if self.notify_sms:
            out.add("sms")
        return frozenset(out)


class PlatformPlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    label: str = Field(min_length=1, max_length=40)
    duration_months: int = Field(ge=1, le=36)
    price_tzs: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    normal_price_tzs: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    promotion_label: str | None = Field(default=None, max_length=40)
    sort_order: int = Field(default=100, ge=0, le=1000)
    is_active: bool = False
    reason: ReasonText
    confirm: Literal[True]


class PlatformPlanUpdate(BaseModel):
    """Duration is deliberately absent: a different duration is a new plan.
    A change to label, price, normal price or promotion creates a new plan
    version and needs a reason; existing payments keep their version."""

    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=40)
    price_tzs: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    normal_price_tzs: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    clear_normal_price: bool = False
    promotion_label: str | None = Field(default=None, max_length=40)
    clear_promotion: bool = False
    sort_order: int | None = Field(default=None, ge=0, le=1000)
    internal_note: str | None = Field(default=None, max_length=1000)
    reason: str | None = Field(default=None, max_length=500)
    # Sent by the admin UI's confirmation dialog; optional for API callers.
    confirm: bool = False


class PlatformPlanStatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: ReasonText
    confirm: Literal[True]


class PlatformChangePlanRequest(_Notify):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["SCHEDULE", "IMMEDIATE", "CORRECTION"]
    plan_code: str = Field(min_length=3, max_length=64)
    effective_date: date | None = None
    expiry_mode: Literal["KEEP", "RECALCULATE", "CUSTOM"] = "KEEP"
    custom_expiry: date | None = None
    source: _Source = "ADMIN_OVERRIDE"
    acknowledge_shortening: bool = False
    reason: ReasonText
    confirm: Literal[True]


class PlatformCancelScheduleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: ReasonText
    confirm: Literal[True]


class PlatformExtendRequest(_Notify):
    model_config = ConfigDict(extra="forbid")

    days: int | None = Field(default=None, ge=1, le=366)
    months: int | None = Field(default=None, ge=1, le=24)
    until: date | None = None
    source: _Source = "ADMIN_OVERRIDE"
    reason: ReasonText
    confirm: Literal[True]


class PlatformActivateRequest(_Notify):
    model_config = ConfigDict(extra="forbid")

    plan_code: str = Field(min_length=3, max_length=64)
    until: date | None = None
    months: int | None = Field(default=None, ge=1, le=36)
    category: Literal["PROMOTION", "SUPPORT_CORRECTION", "COMPLIMENTARY", "TEST"]
    end_legacy_access: bool = False
    acknowledge_shortening: bool = False
    reason: ReasonText
    confirm: Literal[True]


class PlatformSetExpiryRequest(_Notify):
    model_config = ConfigDict(extra="forbid")

    expiry: date
    acknowledge_shortening: bool = False
    reason: ReasonText
    confirm: Literal[True]


class PlatformStartTrialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: ReasonText
    confirm: Literal[True]


class PlatformCustomPlanRequest(_Notify):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=40)
    duration_months: int = Field(ge=1, le=36)
    price_tzs: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    internal_note: str | None = Field(default=None, max_length=1000)
    activate_until: date | None = None
    acknowledge_shortening: bool = False
    reason: ReasonText
    confirm: Literal[True]
