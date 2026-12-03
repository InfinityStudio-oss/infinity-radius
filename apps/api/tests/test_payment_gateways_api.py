"""Tenant payment gateways API — integration tests against local Postgres.

A fake adapter ("FakePay") is registered ONLY inside these tests; the
production registry ships no connectable provider. The secrets below must
never appear in any response body, audit row or plaintext column.
"""

import hashlib
import hmac
import json
from collections.abc import Iterator, Mapping
from uuid import UUID

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app
from app.payment_gateways.base import (
    CredentialField,
    GatewayCapability,
    GatewayEnvironment,
    PaymentGatewayAdapter,
    ProviderAvailability,
    ProviderCategory,
    ProviderDefinition,
    VerificationOutcome,
    VerificationResult,
    WebhookSupport,
    WebhookVerification,
)
from app.payment_gateways.registry import ProviderRegistry
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext

client = TestClient(app)
URL = "/api/v1/payment-gateways"

GOOD_KEY = "fake_live_GOOD_api_key_7Y3K"
WEBHOOK_SECRET = "fakewh_TOP_SECRET_signing_value_Q9Z1"
SECRETS = (GOOD_KEY, WEBHOOK_SECRET)


class FakePayAdapter(PaymentGatewayAdapter):
    definition = ProviderDefinition(
        key="fakepay",
        name="FakePay",
        category=ProviderCategory.MOBILE_MONEY,
        description="Test-only provider",
        availability=ProviderAvailability.AVAILABLE,
        capabilities=frozenset(
            {
                GatewayCapability.COLLECTIONS,
                GatewayCapability.STATUS_CHECK,
                GatewayCapability.WEBHOOKS,
                GatewayCapability.MOBILE_MONEY,
            }
        ),
        credential_fields=(
            CredentialField(key="merchant_id", label="Merchant ID", secret=False),
            CredentialField(key="api_key", label="API Key"),
            CredentialField(key="webhook_secret", label="Webhook Secret", required=False),
        ),
        requires_webhook=True,
        webhook_support=WebhookSupport.SIGNED,
    )

    async def verify_credentials(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> VerificationResult:
        if credentials.get("api_key") == "explode":
            raise RuntimeError(f"provider said no to key {credentials['api_key']} {GOOD_KEY}")
        if credentials.get("api_key") == GOOD_KEY:
            return VerificationResult(VerificationOutcome.CONNECTED, "Connected to FakePay")
        return VerificationResult(VerificationOutcome.INVALID_CREDENTIALS, "Invalid API key")

    def verify_webhook(
        self, *, credentials: Mapping[str, str], headers: Mapping[str, str], body: bytes
    ) -> WebhookVerification:
        expected = hmac.new(
            credentials["webhook_secret"].encode(), body, hashlib.sha256
        ).hexdigest()
        valid = hmac.compare_digest(headers.get("x-fakepay-signature", ""), expected)
        data = json.loads(body)
        return WebhookVerification(
            valid=valid,
            event_id=data.get("id"),
            internal_reference=data.get("ref"),
            raw_status=data.get("status"),
        )


@pytest.fixture(autouse=True)
def _fake_registry_and_key(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    registry = ProviderRegistry()
    registry.register_adapter(FakePayAdapter)
    registry.register_catalog_entry(
        ProviderDefinition(
            key="card_gateway",
            name="Card Gateway",
            category=ProviderCategory.CARD,
            description="planned",
            availability=ProviderAvailability.COMING_SOON,
        )
    )
    monkeypatch.setattr("app.services.payment_gateways.get_provider_registry", lambda: registry)
    monkeypatch.setattr("app.payment_gateways.routing.get_provider_registry", lambda: registry)
    monkeypatch.setattr(
        "app.services.payment_infrastructure.get_provider_registry", lambda: registry
    )
    settings = get_settings()
    monkeypatch.setattr(
        settings, "payment_credentials_encryption_key", Fernet.generate_key().decode()
    )
    monkeypatch.setattr(settings, "public_api_domain", "api.example.test")
    # FakePay collects; most tests here need a gateway that can be default.
    monkeypatch.setattr(settings, "tenant_gateway_collections_enabled", True)
    yield


def _connect_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "provider": "fakepay",
        "display_name": "My FakePay",
        "environment": "production",
        "credentials": {
            "merchant_id": "MERCH-001",
            "api_key": GOOD_KEY,
            "webhook_secret": WEBHOOK_SECRET,
        },
    }
    body.update(overrides)
    return body


def _assert_no_secrets(text: str) -> None:
    for secret in SECRETS:
        assert secret not in text


def _owner(ctx: SeededContext, name: str = "Gateway Tenant") -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant(name=name)
    user_id = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
    return tenant_id, auth_header(user_id=user_id)


def _connect(headers: dict[str, str], **overrides: object) -> dict[str, object]:
    response = client.post(URL, headers=headers, json=_connect_body(**overrides))
    assert response.status_code == 201, response.text
    return response.json()["data"]


# ------------------------------------------------------------------ overview


def test_a_tenant_that_never_chose_keeps_the_infinity_billing_gateway() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        response = client.get(URL, headers=headers)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["choice"] == {
        "collection_gateway": "infinity_billing",
        "gateway_id": None,
        "explicit": False,
    }
    assert data["infinity_billing"]["is_default"] is True
    assert data["infinity_billing"]["settlement_mode"] == "direct_merchant_settlement"
    assert data["infinity_billing"]["withdrawals"] == "not_enabled"
    assert data["gateways"] == []
    assert data["can_manage"] is True
    assert data["credential_storage_available"] is True


@pytest.mark.parametrize(("payouts_on", "expected"), [(True, "available"), (False, "paused")])
def test_withdrawal_availability_follows_custody_mode_and_payout_switch(
    monkeypatch: pytest.MonkeyPatch, payouts_on: bool, expected: str
) -> None:
    monkeypatch.setattr(get_settings(), "selcom_production_payouts_enabled", payouts_on)
    with SeededContext() as ctx:
        tenant_id, headers = _owner(ctx)
        ctx.new_settlement_config(tenant_id=tenant_id, mode="platform_managed_wallet")
        data = client.get(URL, headers=headers).json()["data"]
    assert data["infinity_billing"]["withdrawals"] == expected


def test_provider_catalog_marks_availability() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        providers = client.get(f"{URL}/providers", headers=headers).json()["data"]
    by_key = {p["key"]: p for p in providers}
    assert by_key["fakepay"]["availability"] == "available"
    assert by_key["card_gateway"]["availability"] == "coming_soon"
    assert by_key["card_gateway"]["credential_fields"] == []


# ------------------------------------------------------------------ connect


def test_connect_stores_only_ciphertext_and_returns_masked_hints() -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _owner(ctx)
        response = client.post(URL, headers=headers, json=_connect_body())
        assert response.status_code == 201
        _assert_no_secrets(response.text)
        gateway = response.json()["data"]
        assert gateway["status"] == "unverified"
        assert gateway["credential_hints"] == {
            "merchant_id": "MERCH-001",  # non-secret: shown in full
            "api_key": "••••7Y3K",
            "webhook_secret": "••••Q9Z1",
        }
        # Per integration: provider slug + random public id.
        assert gateway["webhook_url"].startswith(
            "https://api.example.test/api/v1/webhooks/payment-gateways/fakepay/gw_"
        )
        assert str(tenant_id) not in gateway["webhook_url"]

        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute(
                "SELECT row_to_json(g)::text FROM tenant_payment_gateways g WHERE tenant_id = %s",
                (tenant_id,),
            )
            row = cur.fetchone()
            cur.execute(
                "SELECT coalesce(string_agg(action || ' ' || coalesce(metadata::text, ''), ' '),"
                " '') FROM audit_logs WHERE tenant_id = %s",
                (tenant_id,),
            )
            audit = cur.fetchone()
        assert row is not None and audit is not None
        _assert_no_secrets(row[0])
        assert "payment_gateway.connected" in audit[0]
        _assert_no_secrets(audit[0])

        listed = client.get(URL, headers=headers)
        _assert_no_secrets(listed.text)
        assert "encrypted_credentials" not in listed.text


def test_coming_soon_providers_cannot_be_connected() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        response = client.post(
            URL, headers=headers, json=_connect_body(provider="card_gateway", credentials={})
        )
    assert response.status_code == 422
    assert "isn't available" in response.json()["error"]["message"]


def test_missing_and_unknown_fields_are_rejected_without_echoing_values() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        missing = client.post(
            URL, headers=headers, json=_connect_body(credentials={"merchant_id": "M"})
        )
        unknown = client.post(
            URL,
            headers=headers,
            json=_connect_body(credentials={"api_key": GOOD_KEY, "merchant_id": "M", "pin": "1"}),
        )
    assert missing.status_code == 422
    assert "API Key" in missing.json()["error"]["message"]
    assert unknown.status_code == 422
    assert "pin" in unknown.json()["error"]["message"]
    _assert_no_secrets(unknown.text)


def test_the_same_provider_and_environment_cannot_be_connected_twice() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        _connect(headers)
        duplicate = client.post(URL, headers=headers, json=_connect_body())
        sandbox = client.post(URL, headers=headers, json=_connect_body(environment="sandbox"))
    assert duplicate.status_code == 409
    assert sandbox.status_code == 201


def test_without_an_encryption_key_nothing_is_stored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "payment_credentials_encryption_key", None)
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        response = client.post(URL, headers=headers, json=_connect_body())
        listed = client.get(URL, headers=headers).json()["data"]
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "gateway_storage_unavailable"
    assert listed["gateways"] == []
    assert listed["credential_storage_available"] is False


