"""Unit tests for the tenant-owned payment gateway framework: status
normalization, registry honesty rules, capability enforcement and
credential encryption. No database."""

import asyncio
from collections.abc import Mapping
from decimal import Decimal
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

from app.core.config import get_settings
from app.core.enums import CollectionStatus
from app.payment_gateways import credentials as creds
from app.payment_gateways.base import (
    CapabilityNotSupportedError,
    CredentialField,
    GatewayCapability,
    GatewayEnvironment,
    PaymentGatewayAdapter,
    ProviderAvailability,
    ProviderCategory,
    ProviderDefinition,
    VerificationOutcome,
    VerificationResult,
)
from app.payment_gateways.normalization import normalize_provider_status
from app.payment_gateways.registry import (
    INFINITY_BILLING_GATEWAY_KEY,
    ProviderRegistry,
    get_provider_registry,
)


class _StatusOnlyAdapter(PaymentGatewayAdapter):
    definition = ProviderDefinition(
        key="status_only",
        name="Status Only",
        category=ProviderCategory.MOBILE_MONEY,
        description="test",
        availability=ProviderAvailability.AVAILABLE,
        capabilities=frozenset({GatewayCapability.STATUS_CHECK}),
        credential_fields=(CredentialField(key="api_key", label="API Key"),),
    )
    status_map = {"successful": CollectionStatus.COMPLETED, "FAILED": CollectionStatus.FAILED}

    async def verify_credentials(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> VerificationResult:
        return VerificationResult(VerificationOutcome.CONNECTED, "ok")


@pytest.fixture
def encryption_key(monkeypatch: pytest.MonkeyPatch) -> str:
    key = Fernet.generate_key().decode()
    monkeypatch.setattr(get_settings(), "payment_credentials_encryption_key", key)
    return key


# ---------------------------------------------------------------- normalization


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("successful", CollectionStatus.COMPLETED),
        ("SUCCESSFUL", CollectionStatus.COMPLETED),
        ("  Failed ", CollectionStatus.FAILED),
        ("PENDING_SETTLEMENT", CollectionStatus.AMBIGUOUS),
        ("", CollectionStatus.AMBIGUOUS),
        (None, CollectionStatus.AMBIGUOUS),
    ],
)
def test_unknown_or_missing_provider_status_is_ambiguous_never_guessed(
    raw: str | None, expected: CollectionStatus
) -> None:
    assert normalize_provider_status(raw, _StatusOnlyAdapter.status_map) is expected
    assert _StatusOnlyAdapter().normalize_status(raw) is expected


# ---------------------------------------------------------------- registry


def test_production_catalog_is_exactly_the_seven_supported_providers() -> None:
    registry = get_provider_registry()
    keys = {d.key for d in registry.list_definitions()}
    assert keys == {
        "SELCOM_BYO",
        "AZAMPAY",
        "INFINITYPAY",
        "DALIPAY",
        "SONICPESA",
        "CLICKPESA",
        "SNIPPE",
    }
    # Connectable entries have an adapter and fields; the rest claim nothing.
    for d in registry.list_definitions():
        if d.availability is ProviderAvailability.COMING_SOON:
            assert registry.get_adapter(d.key) is None
            assert d.credential_fields == ()
            assert d.capabilities == frozenset()
        else:
            assert registry.get_adapter(d.key) is not None
            assert d.credential_fields


def test_coming_soon_entries_cannot_claim_fields_or_capabilities() -> None:
    registry = ProviderRegistry()
    with pytest.raises(ValueError):
        registry.register_catalog_entry(
            ProviderDefinition(
                key="x",
                name="X",
                category=ProviderCategory.CARD,
                description="",
                availability=ProviderAvailability.COMING_SOON,
                capabilities=frozenset({GatewayCapability.COLLECTIONS}),
            )
        )


def test_available_entries_must_come_with_an_adapter() -> None:
    registry = ProviderRegistry()
    with pytest.raises(ValueError):
        registry.register_catalog_entry(_StatusOnlyAdapter.definition)
    registry.register_adapter(_StatusOnlyAdapter)
    assert isinstance(registry.get_adapter("status_only"), _StatusOnlyAdapter)
    with pytest.raises(ValueError):
        registry.register_adapter(_StatusOnlyAdapter)  # duplicate


def test_the_infinity_billing_gateway_cannot_be_registered_as_a_tenant_provider() -> None:
    registry = ProviderRegistry()
    with pytest.raises(ValueError):
        registry.register_catalog_entry(
            ProviderDefinition(
                key=INFINITY_BILLING_GATEWAY_KEY,
                name="Imposter",
                category=ProviderCategory.MOBILE_MONEY,
                description="",
                availability=ProviderAvailability.COMING_SOON,
            )
        )


def test_invalid_credential_field_keys_are_rejected() -> None:
    with pytest.raises(ValueError):
        CredentialField(key="API Key!", label="API Key")


