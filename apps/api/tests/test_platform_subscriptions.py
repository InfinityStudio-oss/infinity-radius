"""Infinity Billing platform subscriptions (app/services/platform_subscriptions.py).

Selcom is ALWAYS mocked: no test here can send a real STK push. The
SelcomCollectionClient methods are replaced with fakes that record calls.
"""

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.enums import CollectionStatus
from app.db.session import AsyncSessionLocal
from app.integrations.selcom_collection.client import SelcomCollectionClient
from app.integrations.selcom_collection.errors import SelcomCollectionAPIError
from app.integrations.selcom_collection.schemas import (
    CreateOrderData,
    CreateOrderMinimalResponse,
    OrderStatusResponse,
    WalletPaymentResponse,
)
from app.main import app
from app.models.platform_subscription import PlatformSubscription
from app.services import platform_sms
from app.services.platform_subscriptions import (
    PlatformSubscriptionService,
    SubscriptionStatus,
    add_months,
    evaluate,
    payment_state,
    plan_views,
)
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext, _connect

client = TestClient(app)
BASE = "/api/v1/platform-subscription"
ADMIN = "/api/v1/super-admin/platform-subscriptions"


# ------------------------------------------------------------------ harness


@dataclass
class SelcomFake:
    created: list[dict[str, Any]] = field(default_factory=list)
    pushes: list[dict[str, Any]] = field(default_factory=list)
    status: str = "PENDING"
    amount_override: Decimal | None = None


@pytest.fixture
def selcom(monkeypatch: pytest.MonkeyPatch) -> Iterator[SelcomFake]:
    fake = SelcomFake()
    monkeypatch.setenv("SELCOM_COLLECTION_BASE_URL", "https://apigwtest.selcommobile.com")
    monkeypatch.setenv("SELCOM_COLLECTION_API_KEY", "test-collection-key-never-real")
    monkeypatch.setenv("SELCOM_COLLECTION_API_SECRET", "test-collection-secret-never-real")
    monkeypatch.setenv("SELCOM_COLLECTION_DIGEST_METHOD", "HS256")
    monkeypatch.setenv("SELCOM_COLLECTION_VENDOR", "TEST-VENDOR")
    monkeypatch.setenv("SELCOM_COLLECTION_ENABLED", "true")
    monkeypatch.setenv("SELCOM_COLLECTION_PRODUCTION_ENABLED", "true")
    monkeypatch.setenv("PLATFORM_SUBSCRIPTIONS_ENABLED", "true")
    get_settings.cache_clear()

    async def create_order(self: SelcomCollectionClient, **kw: Any) -> CreateOrderMinimalResponse:
        fake.created.append(kw)
        return CreateOrderMinimalResponse(
            reference=str(kw["order_id"]),
            resultcode="000",
            result="SUCCESS",
            message="ok",
            data=[CreateOrderData(payment_gateway_url="aHR0cHM6Ly9leGFtcGxlLmNvbQ==")],
        )

    async def wallet_payment(self: SelcomCollectionClient, **kw: Any) -> WalletPaymentResponse:
        fake.pushes.append(kw)
        return WalletPaymentResponse(
            reference=str(kw["order_id"]), resultcode="111", result="PENDING", message="sent"
        )

    async def order_status(self: SelcomCollectionClient, **kw: Any) -> OrderStatusResponse:
        order_id = str(kw["order_id"])
        conn = _connect()
        with conn.cursor() as cur:
            cur.execute("SELECT amount FROM public.transactions WHERE reference = %s", (order_id,))
            row = cur.fetchone()
        conn.close()
        amount = fake.amount_override if fake.amount_override is not None else row[0]
        return OrderStatusResponse(
            reference=order_id,
            resultcode="000",
            result="SUCCESS",
            data=[
                {
                    "order_id": order_id,
                    "amount": amount,
                    "payment_status": fake.status,
                    "transid": "MPX123ABC",
                    "channel": "MPESA",
                    "reference": "RCPT-1",
                }
            ],
        )

    monkeypatch.setattr(SelcomCollectionClient, "create_order_minimal", create_order)
    monkeypatch.setattr(SelcomCollectionClient, "wallet_payment", wallet_payment)
    monkeypatch.setattr(SelcomCollectionClient, "order_status", order_status)
    monkeypatch.setattr(platform_sms, "enqueue", lambda _id: None)
    yield fake
    get_settings.cache_clear()


