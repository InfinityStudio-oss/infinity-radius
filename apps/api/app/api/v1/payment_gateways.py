"""Tenant payment gateways — thin handlers; rules live in
app/services/payment_gateways.py. Viewing needs GATEWAY_VIEW_ROLES;
anything that changes credentials, routing or connection state needs
GATEWAY_MANAGE_ROLES (tenant owner/admin)."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantContext, require_tenant_role
from app.core.roles import GATEWAY_MANAGE_ROLES, GATEWAY_VIEW_ROLES
from app.db.session import get_db
from app.schemas.envelope import ApiResponse
from app.schemas.payment_gateways import (
    CollectionGatewayChoiceRead,
    GatewayBalanceRead,
    GatewayConnectRequest,
    GatewayDefaultRequest,
    GatewayRead,
    GatewayRotateRequest,
    GatewayVerificationRead,
    PaymentGatewaysOverviewRead,
    ProviderRead,
    WebhookAckRead,
)
from app.services import abuse_limits
from app.services.payment_gateways import PaymentGatewayService

router = APIRouter()
webhook_router = APIRouter()
provider_webhook_router = APIRouter()

_MAX_WEBHOOK_BYTES = 64 * 1024

view = require_tenant_role(*GATEWAY_VIEW_ROLES)
manage = require_tenant_role(*GATEWAY_MANAGE_ROLES)


@router.get("", response_model=ApiResponse[PaymentGatewaysOverviewRead])
async def get_payment_gateways(
    ctx: TenantContext = Depends(view),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PaymentGatewaysOverviewRead]:
    overview = await PaymentGatewayService(db).overview(
        tenant_id=ctx.tenant_id, can_manage=ctx.user.has_role(*GATEWAY_MANAGE_ROLES)
    )
    return ApiResponse(data=overview)


@router.get("/providers", response_model=ApiResponse[list[ProviderRead]])
async def list_providers(
    ctx: TenantContext = Depends(view),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ProviderRead]]:
    return ApiResponse(data=PaymentGatewayService(db).list_providers())


@router.post("", response_model=ApiResponse[GatewayRead], status_code=status.HTTP_201_CREATED)
async def connect_gateway(
    payload: GatewayConnectRequest,
    ctx: TenantContext = Depends(manage),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[GatewayRead]:
    gateway = await PaymentGatewayService(db).connect(
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user.id,
        provider=payload.provider,
        display_name=payload.display_name,
        environment=payload.environment,
        credentials=payload.credentials,
    )
    await db.commit()
    return ApiResponse(data=gateway)


@router.put("/default", response_model=ApiResponse[CollectionGatewayChoiceRead])
async def set_default_gateway(
    payload: GatewayDefaultRequest,
    ctx: TenantContext = Depends(manage),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CollectionGatewayChoiceRead]:
    choice = await PaymentGatewayService(db).set_default(
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user.id,
        collection_gateway=payload.collection_gateway,
        gateway_id=payload.gateway_id,
    )
    await db.commit()
    return ApiResponse(data=choice)


@router.post("/{gateway_id}/verify", response_model=ApiResponse[GatewayVerificationRead])
async def verify_gateway(
    gateway_id: UUID,
    ctx: TenantContext = Depends(manage),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[GatewayVerificationRead]:
    await abuse_limits.enforce(
        (abuse_limits.GATEWAY_VERIFY_PER_GATEWAY, f"payment:{ctx.tenant_id}:{gateway_id}"),
        message="Too many verification attempts. Please try again later.",
    )
    result = await PaymentGatewayService(db).verify(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, gateway_id=gateway_id
    )
    await db.commit()
    return ApiResponse(data=result)


@router.get("/{gateway_id}/balance", response_model=ApiResponse[GatewayBalanceRead])
async def get_gateway_balance(
    gateway_id: UUID,
    ctx: TenantContext = Depends(manage),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[GatewayBalanceRead]:
    """The provider's own report of the tenant's balance there (Snippe).
    Display only — never merged into the Infinity Billing wallet."""
    balance = await PaymentGatewayService(db).provider_balance(
        tenant_id=ctx.tenant_id, gateway_id=gateway_id
    )
    return ApiResponse(data=balance)


@router.put("/{gateway_id}/credentials", response_model=ApiResponse[GatewayRead])
async def rotate_gateway_credentials(
    gateway_id: UUID,
    payload: GatewayRotateRequest,
    ctx: TenantContext = Depends(manage),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[GatewayRead]:
    gateway = await PaymentGatewayService(db).rotate_credentials(
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user.id,
        gateway_id=gateway_id,
        credentials=payload.credentials,
    )
    await db.commit()
    return ApiResponse(data=gateway)


@router.post("/{gateway_id}/enable", response_model=ApiResponse[GatewayRead])
async def enable_gateway(
    gateway_id: UUID,
    ctx: TenantContext = Depends(manage),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[GatewayRead]:
    gateway = await PaymentGatewayService(db).set_enabled(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, gateway_id=gateway_id, enabled=True
    )
    await db.commit()
    return ApiResponse(data=gateway)


@router.post("/{gateway_id}/disable", response_model=ApiResponse[GatewayRead])
async def disable_gateway(
    gateway_id: UUID,
    ctx: TenantContext = Depends(manage),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[GatewayRead]:
    gateway = await PaymentGatewayService(db).set_enabled(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, gateway_id=gateway_id, enabled=False
    )
    await db.commit()
    return ApiResponse(data=gateway)


@router.delete("/{gateway_id}", response_model=ApiResponse[dict[str, bool]])
async def remove_gateway(
    gateway_id: UUID,
    ctx: TenantContext = Depends(manage),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, bool]]:
    await PaymentGatewayService(db).remove(
        tenant_id=ctx.tenant_id, actor_id=ctx.user.id, gateway_id=gateway_id
    )
    await db.commit()
    return ApiResponse(data={"removed": True})


async def _receive(
    *, public_reference: str, provider_slug: str | None, request: Request, db: AsyncSession
) -> WebhookAckRead:
    if len(public_reference) > 80 or (provider_slug is not None and len(provider_slug) > 40):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    body = await request.body()
    if len(body) > _MAX_WEBHOOK_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="Payload too large"
        )
    headers = {k.lower(): v for k, v in request.headers.items()}
    ack = await PaymentGatewayService(db).process_webhook(
        public_reference=public_reference,
        headers=headers,
        body=body,
        provider_slug=provider_slug,
    )
    await db.commit()
    return ack


@provider_webhook_router.post("/{provider}/{public_reference}", response_model=WebhookAckRead)
async def receive_provider_gateway_webhook(
    provider: str,
    public_reference: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> WebhookAckRead:
    """Called by a tenant's own payment provider at the URL shown on that
    integration. No Supabase auth: the integration is identified by its
    unguessable public reference (and must belong to `provider`), and the
    request is trusted only after the provider adapter verifies its
    signature with that tenant's own webhook secret."""
    return await _receive(
        public_reference=public_reference, provider_slug=provider, request=request, db=db
    )


@webhook_router.post("/{public_reference}", response_model=WebhookAckRead)
async def receive_gateway_webhook(
    public_reference: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> WebhookAckRead:
    """Legacy URL shape (no provider segment) — kept so any URL already
    registered with a provider keeps working."""
    return await _receive(
        public_reference=public_reference, provider_slug=None, request=request, db=db
    )
