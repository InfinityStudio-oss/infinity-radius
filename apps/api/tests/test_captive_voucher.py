"""Public captive-portal voucher redemption: activation, no reuse, no
cross-tenant use, brute-force limits, and honest activation states.

RADIUS provisioning is replaced by a recorder here (it is exercised for
real in tests/test_captive_portal_payments.py); what these tests pin down
is when it is — and is not — called, and what the customer is told.
"""

import random
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

import app.services.captive_voucher as captive_voucher_module
from app.core.config import get_settings
from app.main import app
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext
from tests.test_captive_portal_payments import (
    _TEST_INTENT_KEY,
    _create_router_and_package,
    _open_session,
)

client = TestClient(app)
REDEEM = "/api/v1/public/captive-portal/vouchers/redeem"


@pytest.fixture(autouse=True)
def _intent_key(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("CAPTIVE_INTENT_TOKEN_SIGNING_KEY", _TEST_INTENT_KEY)
    get_settings.cache_clear()
    import app.core.captive_intent_token as m

    m._fernet.cache_clear()
    yield
    get_settings.cache_clear()
    m._fernet.cache_clear()


class _Provisioning:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail = False

    async def __call__(self, **kwargs: Any) -> str:
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("radius down")
        return "direct_database"


@pytest.fixture
def radius(monkeypatch: pytest.MonkeyPatch) -> _Provisioning:
    recorder = _Provisioning()
    monkeypatch.setattr(captive_voucher_module, "provision_access", recorder)
    return recorder


def _phone() -> str:
    """A fresh number per test, so the per-phone budget never leaks between tests."""
    return f"07{random.randint(10_000_000, 99_999_999)}"


def _shop(ctx: SeededContext, *, activation_type: str = "immediate") -> dict[str, Any]:
    tenant_id = ctx.new_tenant()
    headers = auth_header(user_id=ctx.new_user(role_code="TENANT_ADMIN", tenant_id=tenant_id))
    router_id, package_id = _create_router_and_package(headers)
    if activation_type != "immediate":
        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute(
                "UPDATE packages SET activation_type = %s WHERE id = %s",
                (activation_type, package_id),
            )
    batch = client.post(
        "/api/v1/vouchers/batches",
        headers=headers,
        json={"package_id": package_id, "quantity": 2},
    )
    assert batch.status_code == 201, batch.text
    assert ctx._conn is not None
    with ctx._conn.cursor() as cur:
        cur.execute(
            "SELECT code FROM offline_vouchers WHERE tenant_id = %s ORDER BY code", (tenant_id,)
        )
        codes = [row[0] for row in cur.fetchall()]
    token = client.get(
        f"/api/v1/routers/{router_id}/provisioning/public-token", headers=headers
    ).json()["data"]["router_token"]
    return {
        "tenant_id": tenant_id,
        "headers": headers,
        "package_id": package_id,
        "codes": codes,
        "token": token,
    }


def _redeem(token: str, code: str, phone: str) -> dict[str, Any]:
    response = client.post(
        REDEEM, json={"intent_token": _open_session(token), "code": code, "phone": phone}
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


def _voucher(ctx: SeededContext, code: str) -> tuple[str, UUID | None]:
    assert ctx._conn is not None
    with ctx._conn.cursor() as cur:
        cur.execute(
            "SELECT status, redeemed_subscription_id FROM offline_vouchers WHERE code = %s",
            (code,),
        )
        row = cur.fetchone()
    assert row is not None
    return row[0], row[1]


def test_a_valid_voucher_activates_access_and_returns_credentials(radius: _Provisioning) -> None:
    with SeededContext() as ctx:
        shop = _shop(ctx)
        code = shop["codes"][0]
        # Customers type codes loosely: lower case, spaces and dashes.
        typed = f" {code[:4].lower()}-{code[4:]} "
        result = _redeem(shop["token"], typed, "0754 123 456")

        assert result["status"] == "active"
        assert result["login_username"] == "255754123456"
        assert result["login_password"]
        assert result["package_name"] == "Daily 1GB"
        assert result["expires_at"] is not None
        assert len(radius.calls) == 1
        assert radius.calls[0]["customer_phone"] == "255754123456"

        status, subscription_id = _voucher(ctx, code)
        assert status == "USED" and subscription_id is not None
        with ctx._conn.cursor() as cur:  # type: ignore[union-attr]
            cur.execute(
                "SELECT status FROM subscriptions WHERE id = %s", (subscription_id,)
            )
            assert cur.fetchone()[0] == "ACTIVE"  # type: ignore[index]


def test_first_use_packages_start_when_redeemed_on_the_hotspot(radius: _Provisioning) -> None:
    with SeededContext() as ctx:
        shop = _shop(ctx, activation_type="first_use")
        result = _redeem(shop["token"], shop["codes"][0], _phone())
        assert result["status"] == "active"
        assert result["expires_at"] is not None


def test_a_used_voucher_cannot_be_redeemed_by_another_phone(radius: _Provisioning) -> None:
    with SeededContext() as ctx:
        shop = _shop(ctx)
        code = shop["codes"][0]
        assert _redeem(shop["token"], code, _phone())["status"] == "active"

        second = _redeem(shop["token"], code, _phone())
        assert second["status"] == "used"
        assert second.get("login_password") is None
        # Only the original redemption ever provisioned anything.
        assert len(radius.calls) == 1


def test_same_phone_gets_the_same_login_back_without_a_second_subscription(
    radius: _Provisioning,
) -> None:
    with SeededContext() as ctx:
        shop = _shop(ctx)
        code, phone = shop["codes"][0], _phone()
        first = _redeem(shop["token"], code, phone)
        again = _redeem(shop["token"], code, phone)
        assert again["status"] == "active"
        assert again["login_password"] == first["login_password"]
        with ctx._conn.cursor() as cur:  # type: ignore[union-attr]
            cur.execute(
                "SELECT count(*) FROM subscriptions WHERE tenant_id = %s", (shop["tenant_id"],)
            )
            assert cur.fetchone()[0] == 1  # type: ignore[index]


def test_another_tenants_voucher_is_just_an_invalid_code(radius: _Provisioning) -> None:
    with SeededContext() as ctx:
        mine = _shop(ctx)
        theirs = _shop(ctx)
        result = _redeem(mine["token"], theirs["codes"][0], _phone())
        assert result["status"] == "invalid"
        assert radius.calls == []
        assert _voucher(ctx, theirs["codes"][0])[0] == "UNUSED"


def test_unknown_code_is_rejected_and_audited_without_the_code(radius: _Provisioning) -> None:
    with SeededContext() as ctx:
        shop = _shop(ctx)
        result = _redeem(shop["token"], "ZZZZZZZZZZ", _phone())
        assert result["status"] == "invalid"
        with ctx._conn.cursor() as cur:  # type: ignore[union-attr]
            cur.execute(
                "SELECT metadata::text FROM audit_logs WHERE tenant_id = %s "
                "AND action = 'captive_portal.voucher_rejected'",
                (shop["tenant_id"],),
            )
            rows = cur.fetchall()
        assert len(rows) == 1 and "ZZZZZZZZZZ" not in rows[0][0]


def test_voucher_guessing_is_rate_limited_per_router(
    radius: _Provisioning, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CAPTIVE_VOUCHER_LIMIT_PER_ROUTER", "3")
    get_settings.cache_clear()
    with SeededContext() as ctx:
        shop = _shop(ctx)
        outcomes = [
            _redeem(shop["token"], f"GUESS{n:05d}", _phone())["status"] for n in range(4)
        ]
        assert outcomes == ["invalid", "invalid", "invalid", "rate_limited"]
        # Even the right code is refused once the router's budget is spent.
        assert _redeem(shop["token"], shop["codes"][0], _phone())["status"] == "rate_limited"
        assert _voucher(ctx, shop["codes"][0])[0] == "UNUSED"


def test_provisioning_failure_is_reported_honestly_and_retryable(
    radius: _Provisioning,
) -> None:
    with SeededContext() as ctx:
        shop = _shop(ctx)
        code, phone = shop["codes"][0], _phone()
        radius.fail = True
        failed = _redeem(shop["token"], code, phone)
        assert failed["status"] == "activation_failed"
        assert failed.get("login_password") is None
        # The redemption itself stands: no second voucher is needed.
        assert _voucher(ctx, code)[0] == "USED"

        radius.fail = False
        retried = _redeem(shop["token"], code, phone)
        assert retried["status"] == "active"
        assert retried["login_password"]


def test_expired_or_forged_sessions_are_refused(radius: _Provisioning) -> None:
    with SeededContext() as ctx:
        shop = _shop(ctx)
        response = client.post(
            REDEEM,
            json={"intent_token": "forged", "code": shop["codes"][0], "phone": _phone()},
        )
        assert response.json()["status"] == "session_expired"
        assert radius.calls == []


def test_invalid_phone_is_rejected_server_side(radius: _Provisioning) -> None:
    with SeededContext() as ctx:
        shop = _shop(ctx)
        response = client.post(
            REDEEM,
            json={
                "intent_token": _open_session(shop["token"]),
                "code": shop["codes"][0],
                "phone": "0812345678",
            },
        )
        assert response.status_code == 422
        assert _voucher(ctx, shop["codes"][0])[0] == "UNUSED"
