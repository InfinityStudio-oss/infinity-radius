"""Infinity Billing platform subscription API.

Tenant routes (/platform-subscription) use get_tenant_context_unmetered on
purpose: they are the allow-list a business must still reach after its
trial or subscription has ended (status, plans, paying, polling, history).
Every other tenant route goes through the subscription gate.

Platform Admin routes (/super-admin/platform-subscriptions) require explicit
platform permissions (platform_subscriptions.*, platform_plans.*,
platform_subscription_payments.view) and never pass through the tenant gate.
"""

from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.client_ip import client_ip
from app.core.config import get_settings
from app.core.context import TenantContext, get_tenant_context_unmetered
from app.core.platform_permissions import (
    PlatformPermission,
    platform_permissions_of,
    require_platform_permission,
)
from app.core.roles import MANAGEMENT_ROLES
from app.core.security import AuthenticatedUser, get_current_user
from app.db.session import get_db
from app.models.finance import Transaction
from app.models.platform_subscription import PlatformSubscriptionPayment
from app.schemas.envelope import ApiResponse
from app.schemas.finance import _mask_phone
from app.schemas.platform_subscription import (
    PlatformActivateRequest,
    PlatformAdminOverview,
    PlatformAdminPaymentDetail,
    PlatformAdminPaymentPage,
    PlatformAdminPaymentRow,
    PlatformAdminPlanRow,
    PlatformAdminTenantDetail,
    PlatformAdminTenantRow,
    PlatformCancelScheduleRequest,
    PlatformChangePlanRequest,
    PlatformCustomPlanRequest,
    PlatformExtendRequest,
    PlatformPaymentCreate,
    PlatformPaymentRead,
    PlatformPermissionsRead,
    PlatformPlanCreate,
    PlatformPlanRead,
    PlatformPlanStatusChange,
    PlatformPlanUpdate,
    PlatformPlanVersionRead,
    PlatformRevenueReport,
    PlatformSetExpiryRequest,
    PlatformStartTrialRequest,
    PlatformSubscriptionRead,
)
from app.services import abuse_limits
from app.services.audit import write_audit_log
from app.services.platform_subscription_admin import (
    AdminActor,
    AdminPaymentStatus,
    PaymentFilters,
    PlatformSubscriptionAdminService,
)
from app.services.platform_subscriptions import (
    PlanView,
    PlatformSubscriptionService,
    billing_enabled_for,
    payment_state,
)

router = APIRouter()
admin_router = APIRouter()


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
    state = payment_state(tx.status, payment.applied_at is not None).value
    return PlatformPaymentRead(
        id=payment.id,
        plan_code=payment.plan_code,
        plan_label=payment.plan_label,
        duration_months=payment.duration_months,
        amount_tzs=Decimal(payment.amount_tzs),
        currency=payment.currency,
        state=state,
        transaction_status=tx.status,
        phone_masked=_mask_phone(tx.payer_phone),
        provider_reference=tx.provider_reference,
        reference=tx.reference,
        created_at=payment.created_at,
        paid_at=payment.paid_at,
        period_start=payment.period_start,
        period_end=payment.period_end,
        created=created,
        failure_kind="not_sent" if state == "failed" and tx.stk_requested_at is None else None,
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
    labels = {
        p.code: p.label for p in await service.plans(active_only=False, tenant_id=ctx.tenant_id)
    }
    label = labels.get(sub.plan_code) if sub is not None and sub.plan_code else None
    last_paid = next(
        (p.applied_at for p, _ in await service.history(ctx.tenant_id) if p.applied_at),
        None,
    )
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
            last_payment_at=last_paid,
            scheduled_plan_label=(
                labels.get(sub.scheduled_plan_code)
                if sub is not None and sub.scheduled_plan_code
                else None
            ),
            scheduled_plan_effective_at=sub.scheduled_plan_effective_at if sub else None,
        )
    )


