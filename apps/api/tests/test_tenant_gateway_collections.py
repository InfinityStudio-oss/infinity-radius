"""Collections through a tenant's own InfinityPay account, end to end.

Real registry, real InfinityPay adapter, real encrypted credentials, real
API routes and the real reconcile path. Only InfinityPay's HTTP is fake: a
scripted stand-in that records every request, so every test can assert
exactly what would have been sent — and that nothing reached Selcom or the
Infinity Billing wallet/ledger.
"""

import asyncio
import hashlib
import hmac
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.main import app
from app.payment_gateways.adapters.infinitypay import InfinityPayAdapter
from app.services.collections import CollectionService
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext

client = TestClient(app)
GATEWAYS = "/api/v1/payment-gateways"
COLLECTIONS = "/api/v1/collections"
KEY = "sk_test_FAKE_FIXTURE_ONLY_1"
SIGNING = "whsec_FAKE_FIXTURE_ONLY"
PHONE = "0712345678"


@dataclass
class FakeInfinityPay:
    """Scripted InfinityPay. `push` answers wallet-push; `collections`
    answers status lookups by collection_id (verification probes get 404)."""

    push: tuple[int, dict[str, Any]] | Exception = (
        202,
        {"success": True, "data": {"collection_id": "col_1", "status": "processing"}},
    )
    collections: dict[str, dict[str, Any]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST" and request.url.path == "/v1/collections/wallet-push":
            if isinstance(self.push, Exception):
                raise self.push
            code, body = self.push
            return httpx.Response(code, json=body)
        if request.method == "GET" and request.url.path.startswith("/v1/collections/"):
            collection_id = request.url.path.rsplit("/", 1)[1]
            data = self.collections.get(collection_id)
            if data is None:
                return httpx.Response(404, json={"detail": "Collection not found"})
            return httpx.Response(200, json={"success": True, "data": data})
        return httpx.Response(500)

    @property
    def pushes(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == "POST"]


@pytest.fixture
def ipay(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeInfinityPay]:
    fake = FakeInfinityPay()
    monkeypatch.setattr(InfinityPayAdapter, "transport", httpx.MockTransport(fake.handler))
    settings = get_settings()
    monkeypatch.setattr(
        settings, "payment_credentials_encryption_key", Fernet.generate_key().decode()
    )
    monkeypatch.setattr(settings, "public_api_domain", "api.example.test")
    monkeypatch.setattr(settings, "tenant_gateway_collections_enabled", True)
    # Selcom fully "on": proves the tenant route never touches it anyway.
    monkeypatch.setattr(settings, "selcom_collection_enabled", True)
    monkeypatch.setattr(settings, "selcom_collection_production_enabled", True)

    def no_selcom(*args: object, **kwargs: object) -> None:  # pragma: no cover
        raise AssertionError("Selcom must never be contacted on the tenant-gateway route")

    monkeypatch.setattr("app.services.selcom_payment_provider.SelcomCollectionClient", no_selcom)
    yield fake


def _tenant(ctx: SeededContext, role: str = "TENANT_OWNER") -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant(name="IPay Tenant")
    return tenant_id, auth_header(user_id=ctx.new_user(role_code=role, tenant_id=tenant_id))


def _connect_default(headers: dict[str, str]) -> dict[str, Any]:
    created = client.post(
        GATEWAYS,
        headers=headers,
        json={
            "provider": "INFINITYPAY",
            "display_name": "Shop InfinityPay",
            "environment": "sandbox",
            "credentials": {"secret_key": KEY, "webhook_signing_secret": SIGNING},
        },
    )
    assert created.status_code == 201, created.text
    gateway = created.json()["data"]
    verified = client.post(f"{GATEWAYS}/{gateway['id']}/verify", headers=headers)
    assert verified.json()["data"]["outcome"] == "connected"
    chosen = client.put(
        f"{GATEWAYS}/default",
        headers=headers,
        json={"collection_gateway": "tenant_gateway", "gateway_id": gateway["id"]},
    )
    assert chosen.status_code == 200, chosen.text
    return dict(gateway)


def _collect(headers: dict[str, str], amount: str = "1000.00") -> dict[str, Any]:
    response = client.post(COLLECTIONS, headers=headers, json={"amount": amount, "phone": PHONE})
    assert response.status_code == 200, response.text
    return dict(response.json()["data"])


def _reconcile(transaction_id: str) -> str:
    async def run() -> str:
        async with AsyncSessionLocal() as db:
            tx = await CollectionService(db).reconcile(transaction_id=UUID(transaction_id))
            await db.commit()
            return tx.status

    return asyncio.run(run())


def _reconcilable_ids() -> set[str]:
    async def run() -> set[str]:
        async with AsyncSessionLocal() as db:
            rows = await CollectionService(db).list_reconcilable_collections()
            return {str(r.id) for r in rows}

    return asyncio.run(run())


def _row(ctx: SeededContext, transaction_id: str) -> dict[str, Any]:
    assert ctx._conn is not None
    with ctx._conn.cursor() as cur:
        cur.execute(
            "SELECT status, provider_reference, provider_status, provider_resultcode, "
            "provider_message, gateway_id, payment_provider FROM transactions WHERE id = %s",
            (transaction_id,),
        )
        row = cur.fetchone()
    assert row is not None
    keys = (
        "status",
        "provider_reference",
        "provider_status",
        "provider_resultcode",
        "provider_message",
        "gateway_id",
        "payment_provider",
    )
    return dict(zip(keys, row, strict=True))


def _money_untouched(ctx: SeededContext, tenant_id: UUID) -> None:
    """Tenant-gateway money is in the tenant's InfinityPay account: nothing
    may ever appear in Infinity Billing's own wallet or ledger."""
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


def _age(ctx: SeededContext, transaction_id: str, column: str, minutes: int) -> None:
    assert ctx._conn is not None
    with ctx._conn.cursor() as cur:
        cur.execute(
            f"UPDATE transactions SET {column} = now() - make_interval(mins => %s) "  # noqa: S608
            "WHERE id = %s",
            (minutes, transaction_id),
        )


def _signed_webhook(payload: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(payload).encode()
    signature = hmac.new(SIGNING.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"X-Infinity-Signature": signature, "X-Infinity-Delivery": "dlv_9"}


# ------------------------------------------------------------- initiation


def test_kill_switch_off_means_no_tenant_default_and_no_push(
    monkeypatch: pytest.MonkeyPatch, ipay: FakeInfinityPay
) -> None:
    monkeypatch.setattr(get_settings(), "tenant_gateway_collections_enabled", False)
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        response = client.post(
            GATEWAYS,
            headers=headers,
            json={
                "provider": "INFINITYPAY",
                "display_name": "Shop gateway",
                "environment": "sandbox",
                "credentials": {"secret_key": KEY},
            },
        )
        assert response.status_code == 201, response.text
        created = response.json()["data"]
        client.post(f"{GATEWAYS}/{created['id']}/verify", headers=headers)
        refused = client.put(
            f"{GATEWAYS}/default",
            headers=headers,
            json={"collection_gateway": "tenant_gateway", "gateway_id": created["id"]},
        )
    assert refused.status_code == 422
    assert ipay.pushes == []


def test_a_collection_is_pushed_once_with_a_stable_idempotency_key(
    ipay: FakeInfinityPay,
) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        gateway = _connect_default(headers)
        tx = _collect(headers)
        row = _row(ctx, tx["id"])
        _money_untouched(ctx, tenant_id)

    assert tx["status"] == "STK_SENT"
    assert tx["payment_provider"] == "INFINITYPAY"
    assert tx["gateway_id"] == gateway["id"]
    assert tx["provider_reference"] == "col_1"
    assert row["status"] == "STK_SENT"
    (push,) = ipay.pushes
    assert push.url.host == "api.infinitypay.me"
    assert push.headers["authorization"] == f"Bearer {KEY}"
    assert push.headers["idempotency-key"] == tx["reference"]
    assert json.loads(push.content) == {
        "amount": "1000.00",
        "currency": "TZS",
        "phone": "+255712345678",
        "reference": tx["reference"],
    }


def test_a_refused_push_is_failed_with_a_safe_message(ipay: FakeInfinityPay) -> None:
    ipay.push = (401, {"detail": "Invalid or revoked API key"})
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        _connect_default(headers)
        tx = _collect(headers)
        _money_untouched(ctx, tenant_id)
    assert tx["status"] == "FAILED"
    assert "secret key" in tx["provider_message"]
    assert KEY not in json.dumps(tx)


def test_staff_who_cannot_collect_are_refused(ipay: FakeInfinityPay) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        _connect_default(headers)
        tech = auth_header(
            user_id=ctx.new_user(role_code="NETWORK_TECHNICIAN", tenant_id=tenant_id)
        )
        response = client.post(COLLECTIONS, headers=tech, json={"amount": "500", "phone": PHONE})
    assert response.status_code == 403
    assert ipay.pushes == []


# ------------------------------------------------------- status changes


def test_only_an_authenticated_lookup_completes_a_payment(ipay: FakeInfinityPay) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        gateway = _connect_default(headers)
        tx = _collect(headers)
        path = (
            str(gateway["webhook_url"])
            .split("api.example.test", 1)[1]
            .replace("/payment-gateways/infinitypay/", "/payment-gateways/infinitypay/")
        )
        # Re-read: the connect response predates nothing, but be explicit.
        overview = client.get(GATEWAYS, headers=headers).json()["data"]
        path = overview["gateways"][0]["webhook_url"].split("api.example.test", 1)[1]

        # A correctly signed webhook CLAIMING success, while InfinityPay
        # itself still says processing: nothing completes.
        ipay.collections["col_1"] = {"status": "processing", "amount": "1000.00", "currency": "TZS"}
        raw, signed = _signed_webhook(
            {"event": "collection.success", "collection_id": "col_1", "status": "successful"}
        )
        assert client.post(path, content=raw, headers=signed).status_code == 200
        assert _row(ctx, tx["id"])["status"] == "PENDING"

        # InfinityPay now says successful: the next signal completes it.
        ipay.collections["col_1"]["status"] = "successful"
        raw, signed = _signed_webhook({"collection_id": "col_1", "status": "successful"})
        signed["X-Infinity-Delivery"] = "dlv_10"
        assert client.post(path, content=raw, headers=signed).status_code == 200
        row = _row(ctx, tx["id"])
        _money_untouched(ctx, tenant_id)

    assert row["status"] == "COMPLETED"
    assert row["provider_status"] == "successful"


def test_forged_webhooks_change_nothing(ipay: FakeInfinityPay) -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        _connect_default(headers)
        tx = _collect(headers)
        path = (
            client.get(GATEWAYS, headers=headers)
            .json()["data"]["gateways"][0]["webhook_url"]
            .split("api.example.test", 1)[1]
        )
        ipay.collections["col_1"] = {"status": "successful", "amount": "1000.00", "currency": "TZS"}
        raw = json.dumps({"collection_id": "col_1", "status": "successful"}).encode()
        forged = client.post(path, content=raw, headers={"X-Infinity-Signature": "0" * 64})
        status = _row(ctx, tx["id"])["status"]
    assert forged.status_code == 401
    assert status == "STK_SENT"
    assert not [r for r in ipay.requests if r.url.path == "/v1/collections/col_1"]


def test_the_sweep_resolves_and_checks_the_amount(ipay: FakeInfinityPay) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        _connect_default(headers)
        good = _collect(headers)
        ipay.push = (
            202,
            {"success": True, "data": {"collection_id": "col_2", "status": "processing"}},
        )
        bad = _collect(headers)
        assert {good["id"], bad["id"]} <= _reconcilable_ids()

        ipay.collections["col_1"] = {"status": "successful", "amount": "1000.00", "currency": "TZS"}
        # Same id, different amount: never believed.
        ipay.collections["col_2"] = {"status": "successful", "amount": "10.00", "currency": "TZS"}
        assert _reconcile(good["id"]) == "COMPLETED"
        assert _reconcile(bad["id"]) == "REQUIRES_REVIEW"
        assert good["id"] not in _reconcilable_ids()
        _money_untouched(ctx, tenant_id)


def test_failure_is_recorded_with_the_providers_reason(ipay: FakeInfinityPay) -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        _connect_default(headers)
        tx = _collect(headers)
        ipay.collections["col_1"] = {
            "status": "failed",
            "amount": "1000.00",
            "currency": "TZS",
            "failure_reason_code": "user_cancelled",
            "failure_reason_message": "The customer cancelled the payment.",
        }
        assert _reconcile(tx["id"]) == "FAILED"
        row = _row(ctx, tx["id"])
    assert row["provider_resultcode"] == "user_cancelled"
    assert row["provider_message"] == "The customer cancelled the payment."


def test_an_expired_push_may_still_succeed_within_24_hours(ipay: FakeInfinityPay) -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        _connect_default(headers)
        tx = _collect(headers)
        ipay.collections["col_1"] = {
            "status": "failed",
            "amount": "1000.00",
            "currency": "TZS",
            "failure_reason_code": "expired",
        }
        assert _reconcile(tx["id"]) == "FAILED"
        # Still watched: InfinityPay keeps asking for 24h after expiry.
        assert tx["id"] in _reconcilable_ids()
        ipay.collections["col_1"]["status"] = "successful"
        assert _reconcile(tx["id"]) == "COMPLETED"


def test_success_after_a_final_non_expired_failure_needs_a_person(
    ipay: FakeInfinityPay,
) -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        _connect_default(headers)
        tx = _collect(headers)
        ipay.collections["col_1"] = {
            "status": "failed",
            "amount": "1000.00",
            "currency": "TZS",
            "failure_reason_code": "user_cancelled",
        }
        assert _reconcile(tx["id"]) == "FAILED"
        assert tx["id"] not in _reconcilable_ids()
        ipay.collections["col_1"]["status"] = "successful"
        assert _reconcile(tx["id"]) == "REQUIRES_REVIEW"


def test_a_reversal_needs_a_person(ipay: FakeInfinityPay) -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        _connect_default(headers)
        tx = _collect(headers)
        ipay.collections["col_1"] = {"status": "successful", "amount": "1000.00", "currency": "TZS"}
        assert _reconcile(tx["id"]) == "COMPLETED"
        ipay.collections["col_1"]["status"] = "reversed"
        assert _reconcile(tx["id"]) == "REQUIRES_REVIEW"


def test_an_unknown_status_never_completes_anything(ipay: FakeInfinityPay) -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        _connect_default(headers)
        tx = _collect(headers)
        ipay.collections["col_1"] = {"status": "settling_maybe", "amount": "1000.00"}
        assert _reconcile(tx["id"]) == "STK_SENT"
        assert _row(ctx, tx["id"])["provider_status"] == "settling_maybe"


def test_an_open_payment_long_past_expiry_needs_a_person(ipay: FakeInfinityPay) -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        _connect_default(headers)
        tx = _collect(headers)
        _age(ctx, tx["id"], "created_at", 180)
        ipay.collections["col_1"] = {"status": "processing", "amount": "1000.00", "currency": "TZS"}
        assert _reconcile(tx["id"]) == "REQUIRES_REVIEW"


# ------------------------------------------- unanswered sends (no fallback)


def test_an_unanswered_push_is_replayed_with_the_same_key_and_body(
    ipay: FakeInfinityPay,
) -> None:
    ipay.push = httpx.ReadTimeout("slow")
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        _connect_default(headers)
        tx = _collect(headers)
        assert tx["status"] == "AMBIGUOUS"
        assert tx["provider_reference"] is None

        ipay.push = (
            202,
            {"success": True, "data": {"collection_id": "col_1", "status": "processing"}},
        )
        assert _reconcile(tx["id"]) == "STK_SENT"
        first, replay = ipay.pushes
        _money_untouched(ctx, tenant_id)

    assert first.headers["idempotency-key"] == replay.headers["idempotency-key"] == tx["reference"]
    assert first.content == replay.content  # byte-identical: InfinityPay replays, no 2nd prompt


def test_a_send_still_in_flight_is_not_replayed_by_the_sweep(
    ipay: FakeInfinityPay,
) -> None:
    """A CREATED row with no provider answer yet may belong to a request that
    is sending it right now: the sweep must leave it alone for a minute."""
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        gateway = _connect_default(headers)
        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO transactions (tenant_id, reference, amount, currency, status, "
                "transaction_type, payment_provider, gateway_id, payer_phone) VALUES "
                "(%s, 'ib-inflight', 1000, 'TZS', 'CREATED', 'COLLECTION', 'INFINITYPAY', %s, "
                "'255712345678') RETURNING id",
                (str(tenant_id), gateway["id"]),
            )
            row = cur.fetchone()
        assert row is not None
        tx_id = str(row[0])
        assert _reconcile(tx_id) == "CREATED"
        assert ipay.pushes == []
        # Once the grace period is over, an unanswered send is replayed.
        _age(ctx, tx_id, "created_at", 2)
        assert _reconcile(tx_id) == "STK_SENT"
        assert len(ipay.pushes) == 1


def test_an_unanswered_push_is_never_replayed_late(ipay: FakeInfinityPay) -> None:
    ipay.push = httpx.ConnectError("down")
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        _connect_default(headers)
        tx = _collect(headers)
        _age(ctx, tx["id"], "created_at", 15)
        assert _reconcile(tx["id"]) == "REQUIRES_REVIEW"
    assert len(ipay.pushes) == 1


def test_a_provider_error_never_falls_back_to_infinity_billing(ipay: FakeInfinityPay) -> None:
    ipay.push = (503, {"detail": "unavailable"})
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        _connect_default(headers)
        tx = _collect(headers)
        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute(
                "SELECT payment_provider, count(*) FROM transactions WHERE tenant_id = %s "
                "GROUP BY payment_provider",
                (tenant_id,),
            )
            providers = dict(cur.fetchall())
    # The no_selcom fixture would have failed the test on any Selcom contact.
    assert tx["status"] == "AMBIGUOUS"
    assert providers == {"INFINITYPAY": 1}


# --------------------------------------------------- isolation & lifecycle


def test_a_webhook_never_touches_another_tenants_payment(ipay: FakeInfinityPay) -> None:
    with SeededContext() as ctx_a, SeededContext() as ctx_b:
        _, headers_a = _tenant(ctx_a)
        _, headers_b = _tenant(ctx_b)
        _connect_default(headers_a)
        _connect_default(headers_b)
        tx_b = _collect(headers_b)  # InfinityPay's id for B's payment is col_1
        path_a = (
            client.get(GATEWAYS, headers=headers_a)
            .json()["data"]["gateways"][0]["webhook_url"]
            .split("api.example.test", 1)[1]
        )
        ipay.collections["col_1"] = {"status": "successful", "amount": "1000.00", "currency": "TZS"}
        raw, signed = _signed_webhook({"collection_id": "col_1", "status": "successful"})
        client.post(path_a, content=raw, headers=signed)
        status_b = _row(ctx_b, tx_b["id"])["status"]
    assert status_b == "STK_SENT"


def test_a_gateway_with_open_payments_cannot_be_disconnected(ipay: FakeInfinityPay) -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        gateway = _connect_default(headers)
        tx = _collect(headers)
        client.put(
            f"{GATEWAYS}/default", headers=headers, json={"collection_gateway": "infinity_billing"}
        )
        blocked = client.delete(f"{GATEWAYS}/{gateway['id']}", headers=headers)
        ipay.collections["col_1"] = {"status": "successful", "amount": "1000.00", "currency": "TZS"}
        _reconcile(tx["id"])
        allowed = client.delete(f"{GATEWAYS}/{gateway['id']}", headers=headers)
        row = _row(ctx, tx["id"])
    assert blocked.status_code == 422
    assert allowed.status_code == 200
    # The payment record survives the disconnect.
    assert row["status"] == "COMPLETED" and row["gateway_id"] is None


def test_the_collections_list_shows_the_provider(ipay: FakeInfinityPay) -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        _connect_default(headers)
        _collect(headers)
        listed = client.get(COLLECTIONS, headers=headers).json()["data"]
    assert [(r["payment_provider"], r["status"]) for r in listed] == [("INFINITYPAY", "STK_SENT")]
    assert "0712345678" not in json.dumps(listed) and "255712345678" not in json.dumps(listed)
