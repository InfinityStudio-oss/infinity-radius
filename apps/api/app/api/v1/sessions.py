"""Connectivity sessions — read-only, thin route handlers, logic in SessionService."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantContext, require_tenant_role
from app.core.pagination import ListParams, build_pagination_meta, list_params
from app.core.roles import TENANT_STAFF_ROLES
from app.db.session import get_db
from app.schemas.envelope import ApiListResponse, ApiResponse
from app.schemas.network_ops import LiveSessionPage
from app.schemas.sessions import SessionRead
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


@router.get("/{session_id}", response_model=ApiResponse[SessionRead])
async def get_session(
    session_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*TENANT_STAFF_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SessionRead]:
    service = SessionService(db)
    session = await service.get(tenant_id=ctx.tenant_id, session_id=session_id)
    return ApiResponse(data=SessionRead.model_validate(session))
