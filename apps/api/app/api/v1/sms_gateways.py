"""Tenant SMS gateways, mounted at /api/v1/sms/gateways, plus the delivery
callback (webhook_router, /api/v1/webhooks/sms) and the Super Admin view
(admin_router, /api/v1/super-admin/sms).

Credentials are write-only: they arrive in connect/replace bodies and are
never returned by any route here.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantContext, require_tenant_role
from app.core.roles import (
    SMS_CONFIGURE_ROLES,
    SMS_SEND_ROLES,
    SMS_VIEW_ROLES,
    Role,
)
from app.core.security import AuthenticatedUser, require_role
from app.db.session import get_db
from app.integrations.sms.registry import adapter_for
from app.models.experience import SmsMessage, TenantSmsGateway
from app.models.tenancy import Tenant
from app.payment_gateways.credentials import credential_storage_available
from app.schemas.envelope import ApiResponse
from app.schemas.sms import (
    AdminTenantSmsRow,
    SmsBalanceRead,
    SmsGatewayConnect,
    SmsGatewayCredentialsReplace,
    SmsGatewayRead,
    SmsGatewaySenderChange,
    SmsGatewaysOverview,
    SmsGatewayStats,
    SmsGatewayTestRequest,
    SmsGatewayTestResult,
    SmsMessageRead,
    SmsProviderCatalogItem,
)
from app.services import abuse_limits
from app.services.sms import SmsService
from app.services.sms_gateways import SmsGatewayService

router = APIRouter()
webhook_router = APIRouter()
admin_router = APIRouter()


def _webhook_url(gateway: TenantSmsGateway) -> str | None:
    adapter = adapter_for(gateway.provider)
    settings = get_settings()
    if adapter is None or not adapter.supports_delivery_webhook or not settings.public_api_domain:
        return None
    return (
        f"https://{settings.public_api_domain}{settings.api_v1_prefix}"
        f"/webhooks/sms/{gateway.provider}/{gateway.id}"
    )


def _read(
    gateway: TenantSmsGateway, stats: dict[UUID, SmsGatewayStats] | None = None
) -> SmsGatewayRead:
    data = SmsGatewayRead.model_validate(gateway)
    data.webhook_url = _webhook_url(gateway)
    if stats is not None:
        data.stats = stats.get(
            gateway.id,
            SmsGatewayStats(sent_30d=0, delivered_30d=0, failed_30d=0, last_message_at=None),
        )
    return data


async def _gateway_stats(db: AsyncSession, tenant_id: UUID) -> dict[UUID, SmsGatewayStats]:
    since = datetime.now(UTC) - timedelta(days=30)
    rows = (
        await db.execute(
            select(
                SmsMessage.gateway_id,
                func.count(case((SmsMessage.status.in_(("sent", "delivered")), 1))),
                func.count(case((SmsMessage.status == "delivered", 1))),
                func.count(case((SmsMessage.status.in_(("failed", "rejected", "unknown")), 1))),
                func.max(SmsMessage.created_at),
            )
            .where(
                SmsMessage.tenant_id == tenant_id,
                SmsMessage.gateway_id.is_not(None),
                SmsMessage.created_at >= since,
            )
            .group_by(SmsMessage.gateway_id)
        )
    ).all()
    return {
        r[0]: SmsGatewayStats(
            sent_30d=r[1], delivered_30d=r[2], failed_30d=r[3], last_message_at=r[4]
        )
        for r in rows
    }


@router.get("", response_model=ApiResponse[SmsGatewaysOverview])
async def get_sms_gateways(
    ctx: TenantContext = Depends(require_tenant_role(*SMS_VIEW_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsGatewaysOverview]:
    service = SmsGatewayService(db)
    stats = await _gateway_stats(db, ctx.tenant_id)
    return ApiResponse(
        data=SmsGatewaysOverview(
            catalog=[SmsProviderCatalogItem(**item) for item in service.catalog()],
            gateways=[_read(g, stats) for g in await service.list(tenant_id=ctx.tenant_id)],
            credential_storage_available=credential_storage_available(),
            sms_enabled=get_settings().sms_enabled,
            can_manage=ctx.user.has_role(*SMS_CONFIGURE_ROLES),
        )
    )


@router.post("", response_model=ApiResponse[SmsGatewayRead], status_code=status.HTTP_201_CREATED)
async def connect_sms_gateway(
    payload: SmsGatewayConnect,
    ctx: TenantContext = Depends(require_tenant_role(*SMS_CONFIGURE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsGatewayRead]:
    row = await SmsGatewayService(db).connect(
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user.id,
        provider=payload.provider,
        display_name=payload.display_name,
        sender_id=payload.sender_id,
        environment=payload.environment,
        credentials=payload.credentials,
    )
    await db.commit()
    return ApiResponse(data=_read(row))


@router.post("/{gateway_id}/test", response_model=ApiResponse[SmsGatewayTestResult])
async def send_sms_gateway_test(
    gateway_id: UUID,
    payload: SmsGatewayTestRequest,
    ctx: TenantContext = Depends(require_tenant_role(*SMS_SEND_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsGatewayTestResult]:
    await abuse_limits.enforce(
        (abuse_limits.SMS_TEST_PER_TENANT, str(ctx.tenant_id)),
        message="Too many test messages this hour. Please try again later.",
    )
    service = SmsGatewayService(db)
    message = await service.send_test(
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user.id,
        gateway_id=gateway_id,
        phone=payload.phone,
        language=payload.language,
    )
    await db.commit()
    gateway = await service.get(tenant_id=ctx.tenant_id, gateway_id=gateway_id)
    return ApiResponse(
        data=SmsGatewayTestResult(
            gateway=_read(gateway), message=SmsMessageRead.model_validate(message)
        )
    )


@router.put("/{gateway_id}/credentials", response_model=ApiResponse[SmsGatewayRead])
async def replace_sms_gateway_credentials(
    gateway_id: UUID,
    payload: SmsGatewayCredentialsReplace,
    ctx: TenantContext = Depends(require_tenant_role(*SMS_CONFIGURE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsGatewayRead]:
    row = await SmsGatewayService(db).replace_credentials(
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user.id,
        gateway_id=gateway_id,
        credentials=payload.credentials,
        sender_id=payload.sender_id,
    )
    await db.commit()
    return ApiResponse(data=_read(row))


@router.put("/{gateway_id}/sender", response_model=ApiResponse[SmsGatewayRead])
async def change_sms_gateway_sender(
    gateway_id: UUID,
    payload: SmsGatewaySenderChange,
    ctx: TenantContext = Depends(require_tenant_role(*SMS_CONFIGURE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsGatewayRead]:
    row = await SmsGatewayService(db).change_sender(
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user.id,
        gateway_id=gateway_id,
        sender_id=payload.sender_id,
    )
    await db.commit()
    return ApiResponse(data=_read(row))


@router.post("/{gateway_id}/verify", response_model=ApiResponse[SmsGatewayRead])
async def verify_sms_gateway(
    gateway_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*SMS_CONFIGURE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsGatewayRead]:
    """Checks the stored credentials again. Sends nothing."""
    await abuse_limits.enforce(
        (abuse_limits.GATEWAY_VERIFY_PER_GATEWAY, f"sms:{ctx.tenant_id}:{gateway_id}"),
        message="Too many verification attempts. Please try again later.",
    )
    row = await SmsGatewayService(db).reverify(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, gateway_id=gateway_id
    )
    await db.commit()
    return ApiResponse(data=_read(row))


@router.post("/{gateway_id}/default", response_model=ApiResponse[SmsGatewayRead])
async def set_default_sms_gateway(
    gateway_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*SMS_CONFIGURE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsGatewayRead]:
    row = await SmsGatewayService(db).set_default(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, gateway_id=gateway_id
    )
    await db.commit()
    return ApiResponse(data=_read(row))


@router.post("/{gateway_id}/disable", response_model=ApiResponse[SmsGatewayRead])
async def disable_sms_gateway(
    gateway_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*SMS_CONFIGURE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsGatewayRead]:
    row = await SmsGatewayService(db).disable(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, gateway_id=gateway_id
    )
    await db.commit()
    return ApiResponse(data=_read(row))


@router.delete("/{gateway_id}", response_model=ApiResponse[dict[str, bool]])
async def disconnect_sms_gateway(
    gateway_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*SMS_CONFIGURE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, bool]]:
    await SmsGatewayService(db).disconnect(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, gateway_id=gateway_id
    )
    await db.commit()
    return ApiResponse(data={"disconnected": True})


@router.get("/{gateway_id}/balance", response_model=ApiResponse[SmsBalanceRead])
async def get_sms_gateway_balance(
    gateway_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*SMS_CONFIGURE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsBalanceRead]:
    result = await SmsGatewayService(db).balance(tenant_id=ctx.tenant_id, gateway_id=gateway_id)
    return ApiResponse(data=SmsBalanceRead(**result))


@router.post("/messages/{message_id}/refresh", response_model=ApiResponse[SmsMessageRead])
async def refresh_sms_message_status(
    message_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*SMS_VIEW_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SmsMessageRead]:
    message = await SmsService(db).refresh_status(tenant_id=ctx.tenant_id, message_id=message_id)
    await db.commit()
    return ApiResponse(data=SmsMessageRead.model_validate(message))


# --- delivery callbacks (public, token-checked) --------------------------------


@webhook_router.post("/nextsms/{gateway_id}")
async def nextsms_delivery_callback(
    gateway_id: UUID, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    """NextSMS POSTs {"token", "messageId", "status", "id"} and waits 5 s
    without retrying. The token is the tenant's own Verify Token, stored
    sealed with its credentials; anything else gets 401."""
    try:
        body: Any = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return JSONResponse({"ok": False}, status_code=400)
    token = body.get("token")
    message_id = body.get("messageId")
    raw_status = body.get("status")
    if not isinstance(token, str) or message_id is None or not isinstance(raw_status, str):
        return JSONResponse({"ok": False}, status_code=400)
    ok = await SmsGatewayService(db).apply_callback(
        gateway_id=gateway_id,
        token=token,
        provider_reference=str(message_id),
        raw_status=raw_status,
    )
    if not ok:
        return JSONResponse({"ok": False}, status_code=401)
    await db.commit()
    return JSONResponse({"ok": True})


_MAX_WEBHOOK_BODY = 64 * 1024


@webhook_router.post("/swalasms/{gateway_id}")
async def swalasms_delivery_webhook(
    gateway_id: UUID, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    """SwalaSMS signs the exact JSON body with HMAC SHA-256 using the
    endpoint's signing secret and sends the hex digest in
    X-SwalaSMS-Signature. The secret is the tenant's own, stored sealed
    with its credentials; an unsigned or wrongly signed call gets 401 and
    changes nothing. The id in the path is the gateway's, never the
    tenant's."""
    body = await request.body()
    if len(body) > _MAX_WEBHOOK_BODY:
        return JSONResponse({"ok": False}, status_code=413)
    ok = await SmsGatewayService(db).apply_signed_callback(
        provider="swalasms",
        gateway_id=gateway_id,
        body=body,
        signature=request.headers.get("X-SwalaSMS-Signature"),
    )
    if not ok:
        return JSONResponse({"ok": False}, status_code=401)
    await db.commit()
    return JSONResponse({"ok": True})


