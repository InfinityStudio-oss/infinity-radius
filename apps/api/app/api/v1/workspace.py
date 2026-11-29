"""Workspace top bar: global search and notifications. Tenant staff only;
each category inside is further limited by role (app/services/workspace.py)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantContext, require_tenant_role
from app.core.roles import TENANT_STAFF_ROLES
from app.db.session import get_db
from app.schemas.envelope import ApiResponse
from app.schemas.workspace import NotificationFeed, SearchResults
from app.services.workspace import MAX_QUERY, WorkspaceService

router = APIRouter()
staff = require_tenant_role(*TENANT_STAFF_ROLES)


@router.get("/search", response_model=ApiResponse[SearchResults])
async def global_search(
    q: str = Query(default="", max_length=MAX_QUERY, description="At least 2 characters"),
    ctx: TenantContext = Depends(staff),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SearchResults]:
    results = await WorkspaceService(db).search(
        tenant_id=ctx.tenant_id, roles=list(ctx.user.roles), query=q
    )
    return ApiResponse(data=results)


@router.get("/notifications", response_model=ApiResponse[NotificationFeed])
async def notifications(
    ctx: TenantContext = Depends(staff),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[NotificationFeed]:
    feed = await WorkspaceService(db).notifications(
        tenant_id=ctx.tenant_id, roles=list(ctx.user.roles)
    )
    return ApiResponse(data=feed)