@router.get("/plans", response_model=ApiResponse[list[PlatformPlanRead]])
async def list_plans(
    ctx: TenantContext = Depends(get_tenant_context_unmetered),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlatformPlanRead]]:
    plans = await PlatformSubscriptionService(db).plans(active_only=True, tenant_id=ctx.tenant_id)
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
#
# Every Platform Admin route is gated on an explicit platform permission
# (app.core.platform_permissions); the service enforces the finer ones
# (override for paid-time shortening, activation and custom plans).


def _actor(
    permission: PlatformPermission,
) -> Callable[..., Awaitable[AdminActor]]:
    gate = require_platform_permission(permission)

    async def _dep(
        request: Request,
        user: AuthenticatedUser = Depends(gate),
        db: AsyncSession = Depends(get_db),
    ) -> AdminActor:
        return AdminActor(
            id=user.id,
            permissions=await platform_permissions_of(db, user),
            request_id=getattr(request.state, "request_id", None),
            client_ip=client_ip(request),
        )

    return _dep


_VIEW = _actor(PlatformPermission.SUBSCRIPTIONS_VIEW)
_MANAGE = _actor(PlatformPermission.SUBSCRIPTIONS_MANAGE)
_OVERRIDE = _actor(PlatformPermission.SUBSCRIPTIONS_OVERRIDE)
_PLANS_VIEW = _actor(PlatformPermission.PLANS_VIEW)
_PLANS_MANAGE = _actor(PlatformPermission.PLANS_MANAGE)
_PAYMENTS = _actor(PlatformPermission.PAYMENTS_VIEW)


def _admin(db: AsyncSession) -> PlatformSubscriptionAdminService:
    return PlatformSubscriptionAdminService(db)


async def _tenant_row(db: AsyncSession, tenant_id: UUID) -> PlatformAdminTenantRow:
    return PlatformAdminTenantRow(**await _admin(db).tenant_row(tenant_id))


@admin_router.get("/permissions", response_model=ApiResponse[PlatformPermissionsRead])
async def admin_permissions(
    user: AuthenticatedUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> ApiResponse[PlatformPermissionsRead]:
    """What the signed-in user may do here (the UI hides the rest; the API
    refuses it regardless)."""
    return ApiResponse(
        data=PlatformPermissionsRead(permissions=sorted(await platform_permissions_of(db, user)))
    )


@admin_router.get("/overview", response_model=ApiResponse[PlatformAdminOverview])
async def admin_overview(
    _: AdminActor = Depends(_VIEW), db: AsyncSession = Depends(get_db)
) -> ApiResponse[PlatformAdminOverview]:
    return ApiResponse(data=PlatformAdminOverview(**await _admin(db).overview()))


@admin_router.get("/tenants", response_model=ApiResponse[list[PlatformAdminTenantRow]])
async def admin_tenants(
    search: str | None = Query(default=None, max_length=100),
    status: str | None = Query(default=None, max_length=20),
    plan: str | None = Query(default=None, max_length=64),
    _: AdminActor = Depends(_VIEW),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlatformAdminTenantRow]]:
    rows = await _admin(db).list_tenants(search=search, status=status, plan_code=plan)
    return ApiResponse(data=[PlatformAdminTenantRow(**r) for r in rows])


@admin_router.get("/tenants/{tenant_id}", response_model=ApiResponse[PlatformAdminTenantDetail])
async def admin_tenant_detail(
    tenant_id: UUID, _: AdminActor = Depends(_VIEW), db: AsyncSession = Depends(get_db)
) -> ApiResponse[PlatformAdminTenantDetail]:
    return ApiResponse(data=PlatformAdminTenantDetail(**await _admin(db).tenant_detail(tenant_id)))


@admin_router.post(
    "/tenants/{tenant_id}/change-plan", response_model=ApiResponse[PlatformAdminTenantRow]
)
async def admin_change_plan(
    tenant_id: UUID,
    body: PlatformChangePlanRequest,
    actor: AdminActor = Depends(_MANAGE),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformAdminTenantRow]:
    await _admin(db).change_plan(
        actor=actor,
        tenant_id=tenant_id,
        mode=body.mode,
        plan_code=body.plan_code,
        reason=body.reason,
        source=body.source,
        effective_date=body.effective_date,
        expiry_mode=body.expiry_mode,
        custom_expiry=body.custom_expiry,
        acknowledge_shortening=body.acknowledge_shortening,
        notify=body.channels(),
    )
    await db.commit()
    return ApiResponse(data=await _tenant_row(db, tenant_id))


