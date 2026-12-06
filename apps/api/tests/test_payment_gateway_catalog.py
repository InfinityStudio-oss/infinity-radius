"""The real seven-provider catalog and its adapters.

Every outbound call goes to an httpx.MockTransport — no test reaches a
real provider, and nothing here can move money.
"""

import asyncio
import hashlib
import hmac
import json
from collections.abc import Callable, Iterator
from uuid import UUID

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.enums import CollectionStatus
from app.main import app
from app.payment_gateways.adapters.azampay import AzamPayAdapter
from app.payment_gateways.adapters.clickpesa import ClickPesaAdapter
from app.payment_gateways.adapters.dalipay import DaliPayAdapter
from app.payment_gateways.adapters.infinitypay import InfinityPayAdapter
from app.payment_gateways.adapters.selcom_byo import SelcomByoAdapter, selcom_base_url_allowed
from app.payment_gateways.adapters.snippe import SnippeAdapter
from app.payment_gateways.adapters.sonicpesa import SonicPesaAdapter
from app.payment_gateways.base import (
    GatewayEnvironment,
    ProviderAvailability,
    ProviderCategory,
    ProviderDefinition,
    VerificationOutcome,
)
from app.payment_gateways.registry import (
    SUPPORTED_PROVIDER_CODES,
    ProviderRegistry,
    get_provider_registry,
)
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext

client = TestClient(app)
URL = "/api/v1/payment-gateways"

EXCLUDED = [
    "DPO",
    "DPO_PAY",
    "FLUTTERWAVE",
    "PAYSTACK",
    "PAWAPAY",
    "VODACOM_MPESA",
    "MPESA",
    "AIRTEL_MONEY",
    "MTN_MOMO",
    "ZENOPAY",
    "PESAPAL",
]
EXCLUDED_NAMES = [
    "dpo",
    "flutterwave",
    "paystack",
    "pawapay",
    "m-pesa",
    "airtel",
    "mtn",
    "zenopay",
    "pesapal",
]

IP_SANDBOX_KEY = "sk_test_FAKE_FIXTURE_ONLY_1"
IP_LIVE_KEY = "sk_live_FAKE_FIXTURE_ONLY_2"
IP_WEBHOOK_SECRET = "whsec_test_signing_secret_42"


def _run(coro):  # type: ignore[no-untyped-def]
    return asyncio.run(coro)


