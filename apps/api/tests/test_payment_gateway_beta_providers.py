"""Snippe, AzamPay, DaliPay and SonicPesa: adapters, tenant isolation and
financial safety.

Every outbound call goes to an httpx.MockTransport — no test reaches a
real provider, and nothing here can move money. Key-shaped strings are
fixtures only.
"""

import asyncio
import hashlib
import hmac
import json
import time
from collections.abc import Callable, Iterator, Mapping
from decimal import Decimal
from typing import Any, ClassVar
from uuid import UUID

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.enums import CollectionStatus
from app.main import app
from app.payment_gateways.adapters.azampay import AzamPayAdapter
from app.payment_gateways.adapters.dalipay import DaliPayAdapter
from app.payment_gateways.adapters.snippe import SnippeAdapter
from app.payment_gateways.adapters.sonicpesa import SonicPesaAdapter
from app.payment_gateways.base import (
    CapabilityNotSupportedError,
    GatewayCapability,
    GatewayEnvironment,
    ProviderDefinition,
    ProviderPaymentRequest,
    VerificationOutcome,
)
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext

client = TestClient(app)
URL = "/api/v1/payment-gateways"

SNIPPE_KEY = "snp_FAKE_FIXTURE_ONLY_0001"
SNIPPE_SIGNING = "snippe_whsec_FAKE_FIXTURE_ONLY"
DP_PK_TEST = "gw_pk_test_FAKEFIXTUREONLY000000000000000001"
DP_SK_TEST = "gw_sk_test_FAKEFIXTUREONLY00000000000000000000000002"
DP_PK_LIVE = "gw_pk_production_FAKEFIXTUREONLY0000000000000003"
DP_SK_LIVE = "gw_sk_production_FAKEFIXTUREONLY000000000000000000004"
SP_KEY = "sp_key_FAKE_FIXTURE_ONLY_5"
SP_SECRET = "sp_secret_FAKE_FIXTURE_ONLY_6"
AZ_SECRET = "az_secret_FAKE_FIXTURE_ONLY_7"


def _run(coro):  # type: ignore[no-untyped-def]
    return asyncio.run(coro)


def _mock(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def _no_network(request: httpx.Request) -> httpx.Response:  # pragma: no cover
    raise AssertionError(f"unexpected outbound call to {request.url}")


# ---------------------------------------------------------------- Snippe


@pytest.mark.parametrize(
    ("status_code", "body", "outcome"),
    [
        (200, {"data": {"available": {"currency": "TZS", "value": 10}}}, "connected"),
        (200, {"unexpected": True}, "provider_unavailable"),
        (401, {"error": "unauthorized"}, "invalid_credentials"),
        (403, {"error": "insufficient_scope"}, "configuration_incomplete"),
        (429, {"error": "slow"}, "provider_unavailable"),
        (503, {"error": "down"}, "provider_unavailable"),
    ],
)
def test_snippe_verification_only_reads_the_balance(
    monkeypatch: pytest.MonkeyPatch, status_code: int, body: dict[str, object], outcome: str
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status_code, json=body)

    monkeypatch.setattr(SnippeAdapter, "transport", _mock(handler))
    result = _run(
        SnippeAdapter().verify_credentials(
            credentials={"api_key": SNIPPE_KEY}, environment=GatewayEnvironment.PRODUCTION
        )
    )
    assert result.outcome.value == outcome
    assert SNIPPE_KEY not in result.message
    (request,) = seen
    assert request.method == "GET"  # never creates a payment
    assert str(request.url) == "https://api.snippe.sh/v1/payments/balance"
    assert request.headers["authorization"] == f"Bearer {SNIPPE_KEY}"


def test_snippe_unreachable_is_provider_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow", request=request)

    monkeypatch.setattr(SnippeAdapter, "transport", _mock(handler))
    result = _run(
        SnippeAdapter().verify_credentials(
            credentials={"api_key": SNIPPE_KEY}, environment=GatewayEnvironment.PRODUCTION
        )
    )
    assert result.outcome is VerificationOutcome.PROVIDER_UNAVAILABLE


def test_snippe_balance_is_parsed_as_decimal(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "available": {"currency": "TZS", "value": 6943},
                    "balance": {"currency": "TZS", "value": 7000.5},
                }
            },
        )

    monkeypatch.setattr(SnippeAdapter, "transport", _mock(handler))
    balance = _run(
        SnippeAdapter().get_balance(
            credentials={"api_key": SNIPPE_KEY}, environment=GatewayEnvironment.PRODUCTION
        )
    )
    assert balance.available == Decimal("6943")
    assert balance.total == Decimal("7000.5")
    assert balance.currency == "TZS"