# ------------------------------------------------------------------ RBAC


def test_accountants_can_view_but_not_change_gateways() -> None:
    with SeededContext() as ctx:
        tenant_id, owner_headers = _owner(ctx)
        gateway = _connect(owner_headers)
        accountant = auth_header(user_id=ctx.new_user(role_code="ACCOUNTANT", tenant_id=tenant_id))
        view = client.get(URL, headers=accountant)
        attempts = [
            client.post(URL, headers=accountant, json=_connect_body(environment="sandbox")),
            client.post(f"{URL}/{gateway['id']}/verify", headers=accountant),
            client.put(
                f"{URL}/{gateway['id']}/credentials",
                headers=accountant,
                json={"credentials": {"api_key": "x" * 20}},
            ),
            client.post(f"{URL}/{gateway['id']}/disable", headers=accountant),
            client.delete(f"{URL}/{gateway['id']}", headers=accountant),
            client.put(
                f"{URL}/default",
                headers=accountant,
                json={"collection_gateway": "infinity_billing"},
            ),
        ]
    assert view.status_code == 200
    assert view.json()["data"]["can_manage"] is False
    assert [r.status_code for r in attempts] == [403] * len(attempts)


@pytest.mark.parametrize("role", ["CASHIER", "CUSTOMER_CARE", "NETWORK_TECHNICIAN"])
def test_frontline_and_network_staff_cannot_see_gateways(role: str) -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        headers = auth_header(user_id=ctx.new_user(role_code=role, tenant_id=tenant_id))
        response = client.get(URL, headers=headers)
    assert response.status_code == 403