def _mock(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


# --------------------------------------------------------------- catalog


def test_catalog_lists_exactly_the_seven_providers_in_order() -> None:
    definitions = get_provider_registry().list_definitions()
    assert [d.key for d in definitions] == [
        "SELCOM_BYO",
        "AZAMPAY",
        "INFINITYPAY",
        "DALIPAY",
        "SONICPESA",
        "CLICKPESA",
        "SNIPPE",
    ]
    assert [d.name for d in definitions] == [
        "Selcom",
        "AzamPay",
        "InfinityPay",
        "DaliPay",
        "SonicPesa",
        "ClickPesa",
        "Snippe",
    ]
    assert {d.key for d in definitions} == SUPPORTED_PROVIDER_CODES


def test_excluded_providers_appear_nowhere_in_the_catalog() -> None:
    text = json.dumps(
        [
            {"key": d.key, "name": d.name, "description": d.description, "note": d.status_note}
            for d in get_provider_registry().list_definitions()
        ]
    ).lower()
    for name in EXCLUDED_NAMES:
        assert name not in text, name


@pytest.mark.parametrize("key", EXCLUDED)
def test_the_production_registry_refuses_any_excluded_provider(key: str) -> None:
    registry = ProviderRegistry(allowed_codes=SUPPORTED_PROVIDER_CODES)
    with pytest.raises(ValueError, match="not in the supported catalog"):
        registry.register_catalog_entry(
            ProviderDefinition(
                key=key,
                name=key.title(),
                category=ProviderCategory.MOBILE_MONEY,
                description="excluded",
                availability=ProviderAvailability.COMING_SOON,
            )
        )


def test_statuses_reflect_what_could_be_verified() -> None:
    registry = get_provider_registry()
    status = {d.key: d.availability for d in registry.list_definitions()}
    # Nothing is AVAILABLE: collections through tenant gateways aren't live yet.
    assert ProviderAvailability.AVAILABLE not in status.values()
    assert ProviderAvailability.COMING_SOON not in status.values()
    for key in SUPPORTED_PROVIDER_CODES:
        assert status[key] is ProviderAvailability.BETA
        assert registry.is_connectable(key)
        assert registry.get_definition(key).status_note  # type: ignore[union-attr]


def test_only_infinitypay_and_snippe_collect() -> None:
    def collects(adapter: type) -> bool:
        return "collections" in {c.value for c in adapter.definition.capabilities}

    assert collects(InfinityPayAdapter)
    assert collects(SnippeAdapter)
    for adapter in (
        ClickPesaAdapter,
        SelcomByoAdapter,
        AzamPayAdapter,
        DaliPayAdapter,
        SonicPesaAdapter,
    ):
        assert not collects(adapter), adapter
    # Only Snippe needs the customer's name and email.
    assert [
        d.key for d in get_provider_registry().list_definitions() if d.requires_customer_details
    ] == ["SNIPPE"]


def test_provider_specific_credential_schemas() -> None:
    def fields(adapter: type) -> list[tuple[str, bool, bool]]:
        return [(f.key, f.secret, f.required) for f in adapter.definition.credential_fields]

    assert fields(InfinityPayAdapter) == [
        ("secret_key", True, True),
        ("webhook_signing_secret", True, False),
    ]
    assert fields(ClickPesaAdapter) == [("client_id", False, True), ("api_key", True, True)]
    assert fields(SelcomByoAdapter) == [
        ("api_base_url", False, True),
        ("api_key", True, True),
        ("api_secret", True, True),
        ("vendor", False, True),
    ]
    assert fields(SnippeAdapter) == [("api_key", True, True), ("webhook_signing_key", True, False)]
    assert fields(AzamPayAdapter) == [
        ("app_name", False, True),
        ("client_id", False, True),
        ("client_secret", True, True),
    ]
    assert fields(DaliPayAdapter) == [("public_key", False, True), ("secret_key", True, True)]
    assert fields(SonicPesaAdapter) == [("api_key", True, True), ("api_secret", True, True)]
    production = (GatewayEnvironment.PRODUCTION,)
    for adapter in (ClickPesaAdapter, SelcomByoAdapter, SnippeAdapter, SonicPesaAdapter):
        assert adapter.definition.environments == production, adapter
    # AzamPay publishes sandbox hosts only.
    assert AzamPayAdapter.definition.environments == (GatewayEnvironment.SANDBOX,)


# ------------------------------------------------------------ InfinityPay


@pytest.mark.parametrize(
    ("status_code", "outcome"),
    [
        (404, VerificationOutcome.CONNECTED),
        (401, VerificationOutcome.INVALID_CREDENTIALS),
        (403, VerificationOutcome.CONFIGURATION_INCOMPLETE),
        (500, VerificationOutcome.PROVIDER_UNAVAILABLE),
        (429, VerificationOutcome.PROVIDER_UNAVAILABLE),
    ],
)
def test_infinitypay_verification_is_a_harmless_lookup(
    monkeypatch: pytest.MonkeyPatch, status_code: int, outcome: VerificationOutcome
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status_code, json={"detail": "x"})

    monkeypatch.setattr(InfinityPayAdapter, "transport", _mock(handler))
    result = _run(
        InfinityPayAdapter().verify_credentials(
            credentials={"secret_key": IP_SANDBOX_KEY}, environment=GatewayEnvironment.SANDBOX
        )
    )
    assert result.outcome is outcome
    assert IP_SANDBOX_KEY not in result.message
    (request,) = seen
    assert request.method == "GET"  # never a POST: nothing is created or charged
    assert request.url.host == "api.infinitypay.me"
    assert request.url.path.startswith("/v1/collections/")
    UUID(request.url.path.rsplit("/", 1)[1])  # a random id, not a real payment
    assert request.headers["authorization"] == f"Bearer {IP_SANDBOX_KEY}"


def test_infinitypay_unreachable_is_provider_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    monkeypatch.setattr(InfinityPayAdapter, "transport", _mock(handler))
    result = _run(
        InfinityPayAdapter().verify_credentials(
            credentials={"secret_key": IP_LIVE_KEY}, environment=GatewayEnvironment.PRODUCTION
        )
    )
    assert result.outcome is VerificationOutcome.PROVIDER_UNAVAILABLE


def test_infinitypay_key_must_match_the_environment() -> None:
    adapter = InfinityPayAdapter()
    assert adapter.check_values(
        values={"secret_key": IP_SANDBOX_KEY}, environment=GatewayEnvironment.PRODUCTION
    )
    assert adapter.check_values(
        values={"secret_key": IP_LIVE_KEY}, environment=GatewayEnvironment.SANDBOX
    )
    assert (
        adapter.check_values(
            values={"secret_key": IP_LIVE_KEY}, environment=GatewayEnvironment.PRODUCTION
        )
        is None
    )


def _ip_signed(
    payload: dict[str, object], secret: str = IP_WEBHOOK_SECRET
) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(payload).encode()
    signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"X-Infinity-Signature": signature, "X-Infinity-Delivery": "dlv_1"}