def _sql(ctx: SeededContext, query: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    assert ctx._conn is not None
    with ctx._conn.cursor() as cur:
        cur.execute(query, params)
        return list(cur.fetchall()) if cur.description else []


def _tenant(ctx: SeededContext, *, name: str = "Pwani Fiber") -> tuple[UUID, UUID]:
    tenant_id = ctx.new_tenant(name=name)
    owner = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
    return tenant_id, owner


def _subscription(
    ctx: SeededContext,
    tenant_id: UUID,
    *,
    trial_ends_in: timedelta | None = None,
    paid_ends_in: timedelta | None = None,
    exempt: bool = False,
) -> None:
    now = datetime.now(UTC)
    _sql(
        ctx,
        "INSERT INTO public.platform_subscriptions (tenant_id, status, trial_started_at, "
        "trial_ends_at, current_period_start, current_period_end, access_exempt) "
        "VALUES (%s, 'TRIAL', %s, %s, %s, %s, %s)",
        (
            tenant_id,
            now - timedelta(days=1) if trial_ends_in is not None else None,
            now + trial_ends_in if trial_ends_in is not None else None,
            now - timedelta(days=30) if paid_ends_in is not None else None,
            now + paid_ends_in if paid_ends_in is not None else None,
            exempt,
        ),
    )


def _sub_row(ctx: SeededContext, tenant_id: UUID) -> dict[str, Any]:
    rows = _sql(
        ctx,
        "SELECT status, trial_started_at, trial_ends_at, current_period_end, access_exempt, "
        "plan_code FROM public.platform_subscriptions WHERE tenant_id = %s",
        (tenant_id,),
    )
    if not rows:
        return {}
    keys = ("status", "trial_started_at", "trial_ends_at", "current_period_end", "exempt", "plan")
    return dict(zip(keys, rows[0], strict=True))


def _pay(owner: UUID, plan: str = "MONTHLY", phone: str = "0712345678") -> Any:
    return client.post(
        f"{BASE}/payments",
        headers=auth_header(user_id=owner),
        json={"plan_code": plan, "phone": phone},
    )


async def _reconcile(transaction_id: UUID) -> None:
    async with AsyncSessionLocal() as db:
        await PlatformSubscriptionService(db).provider.reconcile(transaction_id=transaction_id)
        await db.commit()


def _tx_of(ctx: SeededContext, payment_id: str) -> UUID:
    return _sql(
        ctx,
        "SELECT transaction_id FROM public.platform_subscription_payments WHERE id = %s",
        (payment_id,),
    )[0][0]


# ------------------------------------------------------------------ pure logic


def test_calendar_month_arithmetic_is_end_of_month_safe_in_dar_es_salaam() -> None:
    # 15 Dec 2026 10:00 local (07:00 UTC) + 3 months -> 15 Mar 2027 10:00 local.
    start = datetime(2026, 12, 15, 7, 0, tzinfo=UTC)
    assert add_months(start, 3) == datetime(2027, 3, 15, 7, 0, tzinfo=UTC)
    # 31 Jan + 1 month -> 28 Feb (2027 is not a leap year); 2028 -> 29 Feb.
    assert add_months(datetime(2027, 1, 31, 9, tzinfo=UTC), 1).day == 28
    assert add_months(datetime(2028, 1, 31, 9, tzinfo=UTC), 1).day == 29
    # 31 Dec 22:00 UTC is already 1 Jan local: the LOCAL date is what counts.
    assert add_months(datetime(2026, 12, 31, 22, 0, tzinfo=UTC), 1) == datetime(
        2027, 1, 31, 22, 0, tzinfo=UTC
    )
    assert add_months(start, 12) == datetime(2027, 12, 15, 7, 0, tzinfo=UTC)


def test_plan_prices_and_savings_are_computed_from_authoritative_plan_data() -> None:
    class P:
        def __init__(self, code: str, months: int, price: str, order: int) -> None:
            self.code, self.label, self.duration_months = code, code, months
            self.price_tzs, self.promotion_label, self.is_active, self.sort_order = (
                price,
                None,
                True,
                order,
            )

    views = plan_views(
        [
            P("ANNUAL", 12, "150000.00", 40),
            P("MONTHLY", 1, "15000.00", 10),
            P("QUARTERLY", 3, "42000.00", 20),
            P("SEMIANNUAL", 6, "81000.00", 30),
        ]  # type: ignore[list-item]
    )
    got = {
        v.code: (v.price_tzs, v.normal_price_tzs, v.savings_tzs, v.monthly_equivalent_tzs)
        for v in views
    }
    assert [v.code for v in views] == ["MONTHLY", "QUARTERLY", "SEMIANNUAL", "ANNUAL"]
    assert got["MONTHLY"] == (Decimal("15000"), Decimal("15000"), Decimal("0"), Decimal("15000"))
    assert got["QUARTERLY"] == (
        Decimal("42000"),
        Decimal("45000"),
        Decimal("3000"),
        Decimal("14000"),
    )
    assert got["SEMIANNUAL"] == (
        Decimal("81000"),
        Decimal("90000"),
        Decimal("9000"),
        Decimal("13500"),
    )
    assert got["ANNUAL"] == (
        Decimal("150000"),
        Decimal("180000"),
        Decimal("30000"),
        Decimal("12500"),
    )


def test_seeded_plans_match_launch_pricing() -> None:
    async def run() -> list[Any]:
        async with AsyncSessionLocal() as db:
            return await PlatformSubscriptionService(db).plans()

    plans = {p.code: p for p in asyncio.run(run())}
    assert plans["MONTHLY"].price_tzs == Decimal("15000") and plans["MONTHLY"].duration_months == 1
    assert (
        plans["QUARTERLY"].price_tzs == Decimal("42000") and plans["QUARTERLY"].duration_months == 3
    )
    assert plans["SEMIANNUAL"].price_tzs == Decimal("81000")
    assert plans["ANNUAL"].price_tzs == Decimal("150000")
    assert plans["ANNUAL"].promotion_label == "Best Value"
    assert plans["ANNUAL"].savings_tzs == Decimal("30000")


def test_status_evaluation_covers_every_lifecycle_state() -> None:
    now = datetime(2026, 12, 12, 9, tzinfo=UTC)

    def sub(**kw: Any) -> PlatformSubscription:
        s = PlatformSubscription(tenant_id=UUID(int=1), status="TRIAL", access_exempt=False)
        for k, v in kw.items():
            setattr(s, k, v)
        return s

    trial = sub(trial_ends_at=now + timedelta(days=3))
    ev = evaluate(trial, tenant_status="ACTIVE", now=now)
    assert ev.status == SubscriptionStatus.TRIAL and ev.access_allowed and ev.days_remaining == 3
    lapsed = sub(trial_ends_at=now - timedelta(minutes=1))
    assert (
        evaluate(lapsed, tenant_status="ACTIVE", now=now).status == SubscriptionStatus.TRIAL_EXPIRED
    )
    assert not evaluate(lapsed, tenant_status="ACTIVE", now=now).access_allowed
    pending = evaluate(lapsed, tenant_status="ACTIVE", now=now, payment_pending=True)
    assert pending.status == SubscriptionStatus.PAYMENT_PENDING and not pending.access_allowed
    active = sub(current_period_end=now + timedelta(days=40))
    assert evaluate(active, tenant_status="ACTIVE", now=now).status == SubscriptionStatus.ACTIVE
    expiring = sub(current_period_end=now + timedelta(days=5))
    ev = evaluate(expiring, tenant_status="ACTIVE", now=now)
    assert ev.status == SubscriptionStatus.EXPIRING and ev.access_allowed  # never interrupted
    expired = sub(current_period_end=now - timedelta(seconds=1))
    assert evaluate(expired, tenant_status="ACTIVE", now=now).status == SubscriptionStatus.EXPIRED
    # Suspension is distinct and wins even over a paid period.
    ev = evaluate(active, tenant_status="SUSPENDED", now=now)
    assert ev.status == SubscriptionStatus.SUSPENDED and not ev.access_allowed
    exempt = sub(access_exempt=True)
    assert evaluate(exempt, tenant_status="ACTIVE", now=now).access_allowed
    assert evaluate(None, tenant_status="ACTIVE", now=now).access_allowed  # never a lock-out


def test_payment_states_never_report_success_without_activation() -> None:
    assert payment_state("COMPLETED", True).value == "success"
    assert payment_state("COMPLETED", False).value == "review"
    assert payment_state("USERCANCELLED", False).value == "cancelled"
    assert payment_state("FAILED", False).value == "failed"
    assert payment_state("AMBIGUOUS", False).value == "review"
    assert payment_state("STK_SENT", False).value == "pending"


# ------------------------------------------------------------------ trial lifecycle


def test_approval_starts_a_7_day_trial_once_and_a_retry_never_restarts_it(
    selcom: SelcomFake,
) -> None:
    with SeededContext() as ctx:
        admin = ctx.new_user(role_code="SUPER_ADMIN")
        tenant_id = ctx.new_tenant(name="Mwanga WiFi", status="PENDING_VERIFICATION")
        ctx.new_tenant_verification(tenant_id=tenant_id)
        ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)

        assert _sub_row(ctx, tenant_id) == {}  # pending sign-up: no trial yet
        before = datetime.now(UTC)
        r = client.post(
            f"/api/v1/admin/tenants/{tenant_id}/approve", headers=auth_header(user_id=admin)
        )
        assert r.status_code == 200
        first = _sub_row(ctx, tenant_id)
        assert first["status"] == "TRIAL" and not first["exempt"]
        assert first["trial_started_at"] >= before - timedelta(seconds=5)
        assert first["trial_ends_at"] - first["trial_started_at"] == timedelta(days=7)

        again = client.post(
            f"/api/v1/admin/tenants/{tenant_id}/approve", headers=auth_header(user_id=admin)
        )
        assert again.status_code == 200
        assert _sub_row(ctx, tenant_id)["trial_started_at"] == first["trial_started_at"]
        audits = _sql(
            ctx,
            "SELECT count(*) FROM public.audit_logs WHERE tenant_id = %s "
            "AND action = 'platform_subscription.trial_started'",
            (tenant_id,),
        )
        assert audits[0][0] == 1


