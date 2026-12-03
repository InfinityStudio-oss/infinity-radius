"""Hotspot (captive portal) purchases paid through the tenant's own
InfinityPay account, end to end: session → package → push → authenticated
lookup → access activated → credentials on the waiting screen.

Uses the shared fake InfinityPay (tests/infinitypay_helpers.py), which
records every request and fails the test on any Selcom contact. RADIUS
provisioning runs for real against the local test RADIUS database, exactly
as in tests/test_captive_portal_payments.py.
"""

import asyncio
import json
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.transaction_token import resolve_transaction_token
from app.main import app
from app.services.captive_activation import run_activation
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext
from tests.infinitypay_helpers import FakeInfinityPay
from tests.test_captive_portal_payments import (
    _TEST_INTENT_KEY,
    _cleanup_radius,
    _create_router_and_package,
    _open_session,
    _radius_dsn,
)
from tests.test_tenant_gateway_collections import (
    _connect_default,
    _money_untouched,
    _reconcile,
)

client = TestClient(app)
INITIATE = "/api/v1/public/captive-portal/payments/initiate"
STATUS = "/api/v1/public/captive-portal/payments/status"


@pytest.fixture(autouse=True)
def _intent_key(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Runs before `ipay` (autouse first), so the settings object `ipay`
    patches is the one this module's requests actually read."""
    monkeypatch.setenv("CAPTIVE_INTENT_TOKEN_SIGNING_KEY", _TEST_INTENT_KEY)
    get_settings.cache_clear()
    import app.core.captive_intent_token as m

    m._fernet.cache_clear()
    yield
    get_settings.cache_clear()
    m._fernet.cache_clear()


def _shop(ctx: SeededContext) -> tuple[UUID, dict[str, str], str, str]:
    """A tenant with a router, a package priced 1500 TZS and InfinityPay as
    its default gateway; returns (tenant_id, headers, package_id, intent)."""
    tenant_id = ctx.new_tenant()
    headers = auth_header(user_id=ctx.new_user(role_code="TENANT_ADMIN", tenant_id=tenant_id))
    router_id, package_id = _create_router_and_package(headers)
    _connect_default(headers)
    router_token = client.get(
        f"/api/v1/routers/{router_id}/provisioning/public-token", headers=headers
    ).json()["data"]["router_token"]
    return tenant_id, headers, package_id, _open_session(router_token)


def _buy(intent: str, package_id: str, phone: str) -> dict[str, Any]:
    response = client.post(
        INITIATE, json={"intent_token": intent, "package_id": package_id, "phone": phone}
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def _tx(ctx: SeededContext, tenant_id: UUID) -> dict[str, Any]:
    assert ctx._conn is not None
    with ctx._conn.cursor() as cur:
        cur.execute(
            "SELECT id, transaction_type, payment_provider, gateway_id, subscription_id, "
            "package_id, captive_session_id, status, activation_status, amount "
            "FROM transactions WHERE tenant_id = %s",
            (tenant_id,),
        )
        rows = cur.fetchall()
    assert len(rows) == 1, rows
    keys = (
        "id",
        "transaction_type",
        "payment_provider",
        "gateway_id",
        "subscription_id",
        "package_id",
        "captive_session_id",
        "status",
        "activation_status",
        "amount",
    )
    return dict(zip(keys, rows[0], strict=True))


def test_a_hotspot_purchase_is_pushed_through_the_tenants_infinitypay(
    ipay: FakeInfinityPay,
) -> None:
    with SeededContext() as ctx:
        tenant_id, _, package_id, intent = _shop(ctx)
        result = _buy(intent, package_id, "0755900101")
        tx = _tx(ctx, tenant_id)
        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute(
                "SELECT consumed_at IS NOT NULL FROM captive_sessions WHERE id = %s",
                (tx["captive_session_id"],),
            )
            consumed = cur.fetchone()

    assert result["status"] == "pending"
    assert tx["transaction_type"] == "CAPTIVE_PORTAL"
    assert tx["payment_provider"] == "INFINITYPAY"
    assert tx["gateway_id"] is not None and tx["subscription_id"] is not None
    assert tx["status"] == "STK_SENT"
    assert consumed == (True,)
    (push,) = ipay.pushes
    body = json.loads(push.content)
    # The price comes from the package row, never the browser.
    assert body["amount"] == "1500.00"
    assert body["phone"] == "+255755900101"


def test_paid_purchase_is_activated_and_credentials_shown_without_touching_the_wallet(
    ipay: FakeInfinityPay,
) -> None:
    with SeededContext() as ctx:
        tenant_id, _, package_id, intent = _shop(ctx)
        result = _buy(intent, package_id, "0755900102")
        token = result["transaction_token"]
        tx_id = resolve_transaction_token(token)
        assert tx_id is not None
        try:
            ipay.collections["col_1"] = {
                "status": "successful",
                "amount": "1500.00",
                "currency": "TZS",
            }
            assert _reconcile(str(tx_id)) == "COMPLETED"
            # Paid, access queued for the provider-agnostic activation sweep.
            assert _tx(ctx, tenant_id)["activation_status"] == "PENDING"
            waiting = client.get(STATUS, params={"token": token}).json()
            assert waiting["status"] == "completed"
            assert waiting.get("login_password") is None

            asyncio.run(run_activation(transaction_id=tx_id))
            done = client.get(STATUS, params={"token": token}).json()
            assert done["status"] == "completed"
            assert done["login_username"] == "255755900102"
            assert done["login_password"]

            conn = psycopg.connect(_radius_dsn())
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT value FROM radcheck WHERE username = %s "
                    "AND attribute = 'Cleartext-Password'",
                    ("255755900102",),
                )
                stored = cur.fetchone()
            conn.close()
            assert stored == (done["login_password"],)
            # The money is in the tenant's InfinityPay account, not ours.
            _money_untouched(ctx, tenant_id)
        finally:
            _cleanup_radius(username="255755900102", package_id=package_id)


def test_a_double_tap_reuses_the_attempt_and_sends_no_second_prompt(
    ipay: FakeInfinityPay,
) -> None:
    with SeededContext() as ctx:
        _, _, package_id, intent = _shop(ctx)
        first = client.post(
            INITIATE,
            json={"intent_token": intent, "package_id": package_id, "phone": "0755900103"},
        )
        second = client.post(
            INITIATE,
            json={"intent_token": intent, "package_id": package_id, "phone": "0755900103"},
        )
    assert first.json()["status"] == "pending"
    # The session is single-use: a replay is refused outright and can't open
    # a second attempt.
    assert second.status_code == 422
    assert len(ipay.pushes) == 1


def test_an_unanswered_push_tells_the_customer_not_to_pay_again(
    ipay: FakeInfinityPay,
) -> None:
    ipay.push = httpx.ReadTimeout("slow")
    with SeededContext() as ctx:
        tenant_id, _, package_id, intent = _shop(ctx)
        result = _buy(intent, package_id, "0755900104")
        waiting = client.get(STATUS, params={"token": result["transaction_token"]}).json()
        _money_untouched(ctx, tenant_id)
    assert result["status"] == "pending"
    assert "do NOT start another payment" in result["message"]
    assert waiting["status"] == "pending" and waiting["under_review"] is True


def test_a_refused_push_is_reported_as_failed(ipay: FakeInfinityPay) -> None:
    ipay.push = (403, {"detail": "not approved"})
    with SeededContext() as ctx:
        tenant_id, _, package_id, intent = _shop(ctx)
        result = _buy(intent, package_id, "0755900105")
        tx = _tx(ctx, tenant_id)
    assert result["status"] == "failed"
    assert tx["status"] == "FAILED" and tx["activation_status"] is None


@pytest.mark.parametrize("which_off", ["tenant_switch", "both"])
def test_switches_off_means_unavailable_with_no_side_effects(
    monkeypatch: pytest.MonkeyPatch, ipay: FakeInfinityPay, which_off: str
) -> None:
    """InfinityPay is the default but can't collect (tenant switch off):
    refused, never re-routed to Selcom — even though Selcom is open."""
    with SeededContext() as ctx:
        tenant_id, _, package_id, intent = _shop(ctx)
        settings = get_settings()
        monkeypatch.setattr(settings, "tenant_gateway_collections_enabled", False)
        if which_off == "both":
            monkeypatch.setattr(settings, "selcom_collection_enabled", False)
        result = _buy(intent, package_id, "0755900106")
        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM transactions WHERE tenant_id = %s", (tenant_id,))
            transactions = cur.fetchone()
            cur.execute("SELECT count(*) FROM subscriptions WHERE tenant_id = %s", (tenant_id,))
            subscriptions = cur.fetchone()
    assert result["status"] == "unavailable"
    assert transactions == (0,) and subscriptions == (0,)
    assert ipay.pushes == []


def test_infinity_billing_tenants_are_unaffected_when_only_the_tenant_switch_is_on(
    monkeypatch: pytest.MonkeyPatch, ipay: FakeInfinityPay
) -> None:
    """A tenant on the Infinity Billing Gateway, with Selcom closed and only
    the tenant-gateway switch on: still unavailable — the tenant switch is
    never a way around Selcom's kill switches."""
    monkeypatch.setattr(get_settings(), "selcom_collection_enabled", False)
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        headers = auth_header(user_id=ctx.new_user(role_code="TENANT_ADMIN", tenant_id=tenant_id))
        router_id, package_id = _create_router_and_package(headers)
        router_token = client.get(
            f"/api/v1/routers/{router_id}/provisioning/public-token", headers=headers
        ).json()["data"]["router_token"]
        result = _buy(_open_session(router_token), package_id, "0755900107")
    assert result["status"] == "unavailable"
    assert ipay.pushes == []
