"""Payments through a tenant's own Snippe account, end to end: customer
details collected (never invented), stored on the attempt, sent identically
on every replay, confirmed only by an authenticated lookup, and never
credited to the Infinity Billing wallet.

A scripted fake Snippe answers every call; nothing reaches the real API.
"""

import hashlib
import hmac
import json
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app
from app.payment_gateways.adapters.snippe import SnippeAdapter
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext
from tests.test_captive_portal_payments import (
    _TEST_INTENT_KEY,
    _create_router_and_package,
    _open_session,
)
from tests.test_tenant_gateway_collections import _money_untouched, _reconcile

client = TestClient(app)
GATEWAYS = "/api/v1/payment-gateways"
COLLECTIONS = "/api/v1/collections"
INITIATE = "/api/v1/public/captive-portal/payments/initiate"
KEY = "snp_FAKE_FIXTURE_ONLY_0002"
SIGNING = "snippe_whsec_FAKE_FIXTURE_ONLY_2"
PHONE = "0712345678"
DETAILS = {
    "customer_first_name": "Asha",
    "customer_last_name": "Juma",
    "customer_email": "asha@example.test",
}


@dataclass
class FakeSnippe:
    create: tuple[int, dict[str, Any]] | Exception = (
        201,
        {"status": "success", "data": {"reference": "pi_fake_1", "status": "pending"}},
    )
    payments: dict[str, dict[str, Any]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/v1/payments/balance":
            return httpx.Response(
                200, json={"data": {"available": {"currency": "TZS", "value": 0}}}
            )
        if request.method == "POST" and path == "/v1/payments":
            if isinstance(self.create, Exception):
                raise self.create
            code, body = self.create
            return httpx.Response(code, json=body)
        if request.method == "GET" and path.startswith("/v1/payments/"):
            data = self.payments.get(path.rsplit("/", 1)[1])
            if data is None:
                return httpx.Response(404, json={"error": "not_found"})
            return httpx.Response(200, json={"data": data})
        return httpx.Response(500)

    @property
    def creates(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == "POST"]


@pytest.fixture
def snippe(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeSnippe]:
    monkeypatch.setenv("CAPTIVE_INTENT_TOKEN_SIGNING_KEY", _TEST_INTENT_KEY)
    get_settings.cache_clear()
    import app.core.captive_intent_token as m

    m._fernet.cache_clear()
    fake = FakeSnippe()
    monkeypatch.setattr(SnippeAdapter, "transport", httpx.MockTransport(fake.handler))
    settings = get_settings()
    monkeypatch.setattr(
        settings, "payment_credentials_encryption_key", Fernet.generate_key().decode()
    )
    monkeypatch.setattr(settings, "public_api_domain", "api.example.test")
    monkeypatch.setattr(settings, "tenant_gateway_collections_enabled", True)
    monkeypatch.setattr(settings, "selcom_collection_enabled", True)
    monkeypatch.setattr(settings, "selcom_collection_production_enabled", True)

    def no_selcom(*args: object, **kwargs: object) -> None:  # pragma: no cover
        raise AssertionError("Selcom must never be contacted on the tenant-gateway route")

    monkeypatch.setattr("app.services.selcom_payment_provider.SelcomCollectionClient", no_selcom)
    yield fake
    get_settings.cache_clear()
    m._fernet.cache_clear()


def _tenant(ctx: SeededContext) -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant(name="Snippe Shop")
    return tenant_id, auth_header(
        user_id=ctx.new_user(role_code="TENANT_ADMIN", tenant_id=tenant_id)
    )


def _connect_default(headers: dict[str, str]) -> dict[str, Any]:
    created = client.post(
        GATEWAYS,
        headers=headers,
        json={
            "provider": "SNIPPE",
            "display_name": "Shop Snippe",
            "environment": "production",
            "credentials": {"api_key": KEY, "webhook_signing_key": SIGNING},
        },
    )
    assert created.status_code == 201, created.text
    gateway = created.json()["data"]
    assert gateway["requires_customer_details"] is True
    verified = client.post(f"{GATEWAYS}/{gateway['id']}/verify", headers=headers)
    assert verified.json()["data"]["outcome"] == "connected"
    assert verified.json()["data"]["gateway"]["can_collect"] is True
    chosen = client.put(
        f"{GATEWAYS}/default",
        headers=headers,
        json={"collection_gateway": "tenant_gateway", "gateway_id": gateway["id"]},
    )
    assert chosen.status_code == 200, chosen.text
    return dict(gateway)


def _rows(ctx: SeededContext, tenant_id: UUID) -> list[dict[str, Any]]:
    assert ctx._conn is not None
    with ctx._conn.cursor() as cur:
        cur.execute(
            "SELECT id, reference, status, payment_provider, provider_reference, "
            "payer_first_name, payer_last_name, payer_email, transaction_type "
            "FROM transactions WHERE tenant_id = %s",
            (tenant_id,),
        )
        rows = cur.fetchall()
    keys = (
        "id",
        "reference",
        "status",
        "payment_provider",
        "provider_reference",
        "first",
        "last",
        "email",
        "type",
    )
    return [dict(zip(keys, row, strict=True)) for row in rows]


def _audit(ctx: SeededContext, tenant_id: UUID) -> str:
    assert ctx._conn is not None
    with ctx._conn.cursor() as cur:
        cur.execute(
            "SELECT coalesce(string_agg(metadata::text, ' '), '') FROM audit_logs "
            "WHERE tenant_id = %s",
            (tenant_id,),
        )
        row = cur.fetchone()
    return str(row[0]) if row else ""


def _customer(
    ctx: SeededContext,
    tenant_id: UUID,
    *,
    phone: str = "255712345678",
    first: str | None = None,
    last: str | None = None,
    email: str | None = None,
) -> UUID:
    assert ctx._conn is not None
    customer_id = uuid.uuid4()
    with ctx._conn.cursor() as cur:
        cur.execute(
            "INSERT INTO customers (id, tenant_id, customer_number, first_name, last_name, "
            "phone, email) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (customer_id, tenant_id, f"C-{customer_id.hex[:8]}", first, last, phone, email),
        )
    return customer_id


def _customer_row(ctx: SeededContext, customer_id: UUID) -> tuple[Any, ...]:
    assert ctx._conn is not None
    with ctx._conn.cursor() as cur:
        cur.execute(
            "SELECT first_name, last_name, email FROM customers WHERE id = %s", (customer_id,)
        )
        row = cur.fetchone()
    assert row is not None
    return tuple(row)


# ---------------------------------------------------- staff collections


def test_the_form_is_told_to_ask_for_details_only_for_snippe(snippe: FakeSnippe) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        cashier = auth_header(user_id=ctx.new_user(role_code="CASHIER", tenant_id=tenant_id))
        before = client.get(f"{COLLECTIONS}/requirements", headers=cashier)
        assert before.status_code == 200, before.text
        assert before.json()["data"] == {"requires_customer_details": False}
        _connect_default(headers)
        after = client.get(f"{COLLECTIONS}/requirements", headers=cashier).json()["data"]
        assert after == {"requires_customer_details": True}


def test_a_collection_without_customer_details_is_refused_before_anything_exists(
    snippe: FakeSnippe,
) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        _connect_default(headers)
        response = client.post(
            COLLECTIONS, headers=headers, json={"amount": "1000.00", "phone": PHONE}
        )
        assert response.status_code == 422
        assert "first name, last name and email" in response.text
        partial = client.post(
            COLLECTIONS,
            headers=headers,
            json={"amount": "1000.00", "phone": PHONE, "customer_first_name": "Asha"},
        )
        assert partial.status_code == 422
        bad_email = client.post(
            COLLECTIONS,
            headers=headers,
            json={"amount": "1000.00", "phone": PHONE, **DETAILS, "customer_email": "nope"},
        )
        assert bad_email.status_code == 422
        assert _rows(ctx, tenant_id) == []
    assert snippe.creates == []


def test_a_collection_sends_the_collected_details_and_stores_them(snippe: FakeSnippe) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        gateway = _connect_default(headers)
        response = client.post(
            COLLECTIONS,
            headers=headers,
            json={"amount": "1000.00", "phone": PHONE, **DETAILS},
        )
        assert response.status_code == 200, response.text
        assert "asha@example.test" not in response.text  # not echoed in the read schema
        (row,) = _rows(ctx, tenant_id)
        audit = _audit(ctx, tenant_id)
        _money_untouched(ctx, tenant_id)

    assert row["status"] == "STK_SENT"
    assert row["payment_provider"] == "SNIPPE"
    assert row["provider_reference"] == "pi_fake_1"
    assert (row["first"], row["last"], row["email"]) == ("Asha", "Juma", "asha@example.test")
    assert "asha@example.test" not in audit and "Juma" not in audit
    (create,) = snippe.creates
    assert create.headers["idempotency-key"] == row["reference"]
    assert len(row["reference"]) <= 30
    body = json.loads(create.content)
    assert body["details"] == {"amount": 1000, "currency": "TZS"}
    assert body["phone_number"] == "255712345678"
    assert body["customer"] == {
        "firstname": "Asha",
        "lastname": "Juma",
        "email": "asha@example.test",
    }
    assert body["webhook_url"] == gateway["webhook_url"]


def test_the_customer_record_supplies_details_and_is_only_ever_filled_in(
    snippe: FakeSnippe,
) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        _connect_default(headers)
        known = _customer(
            ctx, tenant_id, first="Neema", last="Mushi", email="neema@example.test"
        )
        from_record = client.post(
            COLLECTIONS,
            headers=headers,
            json={"amount": "1000.00", "phone": PHONE, "customer_id": str(known)},
        )
        assert from_record.status_code == 200, from_record.text

        partial = _customer(ctx, tenant_id, phone="255712000001", first="Baraka")
        filled = client.post(
            COLLECTIONS,
            headers=headers,
            json={
                "amount": "1000.00",
                "phone": "0712000001",
                "customer_id": str(partial),
                "customer_first_name": "Someone Else",
                "customer_last_name": "Mrema",
                "customer_email": "baraka@example.test",
            },
        )
        assert filled.status_code == 200, filled.text
        partial_after = _customer_row(ctx, partial)
        known_after = _customer_row(ctx, known)

    first_body, second_body = (json.loads(r.content) for r in snippe.creates)
    assert first_body["customer"] == {
        "firstname": "Neema",
        "lastname": "Mushi",
        "email": "neema@example.test",
    }
    # Typed values are used for THIS payment...
    assert second_body["customer"]["firstname"] == "Someone Else"
    # ...but only fill the record's empty fields; the existing name stays.
    assert partial_after == ("Baraka", "Mrema", "baraka@example.test")
    assert known_after == ("Neema", "Mushi", "neema@example.test")


def test_an_unanswered_request_is_replayed_byte_for_byte(snippe: FakeSnippe) -> None:
    snippe.create = httpx.ReadTimeout("slow")
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        _connect_default(headers)
        response = client.post(
            COLLECTIONS, headers=headers, json={"amount": "1000.00", "phone": PHONE, **DETAILS}
        )
        assert response.status_code == 200, response.text
        (row,) = _rows(ctx, tenant_id)
        assert row["status"] == "AMBIGUOUS"

        snippe.create = (
            201,
            {"status": "success", "data": {"reference": "pi_fake_1", "status": "pending"}},
        )
        assert _reconcile(str(row["id"])) == "STK_SENT"

    first, replay = snippe.creates
    assert first.content == replay.content
    assert first.headers["idempotency-key"] == replay.headers["idempotency-key"]


def test_a_signed_webhook_triggers_a_lookup_and_money_stays_at_snippe(
    snippe: FakeSnippe,
) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        gateway = _connect_default(headers)
        client.post(
            COLLECTIONS, headers=headers, json={"amount": "1000.00", "phone": PHONE, **DETAILS}
        )
        # The webhook claims completion; only the lookup is believed.
        payload = {
            "id": "evt_snippe_1",
            "type": "payment.completed",
            "data": {"reference": "pi_fake_1", "status": "completed"},
        }
        raw = json.dumps(payload).encode()
        ts = str(int(time.time()))
        signature = hmac.new(SIGNING.encode(), ts.encode() + b"." + raw, hashlib.sha256)
        headers_wh = {"X-Webhook-Signature": signature.hexdigest(), "X-Webhook-Timestamp": ts}
        path = str(gateway["webhook_url"]).split("api.example.test", 1)[1]

        snippe.payments["pi_fake_1"] = {
            "status": "pending",
            "amount": {"value": 1000, "currency": "TZS"},
        }
        assert client.post(path, content=raw, headers=headers_wh).status_code == 200
        assert _rows(ctx, tenant_id)[0]["status"] == "PENDING"

        snippe.payments["pi_fake_1"]["status"] = "completed"
        payload["id"] = "evt_snippe_2"
        raw = json.dumps(payload).encode()
        signature = hmac.new(SIGNING.encode(), ts.encode() + b"." + raw, hashlib.sha256)
        headers_wh["X-Webhook-Signature"] = signature.hexdigest()
        assert client.post(path, content=raw, headers=headers_wh).status_code == 200
        assert _rows(ctx, tenant_id)[0]["status"] == "COMPLETED"
        _money_untouched(ctx, tenant_id)


def test_a_different_amount_from_snippe_needs_review(snippe: FakeSnippe) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        _connect_default(headers)
        client.post(
            COLLECTIONS, headers=headers, json={"amount": "1000.00", "phone": PHONE, **DETAILS}
        )
        (row,) = _rows(ctx, tenant_id)
        snippe.payments["pi_fake_1"] = {
            "status": "completed",
            "amount": {"value": 100, "currency": "TZS"},
        }
        assert _reconcile(str(row["id"])) == "REQUIRES_REVIEW"
        _money_untouched(ctx, tenant_id)


# --------------------------------------------------------- hotspot portal


def _portal(ctx: SeededContext) -> tuple[UUID, str, str, str]:
    tenant_id, headers = _tenant(ctx)
    router_id, package_id = _create_router_and_package(headers)
    _connect_default(headers)
    router_token = client.get(
        f"/api/v1/routers/{router_id}/provisioning/public-token", headers=headers
    ).json()["data"]["router_token"]
    return tenant_id, router_token, package_id, _open_session(router_token)


def test_the_portal_asks_for_details_and_a_purchase_without_them_creates_nothing(
    snippe: FakeSnippe,
) -> None:
    with SeededContext() as ctx:
        tenant_id, router_token, package_id, intent = _portal(ctx)
        config = client.get(
            "/api/v1/public/captive-portal/config", params={"router": router_token}
        ).json()
        assert config["payments_enabled"] is True
        assert config["requires_customer_details"] is True

        refused = client.post(
            INITIATE, json={"intent_token": intent, "package_id": package_id, "phone": PHONE}
        )
        assert refused.status_code == 422
        assert "first name, last name and email" in refused.text
        assert _rows(ctx, tenant_id) == []

        bought = client.post(
            INITIATE,
            json={
                "intent_token": intent,
                "package_id": package_id,
                "phone": PHONE,
                "first_name": "Asha",
                "last_name": "Juma",
                "email": "asha@example.test",
            },
        )
        assert bought.status_code == 201, bought.text
        assert bought.json()["status"] == "pending"
        (row,) = _rows(ctx, tenant_id)
        _money_untouched(ctx, tenant_id)

    assert row["type"] == "CAPTIVE_PORTAL"
    assert row["payment_provider"] == "SNIPPE"
    assert (row["first"], row["last"], row["email"]) == ("Asha", "Juma", "asha@example.test")
    (create,) = snippe.creates
    assert json.loads(create.content)["details"] == {"amount": 1500, "currency": "TZS"}


def test_other_gateways_never_ask_for_or_store_customer_details(ipay: Any) -> None:
    from tests.test_tenant_gateway_collections import _connect_default as connect_infinitypay

    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        connect_infinitypay(headers)
        response = client.post(
            COLLECTIONS, headers=headers, json={"amount": "1000.00", "phone": PHONE, **DETAILS}
        )
        assert response.status_code == 200, response.text
        (row,) = _rows(ctx, tenant_id)
    assert row["payment_provider"] == "INFINITYPAY"
    assert (row["first"], row["last"], row["email"]) == (None, None, None)