def test_with_billing_off_approval_records_an_exempt_tenant_that_is_never_locked(
    selcom: SelcomFake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLATFORM_SUBSCRIPTIONS_ENABLED", "false")
    get_settings.cache_clear()
    with SeededContext() as ctx:
        admin = ctx.new_user(role_code="SUPER_ADMIN")
        tenant_id = ctx.new_tenant(status="PENDING_VERIFICATION")
        ctx.new_tenant_verification(tenant_id=tenant_id)
        owner = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
        client.post(
            f"/api/v1/admin/tenants/{tenant_id}/approve", headers=auth_header(user_id=admin)
        )
        row = _sub_row(ctx, tenant_id)
        assert row["exempt"] and row["trial_ends_at"] is None
        # Even once billing is switched on, an exempt tenant keeps working.
        monkeypatch.setenv("PLATFORM_SUBSCRIPTIONS_ENABLED", "true")
        get_settings.cache_clear()
        assert (
            client.get("/api/v1/customers", headers=auth_header(user_id=owner)).status_code == 200
        )


# ------------------------------------------------------------------ access gate


def test_expired_trial_blocks_operational_apis_but_keeps_the_allow_list_open(
    selcom: SelcomFake,
) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(minutes=-1))
        h = auth_header(user_id=owner)
        for path in (
            "/api/v1/customers",
            "/api/v1/packages",
            "/api/v1/collections",
            "/api/v1/payments",
            "/api/v1/routers",
            "/api/v1/dashboard/summary",
            "/api/v1/reports/summary",
            "/api/v1/workspace/search?q=a",
            "/api/v1/ai/status",
        ):
            r = client.get(path, headers=h)
            assert r.status_code == 402, path
            assert r.json()["error"]["code"] == "platform_subscription_required"
        assert client.post("/api/v1/customers", headers=h, json={}).status_code == 402

        status = client.get(BASE, headers=h)
        assert status.status_code == 200
        assert status.json()["data"]["status"] == "TRIAL_EXPIRED"
        assert status.json()["data"]["access_allowed"] is False
        assert client.get(f"{BASE}/plans", headers=h).status_code == 200
        assert client.get(f"{BASE}/history", headers=h).status_code == 200
        assert client.get("/api/v1/tenants/me", headers=h).status_code == 200
        assert client.get("/api/v1/auth/me", headers=h).status_code == 200
        # Data is retained: nothing was deleted by the expiry.
        assert (
            _sql(ctx, "SELECT count(*) FROM public.tenants WHERE id = %s", (tenant_id,))[0][0] == 1
        )