# ---------------------------------------------------------------- capabilities


def test_undeclared_capabilities_raise_instead_of_being_assumed() -> None:
    adapter = _StatusOnlyAdapter()
    env = GatewayEnvironment.SANDBOX
    with pytest.raises(CapabilityNotSupportedError):
        asyncio.run(
            adapter.refund_payment(
                credentials={}, environment=env, provider_reference="r", amount=Decimal("1")
            )
        )
    with pytest.raises(CapabilityNotSupportedError):
        asyncio.run(adapter.get_balance(credentials={}, environment=env))
    with pytest.raises(CapabilityNotSupportedError):
        asyncio.run(
            adapter.request_payout(
                credentials={},
                environment=env,
                amount=Decimal("1"),
                destination={},
                idempotency_key="k",
            )
        )
    with pytest.raises(CapabilityNotSupportedError):
        adapter.verify_webhook(credentials={}, headers={}, body=b"")


# ---------------------------------------------------------------- credentials


def test_sealed_credentials_round_trip_and_never_contain_plaintext(encryption_key: str) -> None:
    tenant_id, gateway_id = uuid4(), uuid4()
    secret = "fake_live_SUPERSECRET_9f8e7d"
    token = creds.seal_credentials(
        tenant_id=tenant_id, gateway_id=gateway_id, provider="p", values={"api_secret": secret}
    )
    assert secret not in token
    assert creds.open_credentials(
        token=token, tenant_id=tenant_id, gateway_id=gateway_id, provider="p"
    ) == {"api_secret": secret}


@pytest.mark.parametrize("swap", ["tenant", "gateway", "provider"])
def test_ciphertext_moved_to_another_tenant_or_gateway_does_not_open(
    encryption_key: str, swap: str
) -> None:
    tenant_id, gateway_id = uuid4(), uuid4()
    token = creds.seal_credentials(
        tenant_id=tenant_id, gateway_id=gateway_id, provider="p", values={"k": "v"}
    )
    kwargs = {"tenant_id": tenant_id, "gateway_id": gateway_id, "provider": "p"}
    kwargs[{"tenant": "tenant_id", "gateway": "gateway_id", "provider": "provider"}[swap]] = (
        "other" if swap == "provider" else uuid4()
    )
    with pytest.raises(creds.CredentialIntegrityError):
        creds.open_credentials(token=token, **kwargs)  # type: ignore[arg-type]


def test_tampered_ciphertext_is_rejected(encryption_key: str) -> None:
    tenant_id, gateway_id = uuid4(), uuid4()
    token = creds.seal_credentials(
        tenant_id=tenant_id, gateway_id=gateway_id, provider="p", values={"k": "v"}
    )
    tampered = token[:-6] + ("A" if token[-6] != "A" else "B") + token[-5:]
    with pytest.raises(creds.CredentialIntegrityError):
        creds.open_credentials(
            token=tampered, tenant_id=tenant_id, gateway_id=gateway_id, provider="p"
        )


def test_key_rotation_keeps_old_ciphertext_readable_and_rotates_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old_key, new_key = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    settings = get_settings()
    tenant_id, gateway_id = uuid4(), uuid4()

    monkeypatch.setattr(settings, "payment_credentials_encryption_key", old_key)
    token = creds.seal_credentials(
        tenant_id=tenant_id, gateway_id=gateway_id, provider="p", values={"k": "v"}
    )

    monkeypatch.setattr(settings, "payment_credentials_encryption_key", f"{new_key},{old_key}")
    assert creds.open_credentials(
        token=token, tenant_id=tenant_id, gateway_id=gateway_id, provider="p"
    ) == {"k": "v"}
    rotated = creds.rotate_ciphertext(token)

    monkeypatch.setattr(settings, "payment_credentials_encryption_key", new_key)
    assert creds.open_credentials(
        token=rotated, tenant_id=tenant_id, gateway_id=gateway_id, provider="p"
    ) == {"k": "v"}


def test_storage_fails_closed_without_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "payment_credentials_encryption_key", None)
    assert creds.credential_storage_available() is False
    with pytest.raises(creds.CredentialStorageNotConfiguredError):
        creds.seal_credentials(tenant_id=uuid4(), gateway_id=uuid4(), provider="p", values={})


def test_invalid_key_is_reported_without_echoing_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "payment_credentials_encryption_key", "not-a-real-key")
    with pytest.raises(creds.CredentialStorageNotConfiguredError) as excinfo:
        creds.seal_credentials(tenant_id=uuid4(), gateway_id=uuid4(), provider="p", values={})
    assert "not-a-real-key" not in str(excinfo.value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("short", "••••"), ("123456789012", "••••9012"), ("fake_live_abcdefghij7Y3K", "••••7Y3K")],
)
def test_masking_reveals_at_most_the_last_four_characters(value: str, expected: str) -> None:
    assert creds.mask_value(value) == expected
