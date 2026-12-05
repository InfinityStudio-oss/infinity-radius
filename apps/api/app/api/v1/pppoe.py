"""PPPoE subscribers — mounted at /api/v1/pppoe. Expiry sweep at
/api/v1/internal/pppoe/expire-due (internal HMAC auth, for a scheduler)."""

from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantContext, require_tenant_role
from app.core.internal_auth import require_internal_auth
from app.core.pagination import ListParams, build_pagination_meta
from app.core.roles import PPPOE_MANAGE_ROLES, PPPOE_VIEW_ROLES
from app.db.session import get_db
from app.schemas.envelope import ApiListResponse, ApiResponse
from app.schemas.pppoe import (
    PppoeAccountRead,
    PppoeCreate,
    PppoeCredentialReveal,
    PppoeDisconnectResult,
    PppoeLiveSessions,
    PppoePasswordReset,
    PppoeSetupRead,
    PppoeSuspend,
    PppoeUpdate,
)
from app.services.pppoe import AccountView, PppoeService, effective_status, setup_status
from app.services.sms_events import notify_pppoe_account_created

router = APIRouter()
internal_router = APIRouter()

_STATUS_PATTERN = "^(PENDING|ACTIVE|SUSPENDED|EXPIRED|DISABLED)$"


def _read(view: AccountView) -> PppoeAccountRead:
    a = view.account
    return PppoeAccountRead(
        id=a.id,
        username=a.username,
        customer_id=a.customer_id,
        customer_name=view.customer_name,
        customer_phone=view.customer_phone,
        package_id=a.package_id,
        package_name=view.package_name,
        router_id=a.router_id,
        router_name=view.router_name,
        status=effective_status(a),
        radius_sync_status=a.radius_sync_status,
        radius_sync_error=a.radius_sync_error,
        radius_synced_at=a.radius_synced_at,
        expires_at=a.expires_at,
        suspended_reason=a.suspended_reason,
        notes=a.notes,
        password_changed_at=a.password_changed_at,
        created_at=a.created_at,
        updated_at=a.updated_at,
    )


async def _fresh(db: AsyncSession, tenant_id: UUID, account_id: UUID) -> PppoeAccountRead:
    return _read(await PppoeService(db).view(tenant_id, account_id))


@router.get("/setup", response_model=ApiResponse[PppoeSetupRead])
async def get_pppoe_setup(
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_VIEW_ROLES)),
) -> ApiResponse[PppoeSetupRead]:
    s = setup_status()
    return ApiResponse(
        data=PppoeSetupRead(
            transport=s.transport,
            can_provision=s.can_provision,
            can_query_routers=s.can_query_routers,
            can_manage=ctx.user.has_role(*PPPOE_MANAGE_ROLES),
        )
    )