def test_active_trial_and_super_admin_are_never_blocked(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=2))
        assert (
            client.get("/api/v1/customers", headers=auth_header(user_id=owner)).status_code == 200
        )
        expired_tenant, _ = _tenant(ctx, name="Lapsed")
        _subscription(ctx, expired_tenant, trial_ends_in=timedelta(days=-3))
        admin = ctx.new_user(role_code="SUPER_ADMIN")
        ah = auth_header(user_id=admin)
        assert client.get("/api/v1/tenants", headers=ah).status_code == 200
        assert client.get(f"{ADMIN}/overview", headers=ah).status_code == 200


# ------------------------------------------------------------------ payments


def test_price_is_server_authoritative_and_bad_input_is_rejected(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=3))
        h = auth_header(user_id=owner)
        sneaky = client.post(
            f"{BASE}/payments",
            headers=h,
            json={"plan_code": "ANNUAL", "phone": "0712345678", "amount": 1},
        )
        assert sneaky.status_code == 422  # unknown fields are refused outright
        assert _pay(owner, plan="LIFETIME").status_code == 422
        assert _pay(owner, phone="12345").status_code == 422
        assert selcom.pushes == []

        ok = _pay(owner, plan="SEMIANNUAL", phone="+255712345678")
        assert ok.status_code == 200, ok.text
        data = ok.json()["data"]
        assert Decimal(data["amount_tzs"]) == Decimal("81000")
        assert data["state"] == "pending" and data["duration_months"] == 6
        assert data["phone_masked"] != "255712345678"
        assert selcom.pushes[0]["msisdn"] == "255712345678"
        assert Decimal(str(selcom.created[0]["amount"])) == Decimal("81000")
        tx = _sql(
            ctx,
            "SELECT transaction_type, payment_provider, amount, gateway_id "
            "FROM public.transactions "
            "WHERE tenant_id = %s",
            (tenant_id,),
        )
        assert tx == [("PLATFORM_SUBSCRIPTION", "SELCOM_COLLECTION", Decimal("81000.00"), None)]


