"""Payment gateway API shapes.

Read models carry NO credential values — only `credential_hints`, which
are masked for secret fields. There is deliberately no field on any read
model that could hold a decrypted secret, so a serialization mistake
cannot leak one.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.money import Money

GatewayEnvironmentLiteral = Literal["sandbox", "production"]
CollectionGatewayLiteral = Literal["infinity_billing", "tenant_gateway"]


class CredentialFieldRead(BaseModel):
    key: str
    label: str
    secret: bool
    required: bool
    help_text: str | None
    input_type: str
    max_length: int
    pattern_message: str | None = None


ProviderAvailabilityLiteral = Literal["available", "beta", "coming_soon"]
WebhookSupportLiteral = Literal["signed", "unverifiable", "none"]


class ProviderRead(BaseModel):
    key: str
    name: str
    category: str
    description: str
    availability: ProviderAvailabilityLiteral
    capabilities: list[str]
    environments: list[str]
    requires_webhook: bool
    credential_fields: list[CredentialFieldRead]
    website: str | None
    documentation_url: str | None
    countries: list[str]
    currencies: list[str]
    webhook_support: WebhookSupportLiteral
    sort_order: int
    status_note: str | None
    monogram: str
    requires_customer_details: bool = False


class GatewayRead(BaseModel):
    id: UUID
    provider: str
    provider_name: str
    display_name: str
    environment: str
    status: str
    is_enabled: bool
    is_default: bool
    can_collect: bool
    capabilities: list[str]
    credential_fields: list[CredentialFieldRead]
    credential_hints: dict[str, str]
    provider_availability: ProviderAvailabilityLiteral | None = None
    webhook_support: WebhookSupportLiteral = "none"
    webhook_url: str | None
    last_verified_at: datetime | None
    last_webhook_at: datetime | None
    credentials_rotated_at: datetime | None
    created_at: datetime
    requires_customer_details: bool = False


class InfinityBillingGatewayRead(BaseModel):
    collections_enabled: bool
    settlement_mode: Literal["direct_merchant_settlement", "platform_managed_wallet"]
    # available: withdrawals can be requested now
    # not_enabled: this account settles directly; platform withdrawals don't apply
    # paused: account is eligible but platform payouts are switched off
    withdrawals: Literal["available", "not_enabled", "paused"]
    is_default: bool


class CollectionGatewayChoiceRead(BaseModel):
    collection_gateway: CollectionGatewayLiteral
    gateway_id: UUID | None
    # False when the tenant has never chosen (legacy default).
    explicit: bool


class PaymentGatewaysOverviewRead(BaseModel):
    credential_storage_available: bool
    can_manage: bool
    choice: CollectionGatewayChoiceRead
    infinity_billing: InfinityBillingGatewayRead
    gateways: list[GatewayRead]


class GatewayConnectRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    provider: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=2, max_length=80)
    environment: GatewayEnvironmentLiteral
    credentials: dict[str, str] = Field(max_length=20)


class GatewayRotateRequest(BaseModel):
    """Only the fields being replaced; omitted fields keep their stored value."""

    credentials: dict[str, str] = Field(min_length=1, max_length=20)


class GatewayDefaultRequest(BaseModel):
    collection_gateway: CollectionGatewayLiteral
    gateway_id: UUID | None = None


class GatewayVerificationRead(BaseModel):
    outcome: Literal[
        "connected", "invalid_credentials", "provider_unavailable", "configuration_incomplete"
    ]
    message: str
    gateway: GatewayRead


class WebhookAckRead(BaseModel):
    received: bool = True
    duplicate: bool = False


class GatewayBalanceRead(BaseModel):
    """The balance the provider reports in the tenant's OWN account. Read
    live, never stored, never part of the Infinity Billing wallet."""

    gateway_id: UUID
    available: Money
    total: Money | None = None
    currency: str
    checked_at: datetime


# ------------------------------------------------------------ Super Admin


class AdminGatewayRead(BaseModel):
    """What platform staff may see about a tenant's gateway. There is no
    credential field — not even a masked hint — only that one is stored."""

    id: UUID
    provider: str
    provider_name: str
    display_name: str
    environment: str
    status: str
    is_enabled: bool
    is_default: bool
    credential_state: Literal["configured"]
    last_verified_at: datetime | None
    last_webhook_at: datetime | None


class AdminTenantPaymentRow(BaseModel):
    tenant_id: UUID
    tenant_name: str
    tenant_status: str
    settlement_mode: str
    collection_gateway: CollectionGatewayLiteral
    collection_gateway_explicit: bool
    gateways: list[AdminGatewayRead]
    completed_payments_30d: int
    completed_volume_30d_tzs: Money
    failed_payments_30d: int
    open_withdrawals: int


class AdminProviderSummaryRead(BaseModel):
    """One catalog provider, platform-wide. Counts only — no tenant names,
    no credentials."""

    key: str
    name: str
    availability: ProviderAvailabilityLiteral
    integrations: int
    verified: int
    needing_attention: int
    last_webhook_at: datetime | None


class AdminPaymentInfrastructureRead(BaseModel):
    tenants: int
    tenants_on_own_gateway: int
    gateways_connected: int
    gateways_needing_attention: int
    open_withdrawals: int
    rows: list[AdminTenantPaymentRow]
    providers: list[AdminProviderSummaryRead] = []