def test_snippe_payouts_and_collections_are_not_exposed() -> None:
    adapter = SnippeAdapter()
    assert not adapter.supports(GatewayCapability.PAYOUTS)
    assert not adapter.supports(GatewayCapability.COLLECTIONS)
    with pytest.raises(CapabilityNotSupportedError):
        _run(
            adapter.request_payout(
                credentials={"api_key": SNIPPE_KEY},
                environment=GatewayEnvironment.PRODUCTION,
                amount=Decimal("1000"),
                destination={},
                idempotency_key="k",
            )
        )


class _CollectingSnippe(SnippeAdapter):
    """Snippe with collections switched on — only to exercise the request
    building that is ready but not enabled in production."""

    definition: ClassVar[ProviderDefinition] = ProviderDefinition(
        **{
            **SnippeAdapter.definition.__dict__,
            "capabilities": SnippeAdapter.definition.capabilities
            | {GatewayCapability.COLLECTIONS},
        }
    )


def _request(**overrides: Any) -> ProviderPaymentRequest:
    values: dict[str, Any] = {
        "internal_reference": "ib-0123456789abcdef0123",
        "idempotency_key": "ib-0123456789abcdef0123",
        "amount": Decimal("1500.00"),
        "currency": "TZS",
        "payer_phone": "+255712345678",
        "payer_first_name": "Asha",
        "payer_last_name": "Juma",
        "payer_email": "asha@example.test",
    }
    values.update(overrides)
    return ProviderPaymentRequest(**values)


def test_snippe_create_payment_sends_the_documented_body(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            201, json={"data": {"reference": "9015c155-9e29", "status": "pending"}}
        )

    monkeypatch.setattr(SnippeAdapter, "transport", _mock(handler))
    result = _run(
        _CollectingSnippe().create_payment(
            credentials={"api_key": SNIPPE_KEY},
            environment=GatewayEnvironment.PRODUCTION,
            request=_request(),
        )
    )
    assert result.status is CollectionStatus.STK_SENT
    assert result.provider_reference == "9015c155-9e29"
    (request,) = seen
    assert request.method == "POST"
    assert str(request.url) == "https://api.snippe.sh/v1/payments"
    assert request.headers["idempotency-key"] == "ib-0123456789abcdef0123"
    body = json.loads(request.content)
    assert body == {
        "payment_type": "mobile",
        "details": {"amount": 1500, "currency": "TZS"},
        "phone_number": "255712345678",
        "customer": {"firstname": "Asha", "lastname": "Juma", "email": "asha@example.test"},
        "metadata": {"reference": "ib-0123456789abcdef0123"},
    }


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"payer_email": None}, "first name, last name and email"),
        ({"payer_first_name": None}, "first name, last name and email"),
        ({"amount": Decimal("499")}, "minimum"),
        ({"amount": Decimal("1000.50")}, "whole-shilling"),
        ({"currency": "KES"}, "TZS"),
        ({"idempotency_key": "x" * 31}, "too long"),
        ({"payer_phone": None}, "phone"),
    ],
)
def test_snippe_never_sends_a_request_it_would_have_to_invent(
    monkeypatch: pytest.MonkeyPatch, overrides: dict[str, Any], reason: str
) -> None:
    monkeypatch.setattr(SnippeAdapter, "transport", _mock(_no_network))
    result = _run(
        _CollectingSnippe().create_payment(
            credentials={"api_key": SNIPPE_KEY},
            environment=GatewayEnvironment.PRODUCTION,
            request=_request(**overrides),
        )
    )
    assert result.status is CollectionStatus.FAILED
    assert reason in (result.message or "")