def test_double_click_and_refresh_never_send_a_second_stk(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=3))
        first = _pay(owner).json()["data"]
        second = _pay(owner).json()["data"]
        assert second["id"] == first["id"] and second["created"] is False
        assert len(selcom.pushes) == 1
        other_plan = _pay(owner, plan="ANNUAL")
        assert other_plan.status_code == 409
        assert len(selcom.pushes) == 1


def test_only_owner_or_admin_may_pay_and_never_for_another_tenant(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_a, owner_a = _tenant(ctx, name="A")
        _subscription(ctx, tenant_a, trial_ends_in=timedelta(days=3))
        cashier = ctx.new_user(role_code="CASHIER", tenant_id=tenant_a)
        assert _pay(cashier).status_code == 403
        payment = _pay(owner_a).json()["data"]
        tenant_b, owner_b = _tenant(ctx, name="B")
        _subscription(ctx, tenant_b, trial_ends_in=timedelta(days=3))
        r = client.get(f"{BASE}/payments/{payment['id']}", headers=auth_header(user_id=owner_b))
        assert r.status_code == 404
        assert (
            client.get(f"{BASE}/history", headers=auth_header(user_id=owner_b)).json()["data"] == []
        )


def test_paying_during_trial_starts_after_the_trial_and_activates_exactly_once(
    selcom: SelcomFake,
) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=3))
        trial_end = _sub_row(ctx, tenant_id)["trial_ends_at"]
        payment = _pay(owner, plan="MONTHLY").json()["data"]
        tx_id = _tx_of(ctx, payment["id"])
        selcom.status = "COMPLETED"
        asyncio.run(_reconcile(tx_id))
        asyncio.run(_reconcile(tx_id))  # reconcile retry / webhook replay

        row = _sub_row(ctx, tenant_id)
        assert row["current_period_end"] == add_months(trial_end, 1)
        assert row["plan"] == "MONTHLY"
        applied = _sql(
            ctx,
            "SELECT count(*) FROM public.platform_subscription_payments "
            "WHERE tenant_id = %s AND applied_at IS NOT NULL",
            (tenant_id,),
        )
        assert applied[0][0] == 1
        polled = client.get(f"{BASE}/payments/{payment['id']}", headers=auth_header(user_id=owner))
        assert polled.json()["data"]["state"] == "success"
        # Never credited to the tenant's wallet or ledger.
        assert (
            _sql(
                ctx, "SELECT count(*) FROM public.ledger_entries WHERE tenant_id = %s", (tenant_id,)
            )[0][0]
            == 0
        )
        audits = {
            a
            for (a,) in _sql(
                ctx,
                "SELECT action FROM public.audit_logs WHERE tenant_id = %s",
                (tenant_id,),
            )
        }
        assert {
            "platform_subscription.payment_initiated",
            "platform_subscription.payment_completed",
            "platform_subscription.activated",
        } <= audits