def test_infinitypay_webhook_signature_is_verified() -> None:
    adapter = InfinityPayAdapter()
    creds = {"secret_key": IP_LIVE_KEY, "webhook_signing_secret": IP_WEBHOOK_SECRET}
    raw, headers = _ip_signed(
        {"collection_id": "c-1", "merchant_reference": "IB-123", "status": "successful"}
    )
    ok = adapter.verify_webhook(credentials=creds, headers=headers, body=raw)
    assert ok.valid
    assert ok.event_id == "dlv_1"
    assert ok.internal_reference == "IB-123"
    assert ok.raw_status == "successful"

    tampered = adapter.verify_webhook(credentials=creds, headers=headers, body=raw + b" ")
    assert not tampered.valid
    unsigned = adapter.verify_webhook(credentials=creds, headers={}, body=raw)
    assert not unsigned.valid
    # No signing secret configured: deliveries are never trusted.
    no_secret = adapter.verify_webhook(
        credentials={"secret_key": IP_LIVE_KEY}, headers=headers, body=raw
    )
    assert not no_secret.valid


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("successful", CollectionStatus.COMPLETED),
        ("failed", CollectionStatus.FAILED),
        ("cancelled", CollectionStatus.CANCELLED),
        ("processing", CollectionStatus.PENDING),
        ("pending_clearance", CollectionStatus.PENDING),
        ("reversed", CollectionStatus.REQUIRES_REVIEW),
        ("something_new", CollectionStatus.AMBIGUOUS),
        (None, CollectionStatus.AMBIGUOUS),
    ],
)
def test_infinitypay_status_normalization_never_assumes_success(
    raw: str | None, expected: CollectionStatus
) -> None:
    assert InfinityPayAdapter().normalize_status(raw) is expected


def test_infinitypay_status_lookup_needs_its_own_collection_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": {"status": "successful"}})

    monkeypatch.setattr(InfinityPayAdapter, "transport", _mock(handler))
    adapter = InfinityPayAdapter()
    creds = {"secret_key": IP_LIVE_KEY}
    unknown = _run(
        adapter.check_payment_status(
            credentials=creds,
            environment=GatewayEnvironment.PRODUCTION,
            internal_reference="IB-1",
            provider_reference=None,
        )
    )
    assert unknown.status is CollectionStatus.AMBIGUOUS
    known = _run(
        adapter.check_payment_status(
            credentials=creds,
            environment=GatewayEnvironment.PRODUCTION,
            internal_reference="IB-1",
            provider_reference="c-1",
        )
    )
    assert known.status is CollectionStatus.COMPLETED


# -------------------------------------------------------------- ClickPesa


@pytest.mark.parametrize(
    ("status_code", "body", "outcome"),
    [
        (200, {"success": True, "token": "Bearer abc"}, VerificationOutcome.CONNECTED),
        (200, {"success": False}, VerificationOutcome.PROVIDER_UNAVAILABLE),
        (403, {"message": "Invalid client details"}, VerificationOutcome.INVALID_CREDENTIALS),
        (401, {"message": "missing"}, VerificationOutcome.INVALID_CREDENTIALS),
        (429, {"message": "slow down"}, VerificationOutcome.PROVIDER_UNAVAILABLE),
        (502, {"message": "down"}, VerificationOutcome.PROVIDER_UNAVAILABLE),
    ],
)
def test_clickpesa_verification_only_mints_a_token(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    body: dict[str, object],
    outcome: VerificationOutcome,
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status_code, json=body)

    monkeypatch.setattr(ClickPesaAdapter, "transport", _mock(handler))
    result = _run(
        ClickPesaAdapter().verify_credentials(
            credentials={"client_id": "app-1", "api_key": "ck_secret_value"},
            environment=GatewayEnvironment.PRODUCTION,
        )
    )
    assert result.outcome is outcome
    assert "ck_secret_value" not in result.message
    (request,) = seen
    assert str(request.url) == "https://api.clickpesa.com/third-parties/generate-token"
    assert request.headers["client-id"] == "app-1"
    assert request.headers["api-key"] == "ck_secret_value"


