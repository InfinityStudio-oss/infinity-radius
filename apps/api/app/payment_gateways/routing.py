"""Deterministic collection-gateway resolution.

Priority:
    1. an explicitly requested gateway (must belong to the tenant and be usable)
    2. the tenant's saved choice (tenant_payment_preferences)
    3. no saved choice -> the Infinity Billing Gateway, exactly as every
       tenant collected before this feature existed (explicit=False)

There is NO fallback. If the selected tenant gateway is disabled,
unverified or cannot collect, resolution fails with a clear error — it is
never silently swapped for the Infinity Billing Gateway, because sending
the same customer through a second provider after the first one may
already have charged them is how duplicate charges happen.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import DomainValidationError
from app.models.payment_gateways import TenantPaymentGateway
from app.payment_gateways.base import GatewayCapability, WebhookSupport
from app.payment_gateways.registry import get_provider_registry
from app.repositories.payment_gateways import (
    TenantPaymentGatewayRepository,
    TenantPaymentPreferenceRepository,
)


class CollectionRoute(StrEnum):
    INFINITY_BILLING = "infinity_billing"
    TENANT_GATEWAY = "tenant_gateway"


class GatewayStatus(StrEnum):
    UNVERIFIED = "unverified"
    CONNECTED = "connected"
    INVALID_CREDENTIALS = "invalid_credentials"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    CONFIGURATION_INCOMPLETE = "configuration_incomplete"


@dataclass(frozen=True)
class ResolvedGateway:
    route: CollectionRoute
    gateway: TenantPaymentGateway | None
    # False only for the legacy "never chose" default.
    explicit: bool


class GatewayUnavailableError(DomainValidationError):
    pass


def gateway_can_collect(gateway: TenantPaymentGateway) -> bool:
    """The single default-eligibility rule: platform switch on, gateway
    enabled, credentials saved, last verification succeeded, and a
    registered adapter that declares the collections capability."""
    if not get_settings().tenant_gateway_collections_enabled:
        return False
    if not gateway.is_enabled or gateway.status != GatewayStatus.CONNECTED:
        return False
    if not gateway.encrypted_credentials:
        return False
    adapter = get_provider_registry().get_adapter(gateway.provider)
    return adapter is not None and adapter.supports(GatewayCapability.COLLECTIONS)


def gateway_webhook_url(gateway: TenantPaymentGateway) -> str | None:
    """This integration's webhook URL: the provider slug plus its random
    public reference — never a tenant or gateway UUID. None when the
    provider has no verifiable webhooks or no public domain is set."""
    settings = get_settings()
    definition = get_provider_registry().get_definition(gateway.provider)
    if (
        definition is None
        or not definition.supports(GatewayCapability.WEBHOOKS)
        or definition.webhook_support is not WebhookSupport.SIGNED
        or not settings.public_api_domain
    ):
        return None
    return (
        f"https://{settings.public_api_domain}{settings.api_v1_prefix}"
        f"/webhooks/payment-gateways/{gateway.provider.lower()}/{gateway.public_reference}"
    )


def gateway_requires_customer_details(gateway: TenantPaymentGateway | None) -> bool:
    if gateway is None:
        return False
    definition = get_provider_registry().get_definition(gateway.provider)
    return bool(definition and definition.requires_customer_details)


def _ensure_usable(gateway: TenantPaymentGateway) -> None:
    if not gateway_can_collect(gateway):
        raise GatewayUnavailableError(
            f"The payment gateway '{gateway.display_name}' can't take payments right now "
            "(it's disabled, not verified, or doesn't support collections). Fix it or "
            "choose a different default gateway — payments are never switched to another "
            "gateway automatically."
        )


async def resolve_collection_gateway(
    db: AsyncSession, *, tenant_id: UUID, requested_gateway_id: UUID | None = None
) -> ResolvedGateway:
    gateways = TenantPaymentGatewayRepository(db)

    if requested_gateway_id is not None:
        gateway = await gateways.get_by_id(tenant_id=tenant_id, id=requested_gateway_id)
        if gateway is None:
            raise GatewayUnavailableError("That payment gateway doesn't exist")
        _ensure_usable(gateway)
        return ResolvedGateway(CollectionRoute.TENANT_GATEWAY, gateway, explicit=True)

    preference = await TenantPaymentPreferenceRepository(db).get_for_tenant(tenant_id=tenant_id)
    if preference is None:
        return ResolvedGateway(CollectionRoute.INFINITY_BILLING, None, explicit=False)
    if preference.collection_gateway == CollectionRoute.INFINITY_BILLING:
        return ResolvedGateway(CollectionRoute.INFINITY_BILLING, None, explicit=True)

    assert preference.default_gateway_id is not None  # guaranteed by the CHECK constraint
    gateway = await gateways.get_by_id(tenant_id=tenant_id, id=preference.default_gateway_id)
    if gateway is None:  # pragma: no cover — prevented by the composite FK
        raise GatewayUnavailableError("Your default payment gateway no longer exists")
    _ensure_usable(gateway)
    return ResolvedGateway(CollectionRoute.TENANT_GATEWAY, gateway, explicit=True)


async def require_infinity_billing_route(db: AsyncSession, *, tenant_id: UUID) -> None:
    """Guard for the existing Selcom-backed payment entry points: they may
    only run when this tenant's collections resolve to the Infinity
    Billing Gateway. A tenant whose default is their own gateway is
    refused here rather than quietly charged through Infinity Billing."""
    resolved = await resolve_collection_gateway(db, tenant_id=tenant_id)
    if resolved.route is not CollectionRoute.INFINITY_BILLING:
        raise GatewayUnavailableError(
            "Your default payment gateway is your own provider, and payments through it "
            "aren't available yet. Set Infinity Billing Gateway as your default to collect "
            "payments now."
        )