# --- Super Admin -----------------------------------------------------------------


@admin_router.get("", response_model=ApiResponse[list[AdminTenantSmsRow]])
async def admin_sms_overview(
    _: AuthenticatedUser = Depends(require_role(Role.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[AdminTenantSmsRow]]:
    """Per-tenant provider health and 30-day volume. Selects explicit
    columns only: the credential blob is never even loaded."""
    since = datetime.now(UTC) - timedelta(days=30)
    gateway_rows = (
        await db.execute(
            select(
                TenantSmsGateway.tenant_id,
                TenantSmsGateway.provider,
                TenantSmsGateway.status,
                TenantSmsGateway.sender_id,
                TenantSmsGateway.last_verified_at,
                TenantSmsGateway.last_error,
                TenantSmsGateway.is_default,
            )
        )
    ).all()
    counts = (
        await db.execute(
            select(
                SmsMessage.tenant_id,
                func.count(case((SmsMessage.status == "sent", 1))),
                func.count(case((SmsMessage.status == "delivered", 1))),
                func.count(case((SmsMessage.status.in_(("failed", "rejected", "unknown")), 1))),
                func.count(case((SmsMessage.status == "not_sent", 1))),
            )
            .where(SmsMessage.created_at >= since)
            .group_by(SmsMessage.tenant_id)
        )
    ).all()
    tenant_ids = {r[0] for r in gateway_rows} | {r[0] for r in counts}
    names: dict[UUID, str] = {}
    if tenant_ids:
        for tid, tname in (
            await db.execute(select(Tenant.id, Tenant.name).where(Tenant.id.in_(tenant_ids)))
        ).all():
            names[tid] = tname
    by_tenant: dict[UUID, list[Any]] = {}
    for row in gateway_rows:
        by_tenant.setdefault(row[0], []).append(row)
    count_map = {r[0]: r[1:] for r in counts}
    out = []
    for tenant_id in tenant_ids:
        gateways = by_tenant.get(tenant_id, [])
        primary = next((g for g in gateways if g[6]), gateways[0] if gateways else None)
        sent, delivered, failed, not_sent = count_map.get(tenant_id, (0, 0, 0, 0))
        out.append(
            AdminTenantSmsRow(
                tenant_id=tenant_id,
                tenant_name=names.get(tenant_id, "—"),
                provider=primary[1] if primary else None,
                gateway_status=primary[2] if primary else None,
                sender_id=primary[3] if primary else None,
                last_verified_at=primary[4] if primary else None,
                last_error=primary[5] if primary else None,
                gateways=len(gateways),
                sent_30d=sent,
                delivered_30d=delivered,
                failed_30d=failed,
                not_sent_30d=not_sent,
            )
        )
    out.sort(key=lambda r: r.tenant_name.lower())
    return ApiResponse(data=out)