def test_super_admins_cannot_use_tenant_gateway_routes() -> None:
    with SeededContext() as ctx:
        admin = auth_header(user_id=ctx.new_user(role_code="SUPER_ADMIN"))
        response = client.get(URL, headers=admin)
    assert response.status_code == 403


# ------------------------------------------------------------------ isolation


def test_tenants_cannot_see_or_touch_each_others_gateways() -> None:
    with SeededContext() as ctx_a, SeededContext() as ctx_b:
        _, headers_a = _owner(ctx_a, "Tenant A")
        _, headers_b = _owner(ctx_b, "Tenant B")
        gateway_a = _connect(headers_a)
        gid = gateway_a["id"]

        assert client.get(URL, headers=headers_b).json()["data"]["gateways"] == []
        responses = [
            client.post(f"{URL}/{gid}/verify", headers=headers_b),
            client.put(
                f"{URL}/{gid}/credentials",
                headers=headers_b,
                json={"credentials": {"api_key": "y" * 20}},
            ),
            client.post(f"{URL}/{gid}/disable", headers=headers_b),
            client.delete(f"{URL}/{gid}", headers=headers_b),
        ]
        default = client.put(
            f"{URL}/default",
            headers=headers_b,
            json={"collection_gateway": "tenant_gateway", "gateway_id": gid},
        )
        still_there = client.get(URL, headers=headers_a).json()["data"]["gateways"]

    assert [r.status_code for r in responses] == [404, 404, 404, 404]
    assert default.status_code == 422
    assert [g["id"] for g in still_there] == [gid]
    assert still_there[0]["is_enabled"] is True