def test_early_renewal_extends_from_the_current_expiry(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, paid_ends_in=timedelta(days=9))
        current_end = _sub_row(ctx, tenant_id)["current_period_end"]
        payment = _pay(owner, plan="QUARTERLY").json()["data"]
        selcom.status = "COMPLETED"
        asyncio.run(_reconcile(_tx_of(ctx, payment["id"])))
        assert _sub_row(ctx, tenant_id)["current_period_end"] == add_months(current_end, 3)
        renewal = _sql(
            ctx,
            "SELECT is_renewal FROM public.platform_subscription_payments WHERE id = %s",
            (payment["id"],),
        )
        assert renewal[0][0] is True


def test_expired_subscription_restarts_from_the_payment_time_and_unlocks(
    selcom: SelcomFake,
) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, paid_ends_in=timedelta(days=-20))
        h = auth_header(user_id=owner)
        assert client.get("/api/v1/customers", headers=h).status_code == 402
        payment = _pay(owner).json()["data"]
        assert client.get(BASE, headers=h).json()["data"]["status"] == "PAYMENT_PENDING"
        selcom.status = "COMPLETED"
        before = datetime.now(UTC)
        asyncio.run(_reconcile(_tx_of(ctx, payment["id"])))
        end = _sub_row(ctx, tenant_id)["current_period_end"]
        assert (
            add_months(before, 1) - timedelta(seconds=5) <= end <= add_months(datetime.now(UTC), 1)
        )
        assert client.get("/api/v1/customers", headers=h).status_code == 200


@pytest.mark.parametrize(
    ("provider_status", "expected"),
    [("USERCANCELLED", "cancelled"), ("REJECTED", "failed"), ("SOMETHING_NEW", "review")],
)
def test_failed_cancelled_or_unknown_payments_never_activate(
    selcom: SelcomFake, provider_status: str, expected: str
) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=-1))
        payment = _pay(owner).json()["data"]
        selcom.status = provider_status
        asyncio.run(_reconcile(_tx_of(ctx, payment["id"])))
        polled = client.get(f"{BASE}/payments/{payment['id']}", headers=auth_header(user_id=owner))
        assert polled.json()["data"]["state"] == expected
        assert _sub_row(ctx, tenant_id)["current_period_end"] is None
        # A new attempt is allowed after a terminal failure.
        if expected != "review":
            assert _pay(owner).json()["data"]["id"] != payment["id"]


def test_provider_refusal_records_the_reason_and_tells_the_tenant_no_prompt_was_sent(
    selcom: SelcomFake, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refused(self: SelcomCollectionClient, **kw: Any) -> Any:
        raise SelcomCollectionAPIError(
            "Selcom Collection returned 403",
            status_code=403,
            raw_response={
                "resultcode": "403",
                "result": "FAIL",
                "message": "Authentication failed. Source IP not whitelisted",
            },
        )

    monkeypatch.setattr(SelcomCollectionClient, "create_order_minimal", refused)
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=3))
        data = _pay(owner).json()["data"]
        assert data["state"] == "failed"
        assert data["failure_kind"] == "not_sent"
        assert selcom.pushes == []
        row = _sql(
            ctx,
            "SELECT status, provider_resultcode, provider_message FROM public.transactions "
            "WHERE tenant_id = %s",
            (tenant_id,),
        )
        assert row == [
            (
                "FAILED",
                "403",
                "Order creation failed: HTTP 403 - "
                "Authentication failed. Source IP not whitelisted",
            )
        ]
        # The tenant API never carries the provider's raw text.
        assert "whitelisted" not in str(data)