def test_clickpesa_status_maps_documented_values_and_flags_duplicates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows: list[dict[str, object]] = [{"id": "p1", "status": "SETTLED"}]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/generate-token"):
            return httpx.Response(200, json={"success": True, "token": "Bearer t"})
        assert request.headers["authorization"] == "Bearer t"
        assert request.url.path == "/third-parties/payments/IB-77"
        return httpx.Response(200, json=rows)

    monkeypatch.setattr(ClickPesaAdapter, "transport", _mock(handler))

    def status() -> CollectionStatus:
        return _run(
            ClickPesaAdapter().check_payment_status(
                credentials={"client_id": "a", "api_key": "b"},
                environment=GatewayEnvironment.PRODUCTION,
                internal_reference="IB-77",
                provider_reference=None,
            )
        ).status

    assert status() is CollectionStatus.COMPLETED
    rows[0]["status"] = "WHO_KNOWS"
    assert status() is CollectionStatus.AMBIGUOUS
    rows.append({"id": "p2", "status": "SUCCESS"})
    assert status() is CollectionStatus.REQUIRES_REVIEW


# ------------------------------------------------------------- Selcom BYO

SELCOM_CREDS = {
    "api_base_url": "https://apigw.selcommobile.com",
    "api_key": "TENANT-KEY-123",
    "api_secret": "TENANT-SECRET-456",
    "vendor": "TILL001",
}


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://apigw.selcommobile.com", True),
        ("https://apigw.selcommobile.com/v1", True),
        ("http://apigw.selcommobile.com", False),
        ("https://selcommobile.com.evil.example", False),
        ("https://evil.example/selcommobile.com", False),
        ("https://user:pw@apigw.selcommobile.com", False),
        ("https://apigw.selcommobile.com:8443", False),
        ("https://169.254.169.254", False),
    ],
)
def test_selcom_base_url_is_restricted_to_selcom_hosts(url: str, allowed: bool) -> None:
    assert selcom_base_url_allowed(url) is allowed


@pytest.mark.parametrize(
    ("status_code", "body", "outcome"),
    [
        (200, {"resultcode": "000", "data": []}, VerificationOutcome.CONNECTED),
        (200, {"resultcode": "403", "result": "FAIL"}, VerificationOutcome.INVALID_CREDENTIALS),
        (401, {"result": "FAIL"}, VerificationOutcome.INVALID_CREDENTIALS),
        (503, {"result": "FAIL"}, VerificationOutcome.PROVIDER_UNAVAILABLE),
    ],
)
def test_selcom_byo_verifies_with_a_read_only_signed_request(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    body: dict[str, object],
    outcome: VerificationOutcome,
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status_code, json=body)

    monkeypatch.setattr(SelcomByoAdapter, "transport", _mock(handler))
    result = _run(
        SelcomByoAdapter().verify_credentials(
            credentials=SELCOM_CREDS, environment=GatewayEnvironment.PRODUCTION
        )
    )
    assert result.outcome is outcome
    (request,) = seen
    assert request.method == "GET"
    assert request.url.path == "/v1/checkout/list-orders"
    assert request.headers["digest-method"] == "HS256"
    assert request.headers["authorization"].startswith("SELCOM ")
    assert "TENANT-SECRET-456" not in str(request.headers) + str(request.url)


