"""Tenant SMS — mounted at /api/v1/sms.

Viewing (overview, templates, delivery log) is for management and customer
care; changing settings/templates and sending is owner/admin only.
"""

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantContext, require_tenant_role
from app.core.pagination import ListParams, build_pagination_meta
from app.core.roles import MANAGEMENT_ROLES, Role
from app.db.session import get_db
from app.schemas.envelope import ApiListResponse, ApiResponse
from app.schemas.sms import (
    SmsMessageRead,
    SmsOverview,
    SmsSendRequest,
    SmsSendResult,
    SmsSettingsUpdate,
    SmsTemplatePreview,
    SmsTemplatePreviewRequest,
    SmsTemplateRead,
    SmsTemplateUpdate,
)
from app.services.sms import SmsService

router = APIRouter()

_VIEW_ROLES = (*MANAGEMENT_ROLES, Role.CUSTOMER_CARE)
_EVENT = Path(pattern="^[a-z_]{3,40}$")
_LANG = Path(pattern="^(en|sw)$")


@router.get("", response_model=ApiResponse[SmsOverview])
async def get_sms_overview(
    ctx: TenantContext = Depends(require_tenant_role(*_VIEW_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsOverview]:
    return ApiResponse(
        data=await SmsService(db).overview(
            tenant_id=ctx.tenant_id, can_manage=ctx.user.has_role(*MANAGEMENT_ROLES)
        )
    )


@router.put("/settings", response_model=ApiResponse[SmsOverview])
async def update_sms_settings(
    payload: SmsSettingsUpdate,
    ctx: TenantContext = Depends(require_tenant_role(*MANAGEMENT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsOverview]:
    service = SmsService(db)
    await service.update_settings(tenant_id=ctx.tenant_id, actor_id=ctx.user.id, payload=payload)
    await db.commit()
    return ApiResponse(data=await service.overview(tenant_id=ctx.tenant_id, can_manage=True))


@router.get("/templates", response_model=ApiResponse[list[SmsTemplateRead]])
async def list_sms_templates(
    ctx: TenantContext = Depends(require_tenant_role(*_VIEW_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SmsTemplateRead]]:
    return ApiResponse(data=await SmsService(db).templates(tenant_id=ctx.tenant_id))


@router.post("/templates/preview", response_model=ApiResponse[SmsTemplatePreview])
async def preview_sms_template(
    payload: SmsTemplatePreviewRequest,
    ctx: TenantContext = Depends(require_tenant_role(*_VIEW_ROLES)),
) -> ApiResponse[SmsTemplatePreview]:
    return ApiResponse(data=SmsService.preview(event=payload.event, body=payload.body))


@router.put("/templates/{event}/{language}", response_model=ApiResponse[list[SmsTemplateRead]])
async def save_sms_template(
    payload: SmsTemplateUpdate,
    event: str = _EVENT,
    language: str = _LANG,
    ctx: TenantContext = Depends(require_tenant_role(*MANAGEMENT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SmsTemplateRead]]:
    service = SmsService(db)
    await service.save_template(
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user.id,
        event=event,
        language=language,
        body=payload.body,
    )
    await db.commit()
    return ApiResponse(data=await service.templates(tenant_id=ctx.tenant_id))


@router.delete("/templates/{event}/{language}", response_model=ApiResponse[list[SmsTemplateRead]])
async def reset_sms_template(
    event: str = _EVENT,
    language: str = _LANG,
    ctx: TenantContext = Depends(require_tenant_role(*MANAGEMENT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SmsTemplateRead]]:
    service = SmsService(db)
    await service.reset_template(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, event=event, language=language
    )
    await db.commit()
    return ApiResponse(data=await service.templates(tenant_id=ctx.tenant_id))


@router.post("/send", response_model=ApiResponse[SmsSendResult])
async def send_sms(
    payload: SmsSendRequest,
    ctx: TenantContext = Depends(require_tenant_role(*MANAGEMENT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsSendResult]:
    result = await SmsService(db).send_manual(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, payload=payload
    )
    await db.commit()
    return ApiResponse(data=result)


@router.get("/messages", response_model=ApiListResponse[SmsMessageRead])
async def list_sms_messages(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    status: str | None = Query(
        default=None, pattern="^(queued|sent|delivered|failed|rejected|unknown|not_sent)$"
    ),
    event: str | None = Query(default=None, pattern="^[a-z_]{3,40}$"),
    ctx: TenantContext = Depends(require_tenant_role(*_VIEW_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiListResponse[SmsMessageRead]:
    items, total = await SmsService(db).messages(
        tenant_id=ctx.tenant_id, page=page, page_size=page_size, status=status, event=event
    )
    params = ListParams(page=page, page_size=page_size, search=None, sort=None)
    meta = build_pagination_meta(total=total, params=params)
    return ApiListResponse(
        data=[SmsMessageRead.model_validate(m) for m in items], meta=meta
    )
