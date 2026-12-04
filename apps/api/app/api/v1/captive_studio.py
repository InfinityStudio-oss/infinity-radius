"""Captive Portal Studio — tenant-side draft/preview/publish.

Viewing (and previewing) is open to management and network staff;
changing the draft, uploading a logo and publishing are owner/admin only.
Preview needs no publish: the studio renders the draft client-side with
the same component the live portal uses.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantContext, require_tenant_role
from app.core.images import MAX_LOGO_BYTES
from app.core.roles import MANAGEMENT_ROLES, NETWORK_ROLES
from app.db.session import get_db
from app.schemas.captive_studio import LogoUploadResult, PortalConfig, StudioState
from app.schemas.envelope import ApiResponse
from app.services.captive_studio import CaptiveStudioService

router = APIRouter()

_VIEW_ROLES = tuple(dict.fromkeys((*MANAGEMENT_ROLES, *NETWORK_ROLES)))


async def _state(db: AsyncSession, ctx: TenantContext) -> ApiResponse[StudioState]:
    state = await CaptiveStudioService(db).get_state(
        tenant_id=ctx.tenant_id, can_edit=ctx.user.has_role(*MANAGEMENT_ROLES)
    )
    return ApiResponse(data=state)


@router.get("", response_model=ApiResponse[StudioState])
async def get_studio(
    ctx: TenantContext = Depends(require_tenant_role(*_VIEW_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[StudioState]:
    return await _state(db, ctx)


@router.put("/draft", response_model=ApiResponse[StudioState])
async def save_draft(
    payload: PortalConfig,
    ctx: TenantContext = Depends(require_tenant_role(*MANAGEMENT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[StudioState]:
    await CaptiveStudioService(db).save_draft(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, config=payload
    )
    await db.commit()
    return await _state(db, ctx)


@router.post("/publish", response_model=ApiResponse[StudioState])
async def publish(
    ctx: TenantContext = Depends(require_tenant_role(*MANAGEMENT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[StudioState]:
    await CaptiveStudioService(db).publish(tenant_id=ctx.tenant_id, actor_id=ctx.user.id)
    await db.commit()
    return await _state(db, ctx)


@router.post("/discard", response_model=ApiResponse[StudioState])
async def discard_draft(
    ctx: TenantContext = Depends(require_tenant_role(*MANAGEMENT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[StudioState]:
    await CaptiveStudioService(db).discard_draft(tenant_id=ctx.tenant_id, actor_id=ctx.user.id)
    await db.commit()
    return await _state(db, ctx)


@router.post("/logo", response_model=ApiResponse[LogoUploadResult], status_code=201)
async def upload_logo(
    request: Request,
    ctx: TenantContext = Depends(require_tenant_role(*MANAGEMENT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[LogoUploadResult]:
    """The raw image bytes are the request body. Streamed with a hard cap
    so an oversized upload is cut off instead of buffered whole; the type
    is then decided from the bytes themselves, never the declared MIME."""
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_LOGO_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Logos must be 512 KB or smaller",
            )
        chunks.append(chunk)
    result = await CaptiveStudioService(db).upload_logo(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, data=b"".join(chunks)
    )
    await db.commit()
    return ApiResponse(data=result)
