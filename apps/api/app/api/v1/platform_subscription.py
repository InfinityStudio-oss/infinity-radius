"""Infinity Billing platform subscription API.

Tenant routes (/platform-subscription) use get_tenant_context_unmetered on
purpose: they are the allow-list a business must still reach after its
trial or subscription has ended (status, plans, paying, polling, history).
Every other tenant route goes through the subscription gate.

Platform Admin routes (/super-admin/platform-subscriptions) are SUPER_ADMIN
only and never pass through the tenant gate.
"""

from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantContext, get_tenant_context_unmetered
from app.core.roles import MANAGEMENT_ROLES, Role
from app.core.security import AuthenticatedUser, require_role
from app.db.session import get_db
from app.models.finance import Transaction
from app.models.platform_subscription import PlatformSubscriptionPayment
from app.schemas.envelope import ApiResponse
from app.schemas.finance import _mask_phone
from app.schemas.platform_subscription import (
    PlatformAdminOverview,
    PlatformAdminTenantRow,
    PlatformExtendRequest,
    PlatformPaymentCreate,
    PlatformPaymentRead,
    PlatformPlanRead,
    PlatformPlanUpdate,
    PlatformStartTrialRequest,
    PlatformSubscriptionRead,
)
from app.services import abuse_limits
from app.services.platform_subscriptions import (
    PlanView,
    PlatformSubscriptionService,
    billing_enabled_for,
    payment_state,
)

router = APIRouter()
admin_router = APIRouter()

_SUPER_ADMIN = require_role(Role.SUPER_ADMIN)


async def _payer(ctx: TenantContext = Depends(get_tenant_context_unmetered)) -> TenantContext:
    """Paying commits the business: owner/admin only."""
    if not ctx.user.has_role(*MANAGEMENT_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the business owner or an admin can pay for the subscription",
        )
    return ctx


def _plan(v: PlanView) -> PlatformPlanRead:
    return PlatformPlanRead(**v.__dict__)


def _payment(
    payment: PlatformSubscriptionPayment, tx: Transaction, *, created: bool = True
) -> PlatformPaymentRead:
    return PlatformPaymentRead(
        id=payment.id,
        plan_code=payment.plan_code,
        plan_label=payment.plan_label,
        duration_months=payment.duration_months,
        amount_tzs=Decimal(payment.amount_tzs),
        currency=payment.currency,
        state=payment_state(tx.status, payment.applied_at is not None).value,
        transaction_status=tx.status,
        phone_masked=_mask_phone(tx.payer_phone),
        provider_reference=tx.provider_reference,
        reference=tx.reference,
        created_at=payment.created_at,
        paid_at=payment.paid_at,
        period_start=payment.period_start,
        period_end=payment.period_end,
        created=created,
    )


def _payments_available() -> bool:
    s = get_settings()
    return bool(s.selcom_collection_enabled and s.selcom_collection_production_enabled)


# ------------------------------------------------------------------- tenant


@router.get("", response_model=ApiResponse[PlatformSubscriptionRead])
async def get_subscription(
    ctx: TenantContext = Depends(get_tenant_context_unmetered),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformSubscriptionRead]:
    service = PlatformSubscriptionService(db)
    sub, ev = await service.evaluate_tenant(ctx.tenant_id, tenant_status=ctx.user.tenant_status)
    enabled = billing_enabled_for(ctx.tenant_id)
    pending_id = None
    if sub is not None:
        for payment, tx in await service.history(ctx.tenant_id):
            if payment_state(tx.status, payment.applied_at is not None).value == "pending":
                pending_id = payment.id
                break
    label = None
    if sub is not None and sub.plan_code:
        all_plans = await service.plans(active_only=False)
        label = next((p.label for p in all_plans if p.code == sub.plan_code), None)
    return ApiResponse(
        data=PlatformSubscriptionRead(
            billing_enabled=enabled,
            status=ev.status.value if ev.status else None,
            # With billing off for this tenant, nothing is ever blocked.
            access_allowed=ev.access_allowed or not enabled,
            exempt=ev.exempt,
            plan_code=sub.plan_code if sub else None,
            plan_label=label,
            trial_started_at=sub.trial_started_at if sub else None,
            trial_ends_at=sub.trial_ends_at if sub else None,
            current_period_start=sub.current_period_start if sub else None,
            current_period_end=sub.current_period_end if sub else None,
            days_remaining=ev.days_remaining,
            pending_payment_id=pending_id,
            payments_available=enabled and _payments_available(),
        )
    )


@router.get("/plans", response_model=ApiResponse[list[PlatformPlanRead]])
async def list_plans(
    ctx: TenantContext = Depends(get_tenant_context_unmetered),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlatformPlanRead]]:
    plans = await PlatformSubscriptionService(db).plans(active_only=True)
    return ApiResponse(data=[_plan(p) for p in plans])