@pytest.mark.parametrize(
    ("status_code", "expected"),
    [
        (400, CollectionStatus.FAILED),
        (401, CollectionStatus.FAILED),
        (403, CollectionStatus.FAILED),
        (409, CollectionStatus.AMBIGUOUS),
        (422, CollectionStatus.AMBIGUOUS),
        (500, CollectionStatus.AMBIGUOUS),
        (503, CollectionStatus.AMBIGUOUS),
    ],
)
def test_snippe_unclear_answers_are_ambiguous_never_failed(
    monkeypatch: pytest.MonkeyPatch, status_code: int, expected: CollectionStatus
) -> None:
    monkeypatch.setattr(
        SnippeAdapter,
        "transport",
        _mock(lambda request: httpx.Response(status_code, json={"error": "x"})),
    )
    result = _run(
        _CollectingSnippe().create_payment(
            credentials={"api_key": SNIPPE_KEY},
            environment=GatewayEnvironment.PRODUCTION,
            request=_request(),
        )
    )
    assert result.status is expected


def test_snippe_timeout_on_create_is_ambiguous(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    monkeypatch.setattr(SnippeAdapter, "transport", _mock(handler))
    result = _run(
        _CollectingSnippe().create_payment(
            credentials={"api_key": SNIPPE_KEY},
            environment=GatewayEnvironment.PRODUCTION,
            request=_request(),
        )
    )
    assert result.status is CollectionStatus.AMBIGUOUS


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("pending", CollectionStatus.PENDING),
        ("completed", CollectionStatus.COMPLETED),
        ("failed", CollectionStatus.FAILED),
        ("expired", CollectionStatus.FAILED),
        ("voided", CollectionStatus.CANCELLED),
        ("refunded_maybe", CollectionStatus.AMBIGUOUS),
        (None, CollectionStatus.AMBIGUOUS),
    ],
)
def test_snippe_status_normalization_never_assumes_success(
    raw: str | None, expected: CollectionStatus
) -> None:
    assert SnippeAdapter().normalize_status(raw) is expected