@pytest.mark.parametrize(
    ("resultcode", "expected_state", "expected_status"),
    [
        ("403", "failed", "FAILED"),
        ("998", "failed", "FAILED"),
        ("999", "pending", "STK_SENT"),
        ("927", "pending", "STK_SENT"),
        ("000", "pending", "STK_SENT"),
    ],
)
def test_a_refused_wallet_push_is_failed_at_once_and_unclear_codes_keep_waiting(
    selcom: SelcomFake,
    monkeypatch: pytest.MonkeyPatch,
    resultcode: str,
    expected_state: str,
    expected_status: str,
) -> None:
    async def push(self: SelcomCollectionClient, **kw: Any) -> WalletPaymentResponse:
        selcom.pushes.append(kw)
        return WalletPaymentResponse(
            reference=str(kw["order_id"]),
            resultcode=resultcode,
            result="FAIL",
            message="Push request not delivered",
        )

    monkeypatch.setattr(SelcomCollectionClient, "wallet_payment", push)
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=3))
        data = _pay(owner).json()["data"]
        assert data["state"] == expected_state
        row = _sql(
            ctx,
            "SELECT status, provider_resultcode, provider_message, stk_requested_at "
            "FROM public.transactions WHERE tenant_id = %s",
            (tenant_id,),
        )[0]
        assert row[0] == expected_status and row[1] == resultcode
        if expected_state == "failed":
            assert data["failure_kind"] == "not_sent"
            assert row[2] == (
                f"STK request refused: resultcode {resultcode} - FAIL Push request not delivered"
            )
            assert row[3] is None
            # A new attempt is allowed straight away.
            assert _pay(owner, plan="ANNUAL").status_code == 200
        else:
            assert data["failure_kind"] is None and row[3] is not None


def test_failure_after_the_prompt_was_sent_is_not_reported_as_not_sent(
    selcom: SelcomFake,
) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=3))
        payment = _pay(owner).json()["data"]
        selcom.status = "REJECTED"
        asyncio.run(_reconcile(_tx_of(ctx, payment["id"])))
        polled = client.get(f"{BASE}/payments/{payment['id']}", headers=auth_header(user_id=owner))
        assert polled.json()["data"]["failure_kind"] is None


def test_amount_mismatch_is_ambiguous_and_never_activates(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=2))
        payment = _pay(owner).json()["data"]
        selcom.status = "COMPLETED"
        selcom.amount_override = Decimal("100")
        tx = _tx_of(ctx, payment["id"])
        asyncio.run(_reconcile(tx))
        assert _sql(ctx, "SELECT status FROM public.transactions WHERE id = %s", (tx,))[0][0] == (
            CollectionStatus.AMBIGUOUS.value
        )
        assert _sub_row(ctx, tenant_id)["current_period_end"] is None


def test_sms_failure_never_rolls_back_activation(
    selcom: SelcomFake, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*a: Any, **k: Any) -> None:
        raise RuntimeError("sms down")

    monkeypatch.setattr(platform_sms.PlatformSmsService, "queue", boom)
    monkeypatch.setattr(platform_sms, "_active_settings", lambda *a, **k: _truthy())
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=1))
        payment = _pay(owner).json()["data"]
        selcom.status = "COMPLETED"
        asyncio.run(_reconcile(_tx_of(ctx, payment["id"])))
        assert _sub_row(ctx, tenant_id)["current_period_end"] is not None


async def _truthy() -> object:
    return object()


def test_platform_payments_never_appear_in_tenant_collections_payments_or_dashboard(
    selcom: SelcomFake,
) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=5))
        payment = _pay(owner).json()["data"]
        selcom.status = "COMPLETED"
        asyncio.run(_reconcile(_tx_of(ctx, payment["id"])))
        h = auth_header(user_id=owner)
        assert client.get("/api/v1/payments", headers=h).json()["data"] == []
        assert client.get("/api/v1/collections", headers=h).json()["data"] == []
        feed = client.get("/api/v1/workspace/notifications", headers=h).json()["data"]["items"]
        assert all(i["type"] != "payment_completed" for i in feed)
        assert any(i["type"] == "platform_payment_success" for i in feed)
        dash = client.get("/api/v1/dashboard/summary", headers=h)
        if dash.status_code == 200:
            assert "81000" not in dash.text and "15000" not in dash.text