# ------------------------------------------------------------------ verify / rotate


def test_verification_updates_status_and_never_leaks_provider_errors() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        good = _connect(headers)
        ok = client.post(f"{URL}/{good['id']}/verify", headers=headers)

        bad = _connect(
            headers,
            environment="sandbox",
            credentials={"merchant_id": "M", "api_key": "explode"},
        )
        boom = client.post(f"{URL}/{bad['id']}/verify", headers=headers)

    assert ok.status_code == 200
    assert ok.json()["data"]["outcome"] == "connected"
    assert ok.json()["data"]["gateway"]["status"] == "connected"
    assert ok.json()["data"]["gateway"]["last_verified_at"] is not None

    assert boom.status_code == 200
    assert boom.json()["data"]["outcome"] == "provider_unavailable"
    assert "explode" not in boom.text
    _assert_no_secrets(boom.text)


def test_rotation_replaces_only_given_fields_and_requires_reverification() -> None:
    new_key = "fake_live_ROTATED_key_value_A1B2"
    with SeededContext() as ctx:
        tenant_id, headers = _owner(ctx)
        gateway = _connect(headers)
        client.post(f"{URL}/{gateway['id']}/verify", headers=headers)

        rotated = client.put(
            f"{URL}/{gateway['id']}/credentials",
            headers=headers,
            json={"credentials": {"api_key": new_key}},
        )
        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute(
                "SELECT metadata::text FROM audit_logs WHERE tenant_id = %s "
                "AND action = 'payment_gateway.credentials_rotated'",
                (tenant_id,),
            )
            audit = cur.fetchone()

    assert rotated.status_code == 200
    data = rotated.json()["data"]
    assert data["status"] == "unverified"
    assert data["credentials_rotated_at"] is not None
    assert data["credential_hints"]["api_key"] == "••••A1B2"
    assert data["credential_hints"]["webhook_secret"] == "••••Q9Z1"  # kept
    assert new_key not in rotated.text
    assert audit is not None
    assert '"fields_replaced": ["api_key"]' in audit[0]
    assert new_key not in audit[0]


# ------------------------------------------------------------------ default + routing


def test_only_a_verified_collecting_gateway_can_become_the_default() -> None:
    with SeededContext() as ctx:
        _, headers = _owner(ctx)
        gateway = _connect(headers)
        body = {"collection_gateway": "tenant_gateway", "gateway_id": gateway["id"]}

        unverified = client.put(f"{URL}/default", headers=headers, json=body)
        client.post(f"{URL}/{gateway['id']}/verify", headers=headers)
        verified = client.put(f"{URL}/default", headers=headers, json=body)
        overview = client.get(URL, headers=headers).json()["data"]

        cannot_disable = client.post(f"{URL}/{gateway['id']}/disable", headers=headers)
        cannot_remove = client.delete(f"{URL}/{gateway['id']}", headers=headers)

        back = client.put(
            f"{URL}/default", headers=headers, json={"collection_gateway": "infinity_billing"}
        )
        removed = client.delete(f"{URL}/{gateway['id']}", headers=headers)

    assert unverified.status_code == 422
    assert verified.status_code == 200
    assert overview["choice"]["collection_gateway"] == "tenant_gateway"
    assert overview["infinity_billing"]["is_default"] is False
    assert overview["gateways"][0]["is_default"] is True
    assert cannot_disable.status_code == 422
    assert cannot_remove.status_code == 422
    assert back.status_code == 200
    assert removed.status_code == 200


