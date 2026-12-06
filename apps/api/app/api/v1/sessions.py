"""Connectivity sessions — read-only, thin route handlers, logic in SessionService."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantContext, require_tenant_role
from app.core.pagination import ListParams, build_pagination_meta, list_params
from app.core.roles import NETWORK_ROLES, TENANT_STAFF_ROLES
from app.db.session import get_db
from app.schemas.envelope import ApiListResponse, ApiResponse
from app.schemas.live_sessions import (
    DisconnectOutcome,
    HotspotDisconnectRequest,
    UnifiedLiveSessions,
)
from app.schemas.network_ops import LiveSessionPage
from app.schemas.sessions import SessionRead
from app.services.live_sessions import LiveSessionsService
from app.services.network_ops import LiveSessionService
from app.services.sessions import SessionService

router = APIRouter()


@router.get("", response_model=ApiListResponse[SessionRead])
async def list_sessions(
    params: ListParams = Depends(list_params),
    ctx: TenantContext = Depends(require_tenant_role(*TENANT_STAFF_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiListResponse[SessionRead]:
    service = SessionService(db)
    items, total = await service.list(tenant_id=ctx.tenant_id, params=params)
    return ApiListResponse(
        data=[SessionRead.model_validate(item) for item in items],
        meta=build_pagination_meta(total=total, params=params),
    )


@router.get("/live", response_model=ApiResponse[LiveSessionPage])
async def list_live_sessions(
    state: str | None = Query(default=None, pattern="^(active|closed)$"),
    router_id: UUID | None = Query(default=None),
    location_id: UUID | None = Query(default=None),
    package_id: UUID | None = Query(default=None),
    customer_id: UUID | None = Query(default=None),
    search: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: TenantContext = Depends(require_tenant_role(*TENANT_STAFF_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[LiveSessionPage]:
    """Sessions enriched with customer, package, router/site and device —
    every join pinned to the caller's tenant. Rows exist only once RADIUS
    accounting writes them; see app/services/network_ops.py."""
    result = await LiveSessionService(db).list(
        tenant_id=ctx.tenant_id,
        state=state,
        router_id=router_id,
        location_id=location_id,
        package_id=package_id,
        customer_id=customer_id,
        search=search,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(data=result)


@router.get("/unified", response_model=ApiResponse[UnifiedLiveSessions])
async def list_unified_live_sessions(
    access_type: str | None = Query(default=None, pattern="^(hotspot|pppoe)$"),
    router_id: UUID | None = Query(default=None),
    search: str | None = Query(default=None, max_length=100),
    ctx: TenantContext = Depends(require_tenant_role(*TENANT_STAFF_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[UnifiedLiveSessions]:
    """Hotspot and PPPoE sessions the tenant's routers report right now,
    via the Network Agent. `setup_required` (with what is missing) when
    there is no agent or no reachable router; never an empty-looking list."""
    result = await LiveSessionsService(db).live(
        tenant_id=ctx.tenant_id,
        can_manage=ctx.user.has_role(*NETWORK_ROLES),
        access_type=access_type,
        router_id=router_id,
        search=search,
    )
    return ApiResponse(data=result)


@router.post("/hotspot/disconnect", response_model=ApiResponse[DisconnectOutcome])
async def disconnect_hotspot_session(
    payload: HotspotDisconnectRequest,
    ctx: TenantContext = Depends(require_tenant_role(*NETWORK_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[DisconnectOutcome]:
    """PPPoE sessions disconnect through POST /pppoe/{account_id}/disconnect."""
    outcome = await LiveSessionsService(db).disconnect_hotspot(
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user.id,
        router_id=payload.router_id,
        session_id=payload.session_id,
    )
    await db.commit()
    return ApiResponse(data=DisconnectOutcome.model_validate(outcome))


@router.get("/{session_id}", response_model=ApiResponse[SessionRead])
async def get_session(
    session_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*TENANT_STAFF_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SessionRead]:
    service = SessionService(db)
    session = await service.get(tenant_id=ctx.tenant_id, session_id=session_id)
    return ApiResponse(data=SessionRead.model_validate(session))