@admin_router.post(
    "/tenants/{tenant_id}/cancel-scheduled-plan",
    response_model=ApiResponse[PlatformAdminTenantRow],
)
async def admin_cancel_scheduled_plan(
    tenant_id: UUID,
    body: PlatformCancelScheduleRequest,
    actor: AdminActor = Depends(_MANAGE),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformAdminTenantRow]:
    await _admin(db).cancel_scheduled_plan(actor=actor, tenant_id=tenant_id, reason=body.reason)
    await db.commit()
    return ApiResponse(data=await _tenant_row(db, tenant_id))


@admin_router.post(
    "/tenants/{tenant_id}/extend", response_model=ApiResponse[PlatformAdminTenantRow]
)
async def admin_extend(
    tenant_id: UUID,
    body: PlatformExtendRequest,
    actor: AdminActor = Depends(_MANAGE),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformAdminTenantRow]:
    await _admin(db).extend(
        actor=actor,
        tenant_id=tenant_id,
        days=body.days,
        months=body.months,
        until=body.until,
        reason=body.reason,
        source=body.source,
        notify=body.channels(),
    )
    await db.commit()
    return ApiResponse(data=await _tenant_row(db, tenant_id))


@admin_router.post(
    "/tenants/{tenant_id}/activate", response_model=ApiResponse[PlatformAdminTenantRow]
)
async def admin_activate(
    tenant_id: UUID,
    body: PlatformActivateRequest,
    actor: AdminActor = Depends(_OVERRIDE),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformAdminTenantRow]:
    await _admin(db).activate(
        actor=actor,
        tenant_id=tenant_id,
        plan_code=body.plan_code,
        until=body.until,
        months=body.months,
        category=body.category,
        reason=body.reason,
        end_legacy_access=body.end_legacy_access,
        acknowledge_shortening=body.acknowledge_shortening,
        notify=body.channels(),
    )
    await db.commit()
    return ApiResponse(data=await _tenant_row(db, tenant_id))


@admin_router.post(
    "/tenants/{tenant_id}/set-expiry", response_model=ApiResponse[PlatformAdminTenantRow]
)
async def admin_set_expiry(
    tenant_id: UUID,
    body: PlatformSetExpiryRequest,
    actor: AdminActor = Depends(_MANAGE),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformAdminTenantRow]:
    await _admin(db).set_expiry(
        actor=actor,
        tenant_id=tenant_id,
        expiry=body.expiry,
        reason=body.reason,
        acknowledge_shortening=body.acknowledge_shortening,
        notify=body.channels(),
    )
    await db.commit()
    return ApiResponse(data=await _tenant_row(db, tenant_id))


@admin_router.post(
    "/tenants/{tenant_id}/start-trial", response_model=ApiResponse[PlatformAdminTenantRow]
)
async def admin_start_trial(
    tenant_id: UUID,
    body: PlatformStartTrialRequest,
    actor: AdminActor = Depends(_MANAGE),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformAdminTenantRow]:
    await _admin(db).start_trial(actor=actor, tenant_id=tenant_id, reason=body.reason)
    await db.commit()
    return ApiResponse(data=await _tenant_row(db, tenant_id))


@admin_router.post(
    "/tenants/{tenant_id}/custom-plan", response_model=ApiResponse[PlatformAdminTenantDetail]
)
async def admin_custom_plan(
    tenant_id: UUID,
    body: PlatformCustomPlanRequest,
    actor: AdminActor = Depends(_OVERRIDE),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformAdminTenantDetail]:
    await _admin(db).assign_custom_plan(
        actor=actor,
        tenant_id=tenant_id,
        label=body.label,
        duration_months=body.duration_months,
        price_tzs=body.price_tzs,
        internal_note=body.internal_note,
        reason=body.reason,
        activate_until=body.activate_until,
        acknowledge_shortening=body.acknowledge_shortening,
        notify=body.channels(),
    )
    await db.commit()
    return ApiResponse(data=PlatformAdminTenantDetail(**await _admin(db).tenant_detail(tenant_id)))