def test_reconciliation_sweep_still_finds_platform_payments(selcom: SelcomFake) -> None:
    from app.services.collections import CollectionService

    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=5))
        payment = _pay(owner).json()["data"]
        tx = _tx_of(ctx, payment["id"])

        async def run() -> list[UUID]:
            async with AsyncSessionLocal() as db:
                return [t.id for t in await CollectionService(db).list_reconcilable_collections()]

        assert tx in asyncio.run(run())

        async def reconcile_via_collections() -> None:
            async with AsyncSessionLocal() as db:
                await CollectionService(db).reconcile(transaction_id=tx)
                await db.commit()

        selcom.status = "COMPLETED"
        asyncio.run(reconcile_via_collections())  # dispatched to the platform flow
        assert _sub_row(ctx, tenant_id)["plan"] == "MONTHLY"


# ------------------------------------------------------------------ scheduler


def test_scheduler_expires_trials_and_sends_each_reminder_once(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        ending, _ = _tenant(ctx, name="Ending")
        _subscription(ctx, ending, trial_ends_in=timedelta(days=3, hours=1))
        lapsed, _ = _tenant(ctx, name="Lapsed")
        _subscription(ctx, lapsed, trial_ends_in=timedelta(minutes=-5))

        async def tick() -> dict[str, int]:
            async with AsyncSessionLocal() as db:
                counts = await PlatformSubscriptionService(db).run_tick()
                await db.commit()
                return counts

        asyncio.run(tick())
        asyncio.run(tick())
        assert _sub_row(ctx, lapsed)["status"] == "TRIAL_EXPIRED"
        expired_audits = _sql(
            ctx,
            "SELECT count(*) FROM public.audit_logs WHERE tenant_id = %s "
            "AND action = 'platform_subscription.trial_expired'",
            (lapsed,),
        )
        assert expired_audits[0][0] == 1
        notices = _sql(
            ctx,
            "SELECT kind, channel FROM public.platform_subscription_notices WHERE tenant_id = %s",
            (ending,),
        )
        assert notices == [("trial_reminder", "email")]


# ------------------------------------------------------------------ platform admin


def test_admin_routes_are_super_admin_only_and_changes_are_audited(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, exempt=True)
        assert client.get(f"{ADMIN}/tenants", headers=auth_header(user_id=owner)).status_code == 403
        admin = ctx.new_user(role_code="SUPER_ADMIN")
        ah = auth_header(user_id=admin)

        no_reason = client.post(
            f"{ADMIN}/tenants/{tenant_id}/extend", headers=ah, json={"days": 5, "reason": ""}
        )
        assert no_reason.status_code == 422
        started = client.post(
            f"{ADMIN}/tenants/{tenant_id}/start-trial",
            headers=ah,
            json={"reason": "Moving legacy tenant onto billing", "confirm": True},
        )
        assert started.status_code == 200 and started.json()["data"]["status"] == "TRIAL"
        extended = client.post(
            f"{ADMIN}/tenants/{tenant_id}/extend",
            headers=ah,
            json={"days": 5, "reason": "Router outage compensation", "confirm": True},
        )
        assert extended.status_code == 200
        assert _sql(
            ctx,
            "SELECT metadata->>'reason' FROM public.audit_logs WHERE tenant_id = %s "
            "AND action = 'platform_subscription.manual_extension'",
            (tenant_id,),
        ) == [("Router outage compensation",)]

        bad_price = client.put(f"{ADMIN}/plans/MONTHLY", headers=ah, json={"price_tzs": -5})
        assert bad_price.status_code == 422
        tenant_edit = client.put(
            f"{ADMIN}/plans/MONTHLY", headers=auth_header(user_id=owner), json={"price_tzs": 1}
        )
        assert tenant_edit.status_code == 403
        overview = client.get(f"{ADMIN}/overview", headers=ah).json()["data"]
        assert overview["trial_tenants"] >= 1


def test_selcom_is_never_called_when_billing_is_off(
    selcom: SelcomFake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLATFORM_SUBSCRIPTIONS_ENABLED", "false")
    get_settings.cache_clear()
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=-1))
        assert _pay(owner).status_code == 422
        # And nothing is blocked while billing is off.
        assert (
            client.get("/api/v1/customers", headers=auth_header(user_id=owner)).status_code == 200
        )
    assert selcom.pushes == []


def _unused(conn: psycopg.Connection) -> None:  # keeps psycopg import for typing
    return None