@router.get("/history", response_model=ApiResponse[list[PlatformPaymentRead]])
async def payment_history(
    ctx: TenantContext = Depends(get_tenant_context_unmetered),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlatformPaymentRead]]:
    rows = await PlatformSubscriptionService(db).history(ctx.tenant_id)
    return ApiResponse(data=[_payment(p, t) for p, t in rows])


@router.post("/payments", response_model=ApiResponse[PlatformPaymentRead])
async def start_payment(
    body: PlatformPaymentCreate,
    ctx: TenantContext = Depends(_payer),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformPaymentRead]:
    await abuse_limits.enforce(
        (abuse_limits.PLATFORM_SUBSCRIPTION_PAY_PER_TENANT, str(ctx.tenant_id)),
        message="Too many payment requests. Please wait a while and try again.",
    )
    payment, tx, created = await PlatformSubscriptionService(db).start_payment(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, plan_code=body.plan_code, phone=body.phone
    )
    await db.commit()
    return ApiResponse(data=_payment(payment, tx, created=created))


@router.get("/payments/{payment_id}", response_model=ApiResponse[PlatformPaymentRead])
async def get_payment(
    payment_id: UUID,
    ctx: TenantContext = Depends(get_tenant_context_unmetered),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformPaymentRead]:
    payment, tx = await PlatformSubscriptionService(db).poll_payment(
        tenant_id=ctx.tenant_id, payment_id=payment_id
    )
    await db.commit()
    return ApiResponse(data=_payment(payment, tx))


# ------------------------------------------------------------------- admin


@admin_router.get("/overview", response_model=ApiResponse[PlatformAdminOverview])
async def admin_overview(
    _: AuthenticatedUser = Depends(_SUPER_ADMIN), db: AsyncSession = Depends(get_db)
) -> ApiResponse[PlatformAdminOverview]:
    data = await PlatformSubscriptionService(db).admin_overview()
    return ApiResponse(data=PlatformAdminOverview(**data))


@admin_router.get("/tenants", response_model=ApiResponse[list[PlatformAdminTenantRow]])
async def admin_tenants(
    search: str | None = Query(default=None, max_length=100),
    status: str | None = Query(default=None, max_length=20),
    _: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlatformAdminTenantRow]]:
    rows = await PlatformSubscriptionService(db).admin_list(search=search, status=status)
    return ApiResponse(data=[PlatformAdminTenantRow(**r) for r in rows])


@admin_router.get("/plans", response_model=ApiResponse[list[PlatformPlanRead]])
async def admin_plans(
    _: AuthenticatedUser = Depends(_SUPER_ADMIN), db: AsyncSession = Depends(get_db)
) -> ApiResponse[list[PlatformPlanRead]]:
    plans = await PlatformSubscriptionService(db).plans(active_only=False)
    return ApiResponse(data=[_plan(p) for p in plans])


@admin_router.put("/plans/{code}", response_model=ApiResponse[list[PlatformPlanRead]])
async def admin_update_plan(
    code: str,
    body: PlatformPlanUpdate,
    user: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlatformPlanRead]]:
    service = PlatformSubscriptionService(db)
    await service.admin_update_plan(
        code=code,
        actor_id=user.id,
        price_tzs=body.price_tzs,
        label=body.label,
        promotion_label=body.promotion_label,
        clear_promotion=body.clear_promotion,
        is_active=body.is_active,
        sort_order=body.sort_order,
    )
    await db.commit()
    return ApiResponse(data=[_plan(p) for p in await service.plans(active_only=False)])


@admin_router.post(
    "/tenants/{tenant_id}/extend", response_model=ApiResponse[PlatformAdminTenantRow]
)
async def admin_extend(
    tenant_id: UUID,
    body: PlatformExtendRequest,
    user: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformAdminTenantRow]:
    service = PlatformSubscriptionService(db)
    await service.admin_extend(
        tenant_id=tenant_id, actor_id=user.id, days=body.days, reason=body.reason
    )
    await db.commit()
    return ApiResponse(data=await _row(service, tenant_id))


@admin_router.post(
    "/tenants/{tenant_id}/start-trial", response_model=ApiResponse[PlatformAdminTenantRow]
)
async def admin_start_trial(
    tenant_id: UUID,
    body: PlatformStartTrialRequest,
    user: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformAdminTenantRow]:
    service = PlatformSubscriptionService(db)
    await service.admin_start_trial(tenant_id=tenant_id, actor_id=user.id, reason=body.reason)
    await db.commit()
    return ApiResponse(data=await _row(service, tenant_id))


async def _row(service: PlatformSubscriptionService, tenant_id: UUID) -> PlatformAdminTenantRow:
    rows = await service.admin_list(search=None, status=None)
    match = next(r for r in rows if r["tenant_id"] == tenant_id)
    return PlatformAdminTenantRow(**match)