# ------------------------------------------------------------- payments


def _payment_filters(
    period: str | None = Query(default=None, pattern=r"^(today|7d|30d|month|custom|all)$"),
    date_from: date | None = None,
    date_to: date | None = None,
    plan: str | None = Query(default=None, max_length=64),
    status: AdminPaymentStatus | None = None,
    tenant_id: UUID | None = None,
    provider: str | None = Query(default=None, max_length=40),
    search: str | None = Query(default=None, max_length=100),
) -> PaymentFilters:
    return PaymentFilters(
        period=period,
        date_from=date_from,
        date_to=date_to,
        plan_code=plan,
        status=status,
        tenant_id=tenant_id,
        provider=provider,
        search=search,
    )


@admin_router.get("/payments", response_model=ApiResponse[PlatformAdminPaymentPage])
async def admin_payments(
    filters: PaymentFilters = Depends(_payment_filters),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
    _: AdminActor = Depends(_PAYMENTS),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformAdminPaymentPage]:
    items, totals = await _admin(db).list_payments(filters, limit=limit, offset=offset)
    return ApiResponse(
        data=PlatformAdminPaymentPage(
            items=[PlatformAdminPaymentRow(**i) for i in items],
            limit=limit,
            offset=offset,
            **totals,
        )
    )


@admin_router.get("/payments/export.csv")
async def admin_payments_export(
    filters: PaymentFilters = Depends(_payment_filters),
    actor: AdminActor = Depends(_PAYMENTS),
    db: AsyncSession = Depends(get_db),
) -> Response:
    body = await _admin(db).export_payments_csv(filters)
    await write_audit_log(
        db,
        tenant_id=None,
        actor_id=actor.id,
        action="platform_subscription.payments_exported",
        metadata={
            "filters": {k: str(v) for k, v in filters.__dict__.items() if v is not None},
            "request_id": actor.request_id,
            "client_ip": actor.client_ip,
        },
    )
    await db.commit()
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="subscription-payments.csv"',
            "Cache-Control": "no-store",
        },
    )


@admin_router.get("/payments/{payment_id}", response_model=ApiResponse[PlatformAdminPaymentDetail])
async def admin_payment_detail(
    payment_id: UUID, _: AdminActor = Depends(_PAYMENTS), db: AsyncSession = Depends(get_db)
) -> ApiResponse[PlatformAdminPaymentDetail]:
    return ApiResponse(
        data=PlatformAdminPaymentDetail(**await _admin(db).payment_detail(payment_id))
    )


@admin_router.post(
    "/payments/{payment_id}/recheck", response_model=ApiResponse[PlatformAdminPaymentDetail]
)
async def admin_payment_recheck(
    payment_id: UUID, actor: AdminActor = Depends(_PAYMENTS), db: AsyncSession = Depends(get_db)
) -> ApiResponse[PlatformAdminPaymentDetail]:
    """Asks the provider again. There is no endpoint that sets a payment's
    status by hand: provider-confirmed status is the only source."""
    data = await _admin(db).recheck_payment(payment_id, actor)
    await db.commit()
    return ApiResponse(data=PlatformAdminPaymentDetail(**data))


@admin_router.get("/revenue", response_model=ApiResponse[PlatformRevenueReport])
async def admin_revenue(
    date_from: date | None = None,
    date_to: date | None = None,
    _: AdminActor = Depends(_PAYMENTS),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformRevenueReport]:
    data = await _admin(db).revenue_report(date_from=date_from, date_to=date_to)
    return ApiResponse(data=PlatformRevenueReport(**data))


# ------------------------------------------------------------- plans


async def _plan_rows(db: AsyncSession, include_archived: bool) -> list[PlatformAdminPlanRow]:
    rows = await _admin(db).list_plans(include_archived=include_archived)
    return [PlatformAdminPlanRow(**r) for r in rows]