@router.get("", response_model=ApiListResponse[PppoeAccountRead])
async def list_pppoe_accounts(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    search: str | None = Query(default=None, max_length=64),
    status_filter: str | None = Query(default=None, alias="status", pattern=_STATUS_PATTERN),
    router_id: UUID | None = None,
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_VIEW_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiListResponse[PppoeAccountRead]:
    views, total = await PppoeService(db).list(
        tenant_id=ctx.tenant_id,
        search=search,
        status=status_filter,
        router_id=router_id,
        page=page,
        page_size=page_size,
    )
    meta = build_pagination_meta(
        total=total, params=ListParams(page=page, page_size=page_size, search=search, sort=None)
    )
    return ApiListResponse(data=[_read(v) for v in views], meta=meta)


@router.get("/export.csv")
async def export_pppoe_accounts(
    search: str | None = Query(default=None, max_length=64),
    status_filter: str | None = Query(default=None, alias="status", pattern=_STATUS_PATTERN),
    router_id: UUID | None = None,
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_VIEW_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> Response:
    body = await PppoeService(db).export_csv(
        tenant_id=ctx.tenant_id, search=search, status=status_filter, router_id=router_id
    )
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="pppoe-users.csv"'},
    )


@router.get("/sessions", response_model=ApiResponse[PppoeLiveSessions])
async def get_pppoe_live_sessions(
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_VIEW_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PppoeLiveSessions]:
    return ApiResponse(
        data=PppoeLiveSessions(**await PppoeService(db).live_sessions(tenant_id=ctx.tenant_id))
    )


@router.get("/{account_id}", response_model=ApiResponse[PppoeAccountRead])
async def get_pppoe_account(
    account_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_VIEW_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PppoeAccountRead]:
    return ApiResponse(data=await _fresh(db, ctx.tenant_id, account_id))


@router.post(
    "", response_model=ApiResponse[PppoeCredentialReveal], status_code=status.HTTP_201_CREATED
)
async def create_pppoe_account(
    payload: PppoeCreate,
    background: BackgroundTasks,
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_MANAGE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PppoeCredentialReveal]:
    account, password = await PppoeService(db).create(
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user.id,
        customer_id=payload.customer_id,
        package_id=payload.package_id,
        router_id=payload.router_id,
        username=payload.username,
        password=payload.password,
        expires_at=payload.expires_at,
        notes=payload.notes,
    )
    await db.commit()
    if payload.send_sms:
        background.add_task(
            notify_pppoe_account_created, tenant_id=ctx.tenant_id, account_id=account.id
        )
    return ApiResponse(
        data=PppoeCredentialReveal(
            account=await _fresh(db, ctx.tenant_id, account.id), password=password
        )
    )


@router.patch("/{account_id}", response_model=ApiResponse[PppoeAccountRead])
async def update_pppoe_account(
    account_id: UUID,
    payload: PppoeUpdate,
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_MANAGE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PppoeAccountRead]:
    await PppoeService(db).update(
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user.id,
        account_id=account_id,
        package_id=payload.package_id,
        router_id=payload.router_id,
        expires_at=payload.expires_at,
        clear_expiry=payload.clear_expiry,
        notes=payload.notes,
    )
    await db.commit()
    return ApiResponse(data=await _fresh(db, ctx.tenant_id, account_id))


async def _lifecycle(
    action: str, account_id: UUID, ctx: TenantContext, db: AsyncSession, **kwargs: object
) -> ApiResponse[PppoeAccountRead]:
    service = PppoeService(db)
    await getattr(service, action)(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, account_id=account_id, **kwargs
    )
    await db.commit()
    return ApiResponse(data=await _fresh(db, ctx.tenant_id, account_id))


@router.post("/{account_id}/suspend", response_model=ApiResponse[PppoeAccountRead])
async def suspend_pppoe_account(
    account_id: UUID,
    payload: PppoeSuspend,
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_MANAGE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PppoeAccountRead]:
    return await _lifecycle("suspend", account_id, ctx, db, reason=payload.reason)


@router.post("/{account_id}/reactivate", response_model=ApiResponse[PppoeAccountRead])
async def reactivate_pppoe_account(
    account_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_MANAGE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PppoeAccountRead]:
    return await _lifecycle("reactivate", account_id, ctx, db)


@router.post("/{account_id}/renew", response_model=ApiResponse[PppoeAccountRead])
async def renew_pppoe_account(
    account_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_MANAGE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PppoeAccountRead]:
    return await _lifecycle("renew", account_id, ctx, db)


@router.post("/{account_id}/disable", response_model=ApiResponse[PppoeAccountRead])
async def disable_pppoe_account(
    account_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_MANAGE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PppoeAccountRead]:
    return await _lifecycle("disable", account_id, ctx, db)


@router.post("/{account_id}/resync", response_model=ApiResponse[PppoeAccountRead])
async def resync_pppoe_account(
    account_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_MANAGE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PppoeAccountRead]:
    return await _lifecycle("resync", account_id, ctx, db)


@router.post("/{account_id}/reset-password", response_model=ApiResponse[PppoeCredentialReveal])
async def reset_pppoe_password(
    account_id: UUID,
    payload: PppoePasswordReset,
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_MANAGE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PppoeCredentialReveal]:
    _, password = await PppoeService(db).reset_password(
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user.id,
        account_id=account_id,
        password=payload.password,
    )
    await db.commit()
    return ApiResponse(
        data=PppoeCredentialReveal(
            account=await _fresh(db, ctx.tenant_id, account_id), password=password
        )
    )


@router.post("/{account_id}/disconnect", response_model=ApiResponse[PppoeDisconnectResult])
async def disconnect_pppoe_session(
    account_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*PPPOE_MANAGE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PppoeDisconnectResult]:
    result = await PppoeService(db).disconnect(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, account_id=account_id
    )
    await db.commit()
    return ApiResponse(data=PppoeDisconnectResult(**result))


@internal_router.post("/pppoe/expire-due", dependencies=[Depends(require_internal_auth)])
async def expire_due_pppoe_accounts(db: AsyncSession = Depends(get_db)) -> dict[str, int]:
    result = await PppoeService(db).expire_due()
    await db.commit()
    return result