def test_selcom_byo_never_touches_platform_selcom_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    for name in ("selcom_collection_api_key", "selcom_collection_api_secret"):
        monkeypatch.setattr(settings, name, "PLATFORM-SECRET-DO-NOT-USE")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"resultcode": "000", "data": []})

    monkeypatch.setattr(SelcomByoAdapter, "transport", _mock(handler))
    _run(
        SelcomByoAdapter().verify_credentials(
            credentials=SELCOM_CREDS, environment=GatewayEnvironment.PRODUCTION
        )
    )
    (request,) = seen
    assert "PLATFORM-SECRET-DO-NOT-USE" not in str(request.headers)
    import base64

    assert (
        request.headers["authorization"] == "SELCOM " + base64.b64encode(b"TENANT-KEY-123").decode()
    )


def test_selcom_byo_refuses_a_non_selcom_host_without_calling_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("must not be called")

    monkeypatch.setattr(SelcomByoAdapter, "transport", _mock(handler))
    result = _run(
        SelcomByoAdapter().verify_credentials(
            credentials={**SELCOM_CREDS, "api_base_url": "https://evil.example"},
            environment=GatewayEnvironment.PRODUCTION,
        )
    )
    assert result.outcome is VerificationOutcome.CONFIGURATION_INCOMPLETE


# ------------------------------------------------------------------- API


@pytest.fixture
def _storage(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    settings = get_settings()
    monkeypatch.setattr(
        settings, "payment_credentials_encryption_key", Fernet.generate_key().decode()
    )
    monkeypatch.setattr(settings, "public_api_domain", "api.example.test")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "Collection not found"})

    monkeypatch.setattr(InfinityPayAdapter, "transport", _mock(handler))
    yield


def _owner(ctx: SeededContext) -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant(name="Catalog Tenant")
    return tenant_id, auth_header(
        user_id=ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
    )


def _connect_infinitypay(headers: dict[str, str]) -> dict[str, object]:
    response = client.post(
        URL,
        headers=headers,
        json={
            "provider": "INFINITYPAY",
            "display_name": "My InfinityPay",
            "environment": "sandbox",
            "credentials": {
                "secret_key": IP_SANDBOX_KEY,
                "webhook_signing_secret": IP_WEBHOOK_SECRET,
            },
        },
    )
    assert response.status_code == 201, response.text
    assert IP_SANDBOX_KEY not in response.text
    assert IP_WEBHOOK_SECRET not in response.text
    return response.json()["data"]


@pytest.mark.usefixtures("_storage")
def test_providers_endpoint_returns_only_the_seven_with_metadata() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        response = client.get(f"{URL}/providers", headers=headers)
    assert response.status_code == 200
    providers = response.json()["data"]
    assert {p["key"] for p in providers} == SUPPORTED_PROVIDER_CODES
    clickpesa = next(p for p in providers if p["key"] == "CLICKPESA")
    assert clickpesa["availability"] == "beta"
    assert clickpesa["environments"] == ["production"]
    assert clickpesa["documentation_url"] == "https://docs.clickpesa.com"
    assert clickpesa["webhook_support"] == "unverifiable"
    azampay = next(p for p in providers if p["key"] == "AZAMPAY")
    assert azampay["availability"] == "beta"
    assert [f["key"] for f in azampay["credential_fields"]] == [
        "app_name",
        "client_id",
        "client_secret",
    ]
    snippe = next(p for p in providers if p["key"] == "SNIPPE")
    assert snippe["availability"] == "beta"
    assert snippe["environments"] == ["production"]
    assert snippe["webhook_support"] == "signed"
    assert "payouts" not in snippe["capabilities"]
    assert "collections" in snippe["capabilities"]
    assert snippe["requires_customer_details"] is True


@pytest.mark.usefixtures("_storage")
def test_connect_verify_and_webhook_url_for_infinitypay() -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _owner(ctx)
        gateway = _connect_infinitypay(headers)
        assert gateway["credential_hints"]["secret_key"].endswith(IP_SANDBOX_KEY[-4:])
        url = str(gateway["webhook_url"])
        assert url.startswith(
            "https://api.example.test/api/v1/webhooks/payment-gateways/infinitypay/gw_"
        )
        assert str(tenant_id) not in url and str(gateway["id"]) not in url

        verified = client.post(f"{URL}/{gateway['id']}/verify", headers=headers)
        assert verified.status_code == 200
        assert verified.json()["data"]["outcome"] == "connected"
        # Verified, but the platform switch for tenant-gateway collections is
        # off by default, so it can't become the default yet.
        refused = client.put(
            f"{URL}/default",
            headers=headers,
            json={"collection_gateway": "tenant_gateway", "gateway_id": gateway["id"]},
        )
        assert refused.status_code == 422

        path = url.split("api.example.test", 1)[1]
        raw, signed = _ip_signed({"collection_id": "c-9", "status": "successful"})
        assert client.post(path, content=raw, headers=signed).status_code == 200
        replay = client.post(path, content=raw, headers=signed)
        assert replay.json()["duplicate"] is True
        forged = client.post(path, content=raw, headers={"X-Infinity-Signature": "0" * 64})
        assert forged.status_code == 401
        wrong_provider = path.replace("/infinitypay/", "/clickpesa/")
        assert client.post(wrong_provider, content=raw, headers=signed).status_code == 404


