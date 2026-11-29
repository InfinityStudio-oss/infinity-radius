"""Registry of tenant-owned payment gateway providers.

Two kinds of entry, enforced at registration:

    AVAILABLE    backed by a registered adapter class; tenants may connect it
    COMING_SOON  catalog-only; no adapter, no credential fields, cannot be
                 connected — shown so tenants know what is planned

No external provider adapter ships yet: each must be written from that
provider's real API documentation and credentials (see base.py). Until
then the production catalog lists provider CATEGORIES as coming soon
rather than naming specific companies as supported.
"""

from __future__ import annotations

from app.payment_gateways.base import (
    PaymentGatewayAdapter,
    ProviderAvailability,
    ProviderCategory,
    ProviderDefinition,
)

# Shown on the Payment Gateways page and in the Infinity Billing Gateway
# card. Not a registry entry: it is the platform's own integration.
INFINITY_BILLING_GATEWAY_KEY = "infinity_billing"


class ProviderRegistry:
    def __init__(self) -> None:
        self._definitions: dict[str, ProviderDefinition] = {}
        self._adapters: dict[str, type[PaymentGatewayAdapter]] = {}

    def register_adapter(self, adapter_cls: type[PaymentGatewayAdapter]) -> None:
        definition = adapter_cls.definition
        if definition.availability is not ProviderAvailability.AVAILABLE:
            raise ValueError(f"Adapter {definition.key!r} must be AVAILABLE to be registered")
        if not definition.credential_fields:
            raise ValueError(f"Adapter {definition.key!r} declares no credential fields")
        self._add(definition)
        self._adapters[definition.key] = adapter_cls

    def register_catalog_entry(self, definition: ProviderDefinition) -> None:
        if definition.availability is not ProviderAvailability.COMING_SOON:
            raise ValueError(
                f"{definition.key!r} has no adapter, so it can only be listed as COMING_SOON"
            )
        if definition.credential_fields or definition.capabilities:
            raise ValueError(
                f"Coming-soon entry {definition.key!r} must not claim fields or capabilities"
            )
        self._add(definition)

    def _add(self, definition: ProviderDefinition) -> None:
        if definition.key == INFINITY_BILLING_GATEWAY_KEY:
            raise ValueError("The Infinity Billing Gateway is not a tenant-connectable provider")
        if definition.key in self._definitions:
            raise ValueError(f"Provider {definition.key!r} is already registered")
        self._definitions[definition.key] = definition

    def get_definition(self, key: str) -> ProviderDefinition | None:
        return self._definitions.get(key)

    def get_adapter(self, key: str) -> PaymentGatewayAdapter | None:
        adapter_cls = self._adapters.get(key)
        return adapter_cls() if adapter_cls is not None else None

    def list_definitions(self) -> list[ProviderDefinition]:
        # Connectable providers first, then planned ones; stable by name.
        return sorted(
            self._definitions.values(),
            key=lambda d: (d.availability is not ProviderAvailability.AVAILABLE, d.name.lower()),
        )


def _build_default_registry() -> ProviderRegistry:
    registry = ProviderRegistry()
    for key, name, category, description in (
        (
            "mobile_money_gateway",
            "Mobile Money Gateway",
            ProviderCategory.MOBILE_MONEY,
            "Collect mobile money payments through your own mobile money aggregator account.",
        ),
        (
            "bank_gateway",
            "Bank Gateway",
            ProviderCategory.BANK,
            "Collect payments through your own bank's merchant payment gateway.",
        ),
        (
            "card_gateway",
            "Card Gateway",
            ProviderCategory.CARD,
            "Accept Visa and Mastercard payments through your own card acquiring account.",
        ),
        (
            "regional_processor",
            "Regional Payment Processor",
            ProviderCategory.REGIONAL_PROCESSOR,
            "Connect a regional multi-channel payment processor you already have an account with.",
        ),
    ):
        registry.register_catalog_entry(
            ProviderDefinition(
                key=key,
                name=name,
                category=category,
                description=description,
                availability=ProviderAvailability.COMING_SOON,
            )
        )
    return registry


_registry = _build_default_registry()


def get_provider_registry() -> ProviderRegistry:
    return _registry
