"""Provider adapter contract for TENANT-OWNED payment gateways.

Three payment concepts exist and must never be mixed (see
docs/architecture.md#payment-gateways):

    Platform subscription     a tenant paying Infinity Billing for the SaaS
    Infinity Billing Gateway  customer payments through the platform's own
                              Selcom integration (app/services/collections.py,
                              app/services/selcom_payment_provider.py)
    Tenant-owned gateway      customer payments through the tenant's OWN
                              merchant account, via an adapter below

This module is only about the third. The Infinity Billing Gateway is not an
adapter here and never will be: its credentials are platform secrets, and
its accounting (wallet, ledger, payouts) is the existing, authoritative
code path — wrapping it would only add a second way to reach Selcom.

Every adapter declares its capabilities explicitly. Anything an adapter
does not declare raises CapabilityNotSupportedError — no provider is ever
assumed to refund, pay out or report a balance just because the interface
has a method for it.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar, Literal

from app.core.enums import CollectionStatus
from app.payment_gateways.normalization import normalize_provider_status


class GatewayCapability(StrEnum):
    COLLECTIONS = "collections"
    STATUS_CHECK = "status_check"
    WEBHOOKS = "webhooks"
    REFUNDS = "refunds"
    PAYOUTS = "payouts"
    BALANCE = "balance"
    MOBILE_MONEY = "mobile_money"
    CARD = "card"
    BANK = "bank"
    HOSTED_CHECKOUT = "hosted_checkout"
    PAYMENT_LINKS = "payment_links"


class WebhookSupport(StrEnum):
    # The provider signs deliveries in a documented way we verify.
    SIGNED = "signed"
    # The provider sends webhooks, but authenticity can't be verified from
    # its documentation — we don't accept them; status comes from its API.
    UNVERIFIABLE = "unverifiable"
    # No webhook to register (or not documented).
    NONE = "none"


class ProviderCategory(StrEnum):
    MOBILE_MONEY = "mobile_money"
    BANK = "bank"
    CARD = "card"
    REGIONAL_PROCESSOR = "regional_processor"


class ProviderAvailability(StrEnum):
    # An adapter is implemented, verified against the provider's official
    # documentation, and payments through it work end to end.
    AVAILABLE = "available"
    # An adapter exists and tenants can connect and verify credentials,
    # but not everything is proven yet (see ProviderDefinition.status_note).
    BETA = "beta"
    # Listed so tenants know it is planned; no adapter, cannot be connected.
    COMING_SOON = "coming_soon"


class GatewayEnvironment(StrEnum):
    SANDBOX = "sandbox"
    PRODUCTION = "production"


class VerificationOutcome(StrEnum):
    CONNECTED = "connected"
    INVALID_CREDENTIALS = "invalid_credentials"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    CONFIGURATION_INCOMPLETE = "configuration_incomplete"


_FIELD_KEY = re.compile(r"^[a-z][a-z0-9_]{1,40}$")


@dataclass(frozen=True)
class CredentialField:
    """One value a provider needs. `secret` fields are write-only: after
    save they are only ever shown masked. Non-secret fields (an account or
    till number, say) are shown in full so a tenant can tell which account
    is connected."""

    key: str
    label: str
    secret: bool = True
    required: bool = True
    help_text: str | None = None
    input_type: Literal["text", "password", "url"] | None = None
    max_length: int = 512
    # Optional full-match regex a value must satisfy (e.g. a documented key
    # prefix). The message names the expected shape, never the value.
    pattern: str | None = None
    pattern_message: str | None = None

    def __post_init__(self) -> None:
        if not _FIELD_KEY.match(self.key):
            raise ValueError(f"Invalid credential field key: {self.key!r}")

    @property
    def resolved_input_type(self) -> str:
        if self.input_type:
            return self.input_type
        return "password" if self.secret else "text"


@dataclass(frozen=True)
class ProviderDefinition:
    key: str
    name: str
    category: ProviderCategory
    description: str
    availability: ProviderAvailability
    capabilities: frozenset[GatewayCapability] = frozenset()
    credential_fields: tuple[CredentialField, ...] = ()
    environments: tuple[GatewayEnvironment, ...] = (
        GatewayEnvironment.SANDBOX,
        GatewayEnvironment.PRODUCTION,
    )
    requires_webhook: bool = False
    website: str | None = None
    documentation_url: str | None = None
    countries: tuple[str, ...] = ("TZ",)
    currencies: tuple[str, ...] = ("TZS",)
    webhook_support: WebhookSupport = WebhookSupport.NONE
    sort_order: int = 100
    # Plain-language limits a tenant should know before connecting (BETA)
    # or why it can't be connected yet (COMING_SOON).
    status_note: str | None = None
    # Short label for the provider's monogram badge (no third-party logos).
    monogram: str = ""
    # The provider refuses a payment without the customer's first name,
    # last name and email (Snippe). Payment forms then ask for them.
    requires_customer_details: bool = False

    def __post_init__(self) -> None:
        keys = [f.key for f in self.credential_fields]
        if len(keys) != len(set(keys)):
            raise ValueError(f"Duplicate credential field in provider {self.key!r}")

    def supports(self, capability: GatewayCapability) -> bool:
        return capability in self.capabilities

    @property
    def secret_field_keys(self) -> frozenset[str]:
        return frozenset(f.key for f in self.credential_fields if f.secret)


@dataclass(frozen=True)
class VerificationResult:
    outcome: VerificationOutcome
    # Safe for the tenant to read. Adapters must never put a raw provider
    # error, a credential or a request body in here.
    message: str


@dataclass(frozen=True)
class ProviderPaymentRequest:
    internal_reference: str  # our transactions.reference — stable across retries
    idempotency_key: str
    amount: Decimal
    currency: str
    payer_phone: str | None = None
    description: str | None = None
    # Only for providers that require them (e.g. Snippe). Never invented:
    # an adapter that needs them refuses the request when they're missing.
    payer_first_name: str | None = None
    payer_last_name: str | None = None
    payer_email: str | None = None
    # This integration's webhook URL, for providers that take one per
    # payment. Derived from stored values, so stable across replays.
    webhook_url: str | None = None


@dataclass(frozen=True)
class ProviderPaymentResult:
    provider_reference: str | None
    raw_status: str | None
    status: CollectionStatus
    # What the provider says was paid — checked against our own row before
    # any status is believed. None when the response didn't say.
    amount: Decimal | None = None
    currency: str | None = None
    # Provider's machine failure code (e.g. InfinityPay "expired") and a
    # sentence it documents as safe to show a user. Never a raw error body.
    failure_code: str | None = None
    message: str | None = None


@dataclass(frozen=True)
class WebhookVerification:
    valid: bool
    event_id: str | None = None  # provider's own id, for replay protection
    internal_reference: str | None = None
    raw_status: str | None = None
    extra: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderBalance:
    """What the provider reports holding in the tenant's OWN account. For
    display only: it is never written to, or added to, the Infinity
    Billing wallet or ledger."""

    available: Decimal
    currency: str
    # The provider's total including funds not yet available, when it says.
    total: Decimal | None = None


class CapabilityNotSupportedError(Exception):
    def __init__(self, provider: str, capability: GatewayCapability) -> None:
        super().__init__(f"Provider {provider!r} does not support {capability.value}")
        self.provider = provider
        self.capability = capability


class PaymentGatewayAdapter(ABC):
    """Implemented once per real provider, from that provider's own API
    documentation. `credentials` is always the decrypted mapping for ONE
    tenant's gateway; adapters must never log it or echo it back."""

    definition: ClassVar[ProviderDefinition]
    # Provider status spellings (upper-cased) -> internal CollectionStatus.
    # Anything not listed normalizes to AMBIGUOUS, never to success/failure.
    status_map: ClassVar[Mapping[str, CollectionStatus]] = {}

    def supports(self, capability: GatewayCapability) -> bool:
        return self.definition.supports(capability)

    def _require(self, capability: GatewayCapability) -> None:
        if not self.supports(capability):
            raise CapabilityNotSupportedError(self.definition.key, capability)

    def normalize_status(self, raw_status: str | None) -> CollectionStatus:
        return normalize_provider_status(raw_status, self.status_map)

    def check_values(
        self, *, values: Mapping[str, str], environment: GatewayEnvironment
    ) -> str | None:
        """Provider-specific consistency checks on a complete credential set
        (e.g. a sandbox key used for production). Returns a message safe to
        show — never containing a value — or None when the set is fine."""
        return None

    @abstractmethod
    async def verify_credentials(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> VerificationResult:
        """A NON-FINANCIAL check (an auth or account-info call). Never
        charges anyone to prove the credentials work."""

    async def health_check(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> VerificationResult:
        return await self.verify_credentials(credentials=credentials, environment=environment)

    async def create_payment(
        self,
        *,
        credentials: Mapping[str, str],
        environment: GatewayEnvironment,
        request: ProviderPaymentRequest,
    ) -> ProviderPaymentResult:
        self._require(GatewayCapability.COLLECTIONS)
        raise NotImplementedError

    async def check_payment_status(
        self,
        *,
        credentials: Mapping[str, str],
        environment: GatewayEnvironment,
        internal_reference: str,
        provider_reference: str | None,
    ) -> ProviderPaymentResult:
        self._require(GatewayCapability.STATUS_CHECK)
        raise NotImplementedError

    def verify_webhook(
        self, *, credentials: Mapping[str, str], headers: Mapping[str, str], body: bytes
    ) -> WebhookVerification:
        self._require(GatewayCapability.WEBHOOKS)
        raise NotImplementedError

    async def refund_payment(
        self,
        *,
        credentials: Mapping[str, str],
        environment: GatewayEnvironment,
        provider_reference: str,
        amount: Decimal,
    ) -> ProviderPaymentResult:
        self._require(GatewayCapability.REFUNDS)
        raise NotImplementedError

    async def get_balance(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> ProviderBalance:
        self._require(GatewayCapability.BALANCE)
        raise NotImplementedError

    async def request_payout(
        self,
        *,
        credentials: Mapping[str, str],
        environment: GatewayEnvironment,
        amount: Decimal,
        destination: Mapping[str, str],
        idempotency_key: str,
    ) -> ProviderPaymentResult:
        self._require(GatewayCapability.PAYOUTS)
        raise NotImplementedError