@admin_router.get("/plans", response_model=ApiResponse[list[PlatformAdminPlanRow]])
async def admin_plans(
    include_archived: bool = True,
    _: AdminActor = Depends(_PLANS_VIEW),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlatformAdminPlanRow]]:
    return ApiResponse(data=await _plan_rows(db, include_archived))


@admin_router.get(
    "/plans/{code}/history", response_model=ApiResponse[list[PlatformPlanVersionRead]]
)
async def admin_plan_history(
    code: str, _: AdminActor = Depends(_PLANS_VIEW), db: AsyncSession = Depends(get_db)
) -> ApiResponse[list[PlatformPlanVersionRead]]:
    rows = await _admin(db).plan_history(code)
    return ApiResponse(data=[PlatformPlanVersionRead(**r) for r in rows])


@admin_router.post("/plans", response_model=ApiResponse[list[PlatformAdminPlanRow]])
async def admin_create_plan(
    body: PlatformPlanCreate,
    actor: AdminActor = Depends(_PLANS_MANAGE),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlatformAdminPlanRow]]:
    await _admin(db).create_plan(
        actor=actor,
        code=body.code,
        label=body.label,
        duration_months=body.duration_months,
        price_tzs=body.price_tzs,
        normal_price_tzs=body.normal_price_tzs,
        promotion_label=body.promotion_label,
        sort_order=body.sort_order,
        is_active=body.is_active,
        reason=body.reason,
    )
    await db.commit()
    return ApiResponse(data=await _plan_rows(db, True))


@admin_router.put("/plans/{code}", response_model=ApiResponse[list[PlatformAdminPlanRow]])
async def admin_update_plan(
    code: str,
    body: PlatformPlanUpdate,
    actor: AdminActor = Depends(_PLANS_VIEW),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlatformAdminPlanRow]]:
    """Plan metadata only: never notifies tenants, never touches existing
    subscriptions or payments."""
    await _admin(db).update_plan(
        actor=actor,
        code=code,
        reason=body.reason,
        label=body.label,
        price_tzs=body.price_tzs,
        normal_price_tzs=body.normal_price_tzs,
        clear_normal_price=body.clear_normal_price,
        promotion_label=body.promotion_label,
        clear_promotion=body.clear_promotion,
        sort_order=body.sort_order,
        internal_note=body.internal_note,
    )
    await db.commit()
    return ApiResponse(data=await _plan_rows(db, True))


async def _plan_status(
    db: AsyncSession, actor: AdminActor, code: str, action: str, reason: str
) -> list[PlatformAdminPlanRow]:
    service = _admin(db)
    if action == "archive":
        await service.archive_plan(actor=actor, code=code, reason=reason)
    else:
        await service.set_plan_active(
            actor=actor, code=code, active=action == "activate", reason=reason
        )
    await db.commit()
    return await _plan_rows(db, True)


@admin_router.post("/plans/{code}/activate", response_model=ApiResponse[list[PlatformAdminPlanRow]])
async def admin_activate_plan(
    code: str,
    body: PlatformPlanStatusChange,
    actor: AdminActor = Depends(_PLANS_VIEW),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlatformAdminPlanRow]]:
    return ApiResponse(data=await _plan_status(db, actor, code, "activate", body.reason))


@admin_router.post(
    "/plans/{code}/deactivate", response_model=ApiResponse[list[PlatformAdminPlanRow]]
)
async def admin_deactivate_plan(
    code: str,
    body: PlatformPlanStatusChange,
    actor: AdminActor = Depends(_PLANS_VIEW),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlatformAdminPlanRow]]:
    return ApiResponse(data=await _plan_status(db, actor, code, "deactivate", body.reason))


@admin_router.post("/plans/{code}/archive", response_model=ApiResponse[list[PlatformAdminPlanRow]])
async def admin_archive_plan(
    code: str,
    body: PlatformPlanStatusChange,
    actor: AdminActor = Depends(_PLANS_VIEW),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlatformAdminPlanRow]]:
    return ApiResponse(data=await _plan_status(db, actor, code, "archive", body.reason))