@pytest.mark.parametrize("switch_off_after_default", [False, True])
def test_payments_never_fall_back_to_infinity_billing(
    monkeypatch: pytest.MonkeyPatch, switch_off_after_default: bool
) -> None:
    """With the tenant's own gateway as default, a collection that gateway
    can't take is refused outright — even with every Selcom switch on, and
    even when the platform switch for tenant-gateway collections is turned
    off after the default was chosen — and creates no transaction."""
    settings = get_settings()
    monkeypatch.setattr(settings, "selcom_collection_enabled", True)
    monkeypatch.setattr(settings, "selcom_collection_production_enabled", True)

    def no_selcom(*args: object, **kwargs: object) -> None:  # pragma: no cover
        raise AssertionError("Selcom must never be contacted")

    monkeypatch.setattr("app.services.selcom_payment_provider.SelcomCollectionClient", no_selcom)
    with SeededContext() as ctx:
        tenant_id, headers = _owner(ctx)
        gateway = _connect(headers)
        client.post(f"{URL}/{gateway['id']}/verify", headers=headers)
        chosen = client.put(
            f"{URL}/default",
            headers=headers,
            json={"collection_gateway": "tenant_gateway", "gateway_id": gateway["id"]},
        )
        assert chosen.status_code == 200, chosen.text
        if switch_off_after_default:
            monkeypatch.setattr(settings, "tenant_gateway_collections_enabled", False)

        response = client.post(
            "/api/v1/collections",
            headers=headers,
            json={"amount": "1000.00", "phone": "255712345678"},
        )
        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM transactions WHERE tenant_id = %s", (tenant_id,))
            count = cur.fetchone()

    assert response.status_code == 422
    assert "can't take payments" in response.json()["error"]["message"]
    assert count == (0,)


# ------------------------------------------------------------------ webhooks


def _signed(body: dict[str, object]) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body).encode()
    signature = hmac.new(WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"x-fakepay-signature": signature, "content-type": "application/json"}


def test_webhooks_are_verified_recorded_once_and_never_trusted_unsigned() -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _owner(ctx)
        gateway = _connect(headers)
        path = gateway["webhook_url"].split("api.example.test", 1)[1]

        raw, signed_headers = _signed({"id": "evt_1", "ref": "col-1", "status": "SUCCESSFUL"})
        first = client.post(path, content=raw, headers=signed_headers)
        replay = client.post(path, content=raw, headers=signed_headers)
        forged = client.post(path, content=raw, headers={"x-fakepay-signature": "0" * 64})
        unknown = client.post(
            "/api/v1/webhooks/gateways/gw_does_not_exist", content=raw, headers=signed_headers
        )

        client.post(f"{URL}/{gateway['id']}/disable", headers=headers)
        disabled = client.post(path, content=raw, headers=signed_headers)

        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute(
                "SELECT count(*), bool_and(signature_verified), bool_and(NOT processed) "
                "FROM payment_webhooks WHERE tenant_id = %s",
                (tenant_id,),
            )
            stored = cur.fetchone()
        last_webhook = client.get(URL, headers=headers).json()["data"]["gateways"][0][
            "last_webhook_at"
        ]

    assert first.status_code == 200 and first.json() == {"received": True, "duplicate": False}
    assert replay.status_code == 200 and replay.json()["duplicate"] is True
    assert forged.status_code == 401
    assert unknown.status_code == 404
    assert disabled.status_code == 404
    assert stored == (1, True, True)
    assert last_webhook is not None


# ------------------------------------------------------------------ super admin


def test_super_admin_sees_gateway_state_but_never_credentials() -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _owner(ctx, "Oversight Tenant")
        gateway = _connect(headers)
        client.post(f"{URL}/{gateway['id']}/verify", headers=headers)
        admin = auth_header(user_id=ctx.new_user(role_code="SUPER_ADMIN"))
        response = client.get("/api/v1/super-admin/payment-infrastructure", headers=admin)
        tenant_view = client.get("/api/v1/super-admin/payment-infrastructure", headers=headers)

    assert response.status_code == 200
    _assert_no_secrets(response.text)
    assert "••••" not in response.text  # not even masked hints
    assert "encrypted_credentials" not in response.text
    row = next(r for r in response.json()["data"]["rows"] if r["tenant_id"] == str(tenant_id))
    assert row["collection_gateway"] == "infinity_billing"
    assert row["collection_gateway_explicit"] is False
    assert row["settlement_mode"] == "direct_merchant_settlement"
    assert row["gateways"] == [
        {
            "id": gateway["id"],
            "provider": "fakepay",
            "provider_name": "FakePay",
            "display_name": "My FakePay",
            "environment": "production",
            "status": "connected",
            "is_enabled": True,
            "is_default": False,
            "credential_state": "configured",
            "last_verified_at": row["gateways"][0]["last_verified_at"],
            "last_webhook_at": None,
        }
    ]
    assert row["completed_volume_30d_tzs"] == "0.00"
    assert tenant_view.status_code == 403
