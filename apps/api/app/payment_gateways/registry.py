"""Registry of tenant-owned payment gateway providers.

Three kinds of entry, enforced at registration:

    AVAILABLE    adapter registered, verified end to end; tenants may connect it
    BETA         adapter registered; tenants may connect and verify it, with
                 the limits stated in the provider's status_note
    COMING_SOON  catalog-only; no adapter, no credential fields, cannot be
                 connected

The catalog is deliberately closed: only the providers in
SUPPORTED_PROVIDER_CODES may ever appear (see test_payment_gateway_catalog).
Every adapter is written from that provider's official documentation.
All seven are connectable (BETA); none is listed as COMING_SOON today, but
the kind stays available for a provider whose documentation can't be
verified.
"""

from __future__ import annotations

from app.payment_gateways.base import (
    PaymentGatewayAdapter,
    ProviderAvailability,
    ProviderDefinition,
)

# The complete, closed list for this phase. Nothing else is listed or
# integrated, not even as "coming soon".
SUPPORTED_PROVIDER_CODES = frozenset(
    {"SELCOM_BYO", "AZAMPAY", "INFINITYPAY", "DALIPAY", "SONICPESA", "CLICKPESA", "SNIPPE"}
)

# Shown on the Payment Gateways page and in the Infinity Billing Gateway
# card. Not a registry entry: it is the platform's own integration.
INFINITY_BILLING_GATEWAY_KEY = "infinity_billing"


class ProviderRegistry:
    def __init__(self, *, allowed_codes: frozenset[str] | None = None) -> None:
        # None = unrestricted (test registries); the production registry
        # passes SUPPORTED_PROVIDER_CODES.
        self._allowed = allowed_codes
        self._definitions: dict[str, ProviderDefinition] = {}
        self._adapters: dict[str, type[PaymentGatewayAdapter]] = {}

    def register_adapter(self, adapter_cls: type[PaymentGatewayAdapter]) -> None:
        definition = adapter_cls.definition
        if definition.availability not in (
            ProviderAvailability.AVAILABLE,
            ProviderAvailability.BETA,
        ):
            raise ValueError(f"Adapter {definition.key!r} must be AVAILABLE or BETA")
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
        if self._allowed is not None and definition.key not in self._allowed:
            raise ValueError(f"Provider {definition.key!r} is not in the supported catalog")
        if definition.key in self._definitions:
            raise ValueError(f"Provider {definition.key!r} is already registered")
        self._definitions[definition.key] = definition

    def get_definition(self, key: str) -> ProviderDefinition | None:
        return self._definitions.get(key)

    def get_adapter(self, key: str) -> PaymentGatewayAdapter | None:
        adapter_cls = self._adapters.get(key)
        return adapter_cls() if adapter_cls is not None else None

    def is_connectable(self, key: str) -> bool:
        definition = self._definitions.get(key)
        return (
            definition is not None
            and definition.availability
            in (ProviderAvailability.AVAILABLE, ProviderAvailability.BETA)
            and key in self._adapters
        )

    def list_definitions(self) -> list[ProviderDefinition]:
        return sorted(self._definitions.values(), key=lambda d: (d.sort_order, d.name.lower()))


def _build_default_registry() -> ProviderRegistry:
    # Imported here: adapters import base.py, and this module is imported
    # by routing/services at startup.
    from app.payment_gateways.adapters.azampay import AzamPayAdapter
    from app.payment_gateways.adapters.clickpesa import ClickPesaAdapter
    from app.payment_gateways.adapters.dalipay import DaliPayAdapter
    from app.payment_gateways.adapters.infinitypay import InfinityPayAdapter
    from app.payment_gateways.adapters.selcom_byo import SelcomByoAdapter
    from app.payment_gateways.adapters.snippe import SnippeAdapter
    from app.payment_gateways.adapters.sonicpesa import SonicPesaAdapter

    registry = ProviderRegistry(allowed_codes=SUPPORTED_PROVIDER_CODES)
    for adapter in (
        SelcomByoAdapter,
        AzamPayAdapter,
        InfinityPayAdapter,
        DaliPayAdapter,
        SonicPesaAdapter,
        ClickPesaAdapter,
        SnippeAdapter,
    ):
        registry.register_adapter(adapter)
    return registry


_registry = _build_default_registry()


def get_provider_registry() -> ProviderRegistry:
    return _registry