def _message(response: httpx.Response) -> str:
    return str(response.json()["error"]["message"])


@pytest.mark.usefixtures("_storage")
def test_mismatched_key_environment_and_unknown_providers_are_refused() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        live_key_as_sandbox = client.post(
            URL,
            headers=headers,
            json={
                "provider": "INFINITYPAY",
                "display_name": "Shop gateway",
                "environment": "sandbox",
                "credentials": {"secret_key": IP_LIVE_KEY},
            },
        )
        assert live_key_as_sandbox.status_code == 422
        assert "live key" in _message(live_key_as_sandbox)
        assert IP_LIVE_KEY not in live_key_as_sandbox.text

        public_key = client.post(
            URL,
            headers=headers,
            json={
                "provider": "INFINITYPAY",
                "display_name": "Shop gateway",
                "environment": "sandbox",
                "credentials": {"secret_key": "pk_test_notasecret123"},
            },
        )
        assert public_key.status_code == 422
        assert "secret key" in _message(public_key)
        assert "pk_test_notasecret123" not in public_key.text

        for provider in ("PESAPAL", "FLUTTERWAVE"):
            response = client.post(
                URL,
                headers=headers,
                json={
                    "provider": provider,
                    "display_name": "Shop gateway",
                    "environment": "production",
                    "credentials": {"api_key": "k"},
                },
            )
            assert response.status_code == 422, provider
            message = _message(response)
            assert "Unknown payment provider" in message

        sandbox_clickpesa = client.post(
            URL,
            headers=headers,
            json={
                "provider": "CLICKPESA",
                "display_name": "Shop gateway",
                "environment": "sandbox",
                "credentials": {"client_id": "a", "api_key": "b"},
            },
        )
        assert sandbox_clickpesa.status_code == 422
        assert "sandbox environment" in _message(sandbox_clickpesa)


@pytest.mark.usefixtures("_storage")
def test_another_tenant_cannot_see_or_use_an_integration() -> None:
    with SeededContext() as ctx_a, SeededContext() as ctx_b:
        _, headers_a = _owner(ctx_a)
        _, headers_b = _owner(ctx_b)
        gateway = _connect_infinitypay(headers_a)
        overview_b = client.get(URL, headers=headers_b).json()["data"]
        assert overview_b["gateways"] == []
        assert client.post(f"{URL}/{gateway['id']}/verify", headers=headers_b).status_code == 404
        assert client.delete(f"{URL}/{gateway['id']}", headers=headers_b).status_code == 404


@pytest.mark.usefixtures("_storage")
def test_disconnect_removes_the_integration_and_its_webhook_url() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        gateway = _connect_infinitypay(headers)
        path = str(gateway["webhook_url"]).split("api.example.test", 1)[1]
        assert client.delete(f"{URL}/{gateway['id']}", headers=headers).status_code == 200
        raw, signed = _ip_signed({"collection_id": "c-1", "status": "successful"})
        assert client.post(path, content=raw, headers=signed).status_code == 404


@pytest.mark.usefixtures("_storage")
def test_super_admin_sees_seven_provider_summary_without_credentials() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        _connect_infinitypay(headers)
        admin = auth_header(user_id=ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None))
        response = client.get("/api/v1/super-admin/payment-infrastructure", headers=admin)
    assert response.status_code == 200
    assert IP_SANDBOX_KEY not in response.text
    assert IP_WEBHOOK_SECRET not in response.text
    providers = {p["key"]: p for p in response.json()["data"]["providers"]}
    assert set(providers) == SUPPORTED_PROVIDER_CODES
    assert providers["INFINITYPAY"]["integrations"] >= 1