def test_snippe_status_lookup_reports_amount_as_decimal(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/payments/pi_1"
        return httpx.Response(
            200,
            json={"data": {"status": "completed", "amount": {"value": 1500, "currency": "TZS"}}},
        )

    monkeypatch.setattr(SnippeAdapter, "transport", _mock(handler))
    adapter = SnippeAdapter()
    creds = {"api_key": SNIPPE_KEY}
    result = _run(
        adapter.check_payment_status(
            credentials=creds,
            environment=GatewayEnvironment.PRODUCTION,
            internal_reference="ib-1",
            provider_reference="pi_1",
        )
    )
    assert result.status is CollectionStatus.COMPLETED
    assert result.amount == Decimal("1500")
    assert result.currency == "TZS"
    unknown = _run(
        adapter.check_payment_status(
            credentials=creds,
            environment=GatewayEnvironment.PRODUCTION,
            internal_reference="ib-1",
            provider_reference=None,
        )
    )
    assert unknown.status is CollectionStatus.AMBIGUOUS


def _snippe_signed(
    payload: Mapping[str, Any], *, key: str = SNIPPE_SIGNING, at: int | None = None
) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(payload).encode()
    timestamp = str(at if at is not None else int(time.time()))
    signature = hmac.new(key.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    return raw, {
        "X-Webhook-Signature": signature,
        "X-Webhook-Timestamp": timestamp,
        "X-Webhook-Event": str(payload.get("type", "")),
    }


SNIPPE_EVENT = {
    "id": "evt_FIXTURE_1",
    "type": "payment.completed",
    "data": {"reference": "pi_1", "status": "completed", "amount": {"value": 1500}},
}


def test_snippe_webhook_signature_and_timestamp_are_checked() -> None:
    adapter = SnippeAdapter()
    creds = {"api_key": SNIPPE_KEY, "webhook_signing_key": SNIPPE_SIGNING}
    raw, headers = _snippe_signed(SNIPPE_EVENT)
    ok = adapter.verify_webhook(credentials=creds, headers=headers, body=raw)
    assert ok.valid
    assert ok.event_id == "evt_FIXTURE_1"
    assert ok.extra == {"collection_id": "pi_1"}

    assert not adapter.verify_webhook(credentials=creds, headers=headers, body=raw + b" ").valid
    wrong_key = _snippe_signed(SNIPPE_EVENT, key="another-key")[1]
    assert not adapter.verify_webhook(credentials=creds, headers=wrong_key, body=raw).valid
    stale_raw, stale = _snippe_signed(SNIPPE_EVENT, at=int(time.time()) - 600)
    assert not adapter.verify_webhook(credentials=creds, headers=stale, body=stale_raw).valid
    no_ts = {k: v for k, v in headers.items() if k != "X-Webhook-Timestamp"}
    assert not adapter.verify_webhook(credentials=creds, headers=no_ts, body=raw).valid
    # No signing key saved: deliveries are never trusted.
    assert not adapter.verify_webhook(
        credentials={"api_key": SNIPPE_KEY}, headers=headers, body=raw
    ).valid


# --------------------------------------------------------------- AzamPay


@pytest.mark.parametrize(
    ("status_code", "body", "outcome"),
    [
        (
            200,
            {"success": True, "data": {"accessToken": "tok", "expire": "x"}},
            VerificationOutcome.CONNECTED,
        ),
        (200, {"success": False, "data": None}, VerificationOutcome.PROVIDER_UNAVAILABLE),
        (423, {"success": False, "message": "invalid"}, VerificationOutcome.INVALID_CREDENTIALS),
        (500, {}, VerificationOutcome.PROVIDER_UNAVAILABLE),
    ],
)
def test_azampay_verification_only_generates_a_token(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    body: dict[str, object],
    outcome: VerificationOutcome,
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status_code, json=body)

    monkeypatch.setattr(AzamPayAdapter, "transport", _mock(handler))
    result = _run(
        AzamPayAdapter().verify_credentials(
            credentials={"app_name": "shop", "client_id": "cid", "client_secret": AZ_SECRET},
            environment=GatewayEnvironment.SANDBOX,
        )
    )
    assert result.outcome is outcome
    assert AZ_SECRET not in result.message
    (request,) = seen
    assert (
        str(request.url)
        == "https://authenticator-sandbox.azampay.co.tz/AppRegistration/GenerateToken"
    )
    assert json.loads(request.content) == {
        "appName": "shop",
        "clientId": "cid",
        "clientSecret": AZ_SECRET,
    }


def test_azampay_production_is_never_guessed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(AzamPayAdapter, "transport", _mock(_no_network))
    result = _run(
        AzamPayAdapter().verify_credentials(
            credentials={"app_name": "a", "client_id": "b", "client_secret": "c"},
            environment=GatewayEnvironment.PRODUCTION,
        )
    )
    assert result.outcome is VerificationOutcome.CONFIGURATION_INCOMPLETE


# --------------------------------------------------------------- DaliPay


@pytest.mark.parametrize(
    ("status_code", "outcome"),
    [
        (404, VerificationOutcome.CONNECTED),
        (401, VerificationOutcome.INVALID_CREDENTIALS),
        (403, VerificationOutcome.CONFIGURATION_INCOMPLETE),
        (200, VerificationOutcome.PROVIDER_UNAVAILABLE),
        (500, VerificationOutcome.PROVIDER_UNAVAILABLE),
    ],
)
def test_dalipay_verification_is_a_harmless_lookup(
    monkeypatch: pytest.MonkeyPatch, status_code: int, outcome: VerificationOutcome
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status_code, json={"detail": "x"})

    monkeypatch.setattr(DaliPayAdapter, "transport", _mock(handler))
    result = _run(
        DaliPayAdapter().verify_credentials(
            credentials={"public_key": DP_PK_TEST, "secret_key": DP_SK_TEST},
            environment=GatewayEnvironment.SANDBOX,
        )
    )
    assert result.outcome is outcome
    assert DP_SK_TEST not in result.message
    (request,) = seen
    assert request.method == "GET"
    assert request.url.host == "app.dalipay.co.tz"
    parts = request.url.path.split("/")
    assert parts[:4] == ["", "api", "v1", "collections"] and parts[-1] == "status"
    UUID(parts[4])  # a random id, never a real payment
    assert request.headers["x-public-key"] == DP_PK_TEST
    assert request.headers["x-secret-key"] == DP_SK_TEST


def test_dalipay_keys_must_match_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = DaliPayAdapter()
    production = GatewayEnvironment.PRODUCTION
    sandbox = GatewayEnvironment.SANDBOX
    live = {"public_key": DP_PK_LIVE, "secret_key": DP_SK_LIVE}
    test = {"public_key": DP_PK_TEST, "secret_key": DP_SK_TEST}
    assert adapter.check_values(values=test, environment=production)
    assert adapter.check_values(values=live, environment=sandbox)
    mixed = {"public_key": DP_PK_TEST, "secret_key": DP_SK_LIVE}
    assert adapter.check_values(values=mixed, environment=sandbox)
    assert adapter.check_values(values=live, environment=production) is None
    monkeypatch.setattr(DaliPayAdapter, "transport", _mock(_no_network))
    result = _run(adapter.verify_credentials(credentials=test, environment=production))
    assert result.outcome is VerificationOutcome.CONFIGURATION_INCOMPLETE


# ------------------------------------------------------------- SonicPesa


@pytest.mark.parametrize(
    ("status_code", "outcome"),
    [
        (404, VerificationOutcome.CONNECTED),
        (401, VerificationOutcome.INVALID_CREDENTIALS),
        (403, VerificationOutcome.INVALID_CREDENTIALS),
        (200, VerificationOutcome.PROVIDER_UNAVAILABLE),
        (422, VerificationOutcome.PROVIDER_UNAVAILABLE),
        (500, VerificationOutcome.PROVIDER_UNAVAILABLE),
    ],
)
def test_sonicpesa_verification_is_a_harmless_lookup(
    monkeypatch: pytest.MonkeyPatch, status_code: int, outcome: VerificationOutcome
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status_code, json={"message": "x"})

    monkeypatch.setattr(SonicPesaAdapter, "transport", _mock(handler))
    result = _run(
        SonicPesaAdapter().verify_credentials(
            credentials={"api_key": SP_KEY, "api_secret": SP_SECRET},
            environment=GatewayEnvironment.PRODUCTION,
        )
    )
    assert result.outcome is outcome
    assert SP_SECRET not in result.message
    (request,) = seen
    # A status lookup, never create_order: nothing is charged.
    assert str(request.url) == "https://api.sonicpesa.com/api/v1/payment/order_status"
    assert json.loads(request.content)["order_id"].startswith("ib-verify-")
    assert request.headers["x-api-key"] == SP_KEY
    assert request.headers["x-api-secret"] == SP_SECRET


# ------------------------------------------------------------------- API


def _snippe_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/v1/payments/balance":
        return httpx.Response(
            200,
            json={
                "data": {
                    "available": {"currency": "TZS", "value": 6943},
                    "balance": {"currency": "TZS", "value": 6943},
                }
            },
        )
    raise AssertionError(f"unexpected Snippe call {request.method} {request.url}")


@pytest.fixture
def _storage(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    settings = get_settings()
    monkeypatch.setattr(
        settings, "payment_credentials_encryption_key", Fernet.generate_key().decode()
    )
    monkeypatch.setattr(settings, "public_api_domain", "api.example.test")
    # Collections through tenant gateways switched ON: Snippe and the
    # verify-only providers must still not become a default.
    monkeypatch.setattr(settings, "tenant_gateway_collections_enabled", True)
    monkeypatch.setattr(SnippeAdapter, "transport", _mock(_snippe_handler))
    monkeypatch.setattr(
        DaliPayAdapter, "transport", _mock(lambda r: httpx.Response(404, json={}))
    )
    monkeypatch.setattr(
        SonicPesaAdapter, "transport", _mock(lambda r: httpx.Response(404, json={}))
    )
    monkeypatch.setattr(
        AzamPayAdapter,
        "transport",
        _mock(
            lambda r: httpx.Response(200, json={"success": True, "data": {"accessToken": "t"}})
        ),
    )
    yield


def _owner(ctx: SeededContext) -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant(name="Beta Providers Tenant")
    return tenant_id, auth_header(
        user_id=ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
    )


def _connect(
    headers: dict[str, str], provider: str, environment: str, credentials: dict[str, str]
) -> dict[str, Any]:
    response = client.post(
        URL,
        headers=headers,
        json={
            "provider": provider,
            "display_name": f"My {provider}",
            "environment": environment,
            "credentials": credentials,
        },
    )
    assert response.status_code == 201, response.text
    for value in credentials.values():
        if len(value) >= 12 and not value.startswith("gw_pk_"):
            assert value not in response.text
    return dict(response.json()["data"])


SNIPPE_CREDS = {"api_key": SNIPPE_KEY, "webhook_signing_key": SNIPPE_SIGNING}
BETA_CONNECTIONS = [
    ("SNIPPE", "production", SNIPPE_CREDS),
    ("AZAMPAY", "sandbox", {"app_name": "shop", "client_id": "cid", "client_secret": AZ_SECRET}),
    ("DALIPAY", "sandbox", {"public_key": DP_PK_TEST, "secret_key": DP_SK_TEST}),
    ("SONICPESA", "production", {"api_key": SP_KEY, "api_secret": SP_SECRET}),
]


def _wallet_and_ledger_empty(ctx: SeededContext, tenant_id: UUID) -> None:
    assert ctx._conn is not None
    with ctx._conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM ledger_entries WHERE tenant_id = %s", (tenant_id,))
        assert cur.fetchone() == (0,)
        cur.execute(
            "SELECT coalesce(sum(available_balance_tzs + pending_balance_tzs), 0) "
            "FROM tenant_wallets WHERE tenant_id = %s",
            (tenant_id,),
        )
        row = cur.fetchone()
        assert row is not None and Decimal(row[0]) == 0
        cur.execute("SELECT count(*) FROM transactions WHERE tenant_id = %s", (tenant_id,))
        assert cur.fetchone() == (0,)


def _audit_text(ctx: SeededContext, tenant_id: UUID) -> str:
    assert ctx._conn is not None
    with ctx._conn.cursor() as cur:
        cur.execute(
            "SELECT coalesce(string_agg(metadata::text, ' '), '') FROM audit_logs "
            "WHERE tenant_id = %s",
            (tenant_id,),
        )
        row = cur.fetchone()
    return str(row[0]) if row else ""


@pytest.mark.usefixtures("_storage")
@pytest.mark.parametrize(("provider", "environment", "credentials"), BETA_CONNECTIONS)
def test_beta_providers_connect_verify_but_never_become_default(
    provider: str, environment: str, credentials: dict[str, str]
) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _owner(ctx)
        gateway = _connect(headers, provider, environment, credentials)
        assert gateway["status"] == "unverified"
        verified = client.post(f"{URL}/{gateway['id']}/verify", headers=headers)
        assert verified.status_code == 200, verified.text
        data = verified.json()["data"]
        assert data["outcome"] == "connected"
        assert data["gateway"]["can_collect"] is False
        refused = client.put(
            f"{URL}/default",
            headers=headers,
            json={"collection_gateway": "tenant_gateway", "gateway_id": gateway["id"]},
        )
        assert refused.status_code == 422
        overview = client.get(URL, headers=headers).json()["data"]
        assert overview["choice"]["collection_gateway"] == "infinity_billing"

        audit = _audit_text(ctx, tenant_id)
        for value in credentials.values():
            if value not in ("shop", "cid"):
                assert value not in audit
        _wallet_and_ledger_empty(ctx, tenant_id)


@pytest.mark.usefixtures("_storage")
def test_snippe_balance_is_shown_but_never_touches_the_wallet() -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _owner(ctx)
        gateway = _connect(headers, "SNIPPE", "production", SNIPPE_CREDS)
        unverified = client.get(f"{URL}/{gateway['id']}/balance", headers=headers)
        assert unverified.status_code == 422
        client.post(f"{URL}/{gateway['id']}/verify", headers=headers)
        response = client.get(f"{URL}/{gateway['id']}/balance", headers=headers)
        assert response.status_code == 200, response.text
        balance = response.json()["data"]
        assert balance["available"] == "6943"  # a Decimal string, never a float
        assert balance["currency"] == "TZS"
        assert SNIPPE_KEY not in response.text
        _wallet_and_ledger_empty(ctx, tenant_id)

        dalipay = _connect(
            headers, "DALIPAY", "sandbox", {"public_key": DP_PK_TEST, "secret_key": DP_SK_TEST}
        )
        client.post(f"{URL}/{dalipay['id']}/verify", headers=headers)
        no_balance = client.get(f"{URL}/{dalipay['id']}/balance", headers=headers)
        assert no_balance.status_code == 422


@pytest.mark.usefixtures("_storage")
def test_balance_needs_a_gateway_manager_of_the_same_tenant() -> None:
    with SeededContext() as ctx_a, SeededContext() as ctx_b:
        tenant_a, headers_a = _owner(ctx_a)
        _, headers_b = _owner(ctx_b)
        gateway = _connect(headers_a, "SNIPPE", "production", SNIPPE_CREDS)
        client.post(f"{URL}/{gateway['id']}/verify", headers=headers_a)
        assert client.get(f"{URL}/{gateway['id']}/balance", headers=headers_b).status_code == 404
        assert client.post(f"{URL}/{gateway['id']}/verify", headers=headers_b).status_code == 404
        assert client.get(URL, headers=headers_b).json()["data"]["gateways"] == []
        admin = auth_header(user_id=ctx_a.new_user(role_code="SUPER_ADMIN", tenant_id=None))
        assert client.get(f"{URL}/{gateway['id']}/balance", headers=admin).status_code in (
            401,
            403,
        )
        summary = client.get("/api/v1/super-admin/payment-infrastructure", headers=admin)
        assert summary.status_code == 200
        assert SNIPPE_KEY not in summary.text and SNIPPE_SIGNING not in summary.text
        assert str(tenant_a) not in str(gateway["webhook_url"])


@pytest.mark.usefixtures("_storage")
def test_snippe_webhook_url_is_per_integration_and_signed() -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _owner(ctx)
        gateway = _connect(headers, "SNIPPE", "production", SNIPPE_CREDS)
        url = str(gateway["webhook_url"])
        assert url.startswith("https://api.example.test/api/v1/webhooks/payment-gateways/snippe/gw_")
        assert str(tenant_id) not in url and str(gateway["id"]) not in url

        path = url.split("api.example.test", 1)[1]
        raw, signed = _snippe_signed(SNIPPE_EVENT)
        first = client.post(path, content=raw, headers=signed)
        assert first.status_code == 200, first.text
        assert first.json()["duplicate"] is False
        assert client.post(path, content=raw, headers=signed).json()["duplicate"] is True
        forged = {**signed, "X-Webhook-Signature": "0" * 64}
        assert client.post(path, content=raw, headers=forged).status_code == 401
        stale_raw, stale = _snippe_signed(SNIPPE_EVENT, at=int(time.time()) - 900)
        assert client.post(path, content=stale_raw, headers=stale).status_code == 401
        other = path.replace("/snippe/", "/infinitypay/")
        assert client.post(other, content=raw, headers=signed).status_code == 404
        # A webhook is a signal, never money: nothing reaches the wallet.
        _wallet_and_ledger_empty(ctx, tenant_id)


@pytest.mark.usefixtures("_storage")
def test_verify_only_providers_get_no_webhook_url() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        for provider, environment, credentials in BETA_CONNECTIONS[1:]:
            gateway = _connect(headers, provider, environment, credentials)
            assert gateway["webhook_url"] is None, provider


@pytest.mark.usefixtures("_storage")
def test_new_provider_credentials_are_validated_without_echoing_them() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        cases = [
            ("SNIPPE", "production", {"api_key": "sk_live_not_snippe_123456"}, "snp_"),
            ("SNIPPE", "sandbox", SNIPPE_CREDS, "sandbox environment"),
            ("AZAMPAY", "production", BETA_CONNECTIONS[1][2], "production environment"),
            ("DALIPAY", "production", BETA_CONNECTIONS[2][2], "don't match production"),
            ("SONICPESA", "production", {"api_key": SP_KEY}, "Missing required"),
        ]
        for provider, environment, credentials, message in cases:
            response = client.post(
                URL,
                headers=headers,
                json={
                    "provider": provider,
                    "display_name": "Shop gateway",
                    "environment": environment,
                    "credentials": credentials,
                },
            )
            assert response.status_code == 422, (provider, response.text)
            assert message in response.json()["error"]["message"], provider
            for value in credentials.values():
                assert value not in response.json()["error"]["message"]
