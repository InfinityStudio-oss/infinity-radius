"""Access points — mounted at /api/v1/access-points. Any tenant staff
member may view; network staff (owner/admin/technician) manage."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantContext, require_tenant_role
from app.core.roles import NETWORK_ROLES, TENANT_STAFF_ROLES
from app.db.session import get_db
from app.schemas.access_points import (
    AccessPointCreate,
    AccessPointOverview,
    AccessPointRead,
    AccessPointSetupGuide,
    AccessPointUpdate,
)
from app.schemas.envelope import ApiResponse
from app.services.access_points import AccessPointService

router = APIRouter()


@router.get("", response_model=ApiResponse[AccessPointOverview])
async def list_access_points(
    search: str | None = Query(default=None, max_length=100),
    vendor: str | None = Query(default=None),
    status: str | None = Query(default=None),
    router_id: UUID | None = Query(default=None),
    location_id: UUID | None = Query(default=None),
    ctx: TenantContext = Depends(require_tenant_role(*TENANT_STAFF_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AccessPointOverview]:
    overview = await AccessPointService(db).overview(
        tenant_id=ctx.tenant_id,
        can_manage=ctx.user.has_role(*NETWORK_ROLES),
        search=search,
        vendor=vendor,
        status=status,
        router_id=router_id,
        location_id=location_id,
    )
    return ApiResponse(data=overview)


@router.get("/{ap_id}", response_model=ApiResponse[AccessPointRead])
async def get_access_point(
    ap_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*TENANT_STAFF_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AccessPointRead]:
    return ApiResponse(data=await AccessPointService(db).get(tenant_id=ctx.tenant_id, ap_id=ap_id))


@router.get("/{ap_id}/setup-guide", response_model=ApiResponse[AccessPointSetupGuide])
async def get_access_point_setup_guide(
    ap_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*NETWORK_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AccessPointSetupGuide]:
    """Network staff only: it names the router's tunnel address and LAN."""
    guide = await AccessPointService(db).setup_guide(tenant_id=ctx.tenant_id, ap_id=ap_id)
    return ApiResponse(data=guide)


@router.post("", response_model=ApiResponse[AccessPointRead], status_code=201)
async def create_access_point(
    payload: AccessPointCreate,
    ctx: TenantContext = Depends(require_tenant_role(*NETWORK_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AccessPointRead]:
    created = await AccessPointService(db).create(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, payload=payload
    )
    await db.commit()
    return ApiResponse(data=created)


@router.patch("/{ap_id}", response_model=ApiResponse[AccessPointRead])
async def update_access_point(
    ap_id: UUID,
    payload: AccessPointUpdate,
    ctx: TenantContext = Depends(require_tenant_role(*NETWORK_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AccessPointRead]:
    updated = await AccessPointService(db).update(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, ap_id=ap_id, payload=payload
    )
    await db.commit()
    return ApiResponse(data=updated)


@router.delete("/{ap_id}", status_code=204)
async def delete_access_point(
    ap_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*NETWORK_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> None:
    await AccessPointService(db).delete(tenant_id=ctx.tenant_id, actor_id=ctx.user.id, ap_id=ap_id)
    await db.commit()
