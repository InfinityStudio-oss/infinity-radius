# ruff: noqa: F811  (the shared `selcom` fixture is imported, then requested by name)
"""Platform Admin management of Infinity Billing subscriptions: payment
visibility, revenue, plan versioning, tenant overrides, financial-history
immutability, RBAC and isolation.

Uses the Selcom fake from test_platform_subscriptions. Every plan a test
creates has a unique code and duration > 1 (so it never becomes the savings
baseline) and is removed after its tenants are gone.
"""

import asyncio
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest

from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext, _connect
from tests.test_platform_subscriptions import (  # noqa: F401  (selcom is a fixture)
    ADMIN,
    BASE,
    SelcomFake,
    _pay,
    _reconcile,
    _sql,
    _sub_row,
    _subscription,
    _tenant,
    _tx_of,
    client,
    selcom,
)

REASON = "Support ticket 4411: agreed with owner"


# ------------------------------------------------------------------ helpers


def _admin(ctx: SeededContext) -> dict[str, str]:
    return auth_header(user_id=ctx.new_user(role_code="SUPER_ADMIN"))


def _paid(ctx: SeededContext, selcom: SelcomFake, owner: UUID, plan: str = "MONTHLY") -> str:
    payment = _pay(owner, plan=plan).json()["data"]
    selcom.status = "COMPLETED"
    asyncio.run(_reconcile(_tx_of(ctx, payment["id"])))
    selcom.status = "PENDING"
    return str(payment["id"])


@pytest.fixture
def temp_plans() -> Iterator[list[str]]:
    """Codes of plans created by the test; deleted after the test's tenants
    (and so their payments) are gone."""
    codes: list[str] = []
    yield codes
    if codes:
        conn = _connect()
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM public.platform_subscription_plans WHERE code = ANY(%s)", (codes,)
            )
        conn.commit()
        conn.close()


def _new_plan(ah: dict[str, str], codes: list[str], *, price: int = 20000, months: int = 2) -> str:
    code = f"T{uuid4().hex[:10].upper()}"
    codes.append(code)
    r = client.post(
        f"{ADMIN}/plans",
        headers=ah,
        json={
            "code": code,
            "label": f"{months} Months test",
            "duration_months": months,
            "price_tzs": price,
            "sort_order": 900,
            "is_active": True,
            "reason": "Test plan for the admin suite",
            "confirm": True,
        },
    )
    assert r.status_code == 200, r.text
    return code


def _payments(ah: dict[str, str], **params: Any) -> dict[str, Any]:
    r = client.get(f"{ADMIN}/payments", headers=ah, params=params)
    assert r.status_code == 200, r.text
    return dict(r.json()["data"])


# ------------------------------------------------------------------ visibility


def test_super_admin_sees_paid_tenants_and_each_completed_payment_once(
    selcom: SelcomFake,
) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx, name="Paid Tenant Ltd")
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=2))
        payment_id = _paid(ctx, selcom, owner, "QUARTERLY")
        # Webhook replay / second reconcile: still one payment, one activation.
        asyncio.run(_reconcile(_tx_of(ctx, payment_id)))
        ah = _admin(ctx)

        rows = client.get(f"{ADMIN}/tenants", headers=ah, params={"search": "Paid Tenant"})
        row = next(r for r in rows.json()["data"] if r["tenant_id"] == str(tenant_id))
        assert row["status"] == "ACTIVE"
        assert row["plan_code"] == "QUARTERLY" and row["billing_period_months"] == 3
        assert Decimal(row["last_payment_amount_tzs"]) == Decimal("42000")
        assert row["last_payment_status"] == "COMPLETED"
        assert row["activation_source"] == "PAYMENT"

        page = _payments(ah, tenant_id=str(tenant_id))
        assert page["total"] == 1 and page["completed_count"] == 1
        item = page["items"][0]
        assert item["status"] == "COMPLETED" and item["plan_code"] == "QUARTERLY"
        assert item["phone_masked"] and "712345678" not in item["phone_masked"]

        detail = client.get(f"{ADMIN}/payments/{payment_id}", headers=ah).json()["data"]
        assert detail["subscription_before"] is not None  # the trial end
        assert detail["subscription_after"] == item["activated_until"]
        assert "api_key" not in str(detail).lower() and "secret" not in str(detail).lower()

        tenant_detail = client.get(f"{ADMIN}/tenants/{tenant_id}", headers=ah).json()["data"]
        assert tenant_detail["total_payments_count"] == 1
        assert Decimal(tenant_detail["total_payments_tzs"]) == Decimal("42000")


def test_failed_payment_never_activates_and_filters_work(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=-1))
        failed = _pay(owner).json()["data"]
        selcom.status = "REJECTED"
        asyncio.run(_reconcile(_tx_of(ctx, failed["id"])))
        assert _sub_row(ctx, tenant_id)["current_period_end"] is None
        paid_id = _paid(ctx, selcom, owner, "MONTHLY")
        other_id, other_owner = _tenant(ctx, name="Other Plan Co")
        _subscription(ctx, other_id, trial_ends_in=timedelta(days=1))
        _paid(ctx, selcom, other_owner, "ANNUAL")
        ah = _admin(ctx)

        mine = _payments(ah, tenant_id=str(tenant_id))
        assert mine["total"] == 2 and mine["completed_count"] == 1
        failed_only = _payments(ah, tenant_id=str(tenant_id), status="FAILED")
        assert [i["id"] for i in failed_only["items"]] == [failed["id"]]
        by_plan = _payments(ah, plan="ANNUAL", tenant_id=str(other_id))
        assert by_plan["total"] == 1 and by_plan["items"][0]["plan_code"] == "ANNUAL"
        assert _payments(ah, plan="ANNUAL", tenant_id=str(tenant_id))["total"] == 0
        ref = _sql(
            ctx,
            "SELECT t.reference FROM public.transactions t JOIN "
            "public.platform_subscription_payments p ON p.transaction_id = t.id WHERE p.id = %s",
            (paid_id,),
        )[0][0]
        by_ref = _payments(ah, search=ref)
        assert [i["id"] for i in by_ref["items"]] == [paid_id]
        by_phone = _payments(ah, search="0712345678", tenant_id=str(tenant_id))
        assert by_phone["total"] == 2
        assert _payments(ah, period="today", tenant_id=str(tenant_id))["total"] == 2
        yesterday = (datetime.now(UTC) - timedelta(days=2)).date().isoformat()
        assert (
            _payments(
                ah,
                period="custom",
                date_from=yesterday,
                date_to=yesterday,
                tenant_id=str(tenant_id),
            )["total"]
            == 0
        )
        bad = client.get(f"{ADMIN}/payments", headers=ah, params={"period": "forever"})
        assert bad.status_code == 422


def test_revenue_counts_only_completed_platform_payments(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        ah = _admin(ctx)
        before = client.get(f"{ADMIN}/overview", headers=ah).json()["data"]
        today = datetime.now(UTC).astimezone().date()
        report_before = client.get(
            f"{ADMIN}/revenue", headers=ah, params={"date_from": today.isoformat()}
        ).json()["data"]

        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=-1))
        _paid(ctx, selcom, owner, "MONTHLY")  # 15,000, first-ever: new paid tenant
        _paid(ctx, selcom, owner, "QUARTERLY")  # 42,000, a renewal
        failed = _pay(owner).json()["data"]
        selcom.status = "USERCANCELLED"
        asyncio.run(_reconcile(_tx_of(ctx, failed["id"])))
        _pay(owner)  # left pending

        after = client.get(f"{ADMIN}/overview", headers=ah).json()["data"]
        assert Decimal(after["revenue_today_tzs"]) - Decimal(before["revenue_today_tzs"]) == 57000
        assert after["renewals_this_month"] - before["renewals_this_month"] == 1
        assert after["pending_payments"] - before["pending_payments"] == 1
        assert after["new_paid_tenants_this_month"] - before["new_paid_tenants_this_month"] == 1

        report = client.get(
            f"{ADMIN}/revenue", headers=ah, params={"date_from": today.isoformat()}
        ).json()["data"]
        gross = Decimal(report["gross_revenue_tzs"]) - Decimal(report_before["gross_revenue_tzs"])
        assert gross == 57000
        assert report["payments_count"] - report_before["payments_count"] == 2
        assert report["renewals"] - report_before["renewals"] == 1
        plans = {p["plan_code"]: Decimal(p["revenue_tzs"]) for p in report["by_plan"]}
        assert plans["QUARTERLY"] >= 42000
        assert sum(Decimal(m["revenue_tzs"]) for m in report["by_month"]) == Decimal(
            report["gross_revenue_tzs"]
        )
        # Never tenant customer money: nothing reached the tenant's ledger.
        assert (
            _sql(
                ctx, "SELECT count(*) FROM public.ledger_entries WHERE tenant_id = %s", (tenant_id,)
            )[0][0]
            == 0
        )


def test_csv_export_masks_phones_and_neutralizes_formulas(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx, name="=HYPERLINK(evil)")
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=1))
        _paid(ctx, selcom, owner)
        ah = _admin(ctx)
        r = client.get(
            f"{ADMIN}/payments/export.csv", headers=ah, params={"tenant_id": str(tenant_id)}
        )
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        body = r.text
        assert "'=HYPERLINK(evil)" in body
        assert "255712345678" not in body and "0712345678" not in body
        assert "secret" not in body.lower() and "api_key" not in body.lower()
        assert len(body.strip().splitlines()) == 2
        tenant_csv = client.get(f"{ADMIN}/payments/export.csv", headers=auth_header(user_id=owner))
        assert tenant_csv.status_code == 403


# ------------------------------------------------------------------ overrides


def test_change_plan_schedule_immediate_and_correction_never_create_payments(
    selcom: SelcomFake,
) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=-1))
        payment_id = _paid(ctx, selcom, owner, "MONTHLY")
        end = _sub_row(ctx, tenant_id)["current_period_end"]
        ah = _admin(ctx)
        url = f"{ADMIN}/tenants/{tenant_id}/change-plan"

        no_reason = client.post(
            url, headers=ah, json={"mode": "IMMEDIATE", "plan_code": "ANNUAL", "confirm": True}
        )
        assert no_reason.status_code == 422
        no_confirm = client.post(
            url, headers=ah, json={"mode": "IMMEDIATE", "plan_code": "ANNUAL", "reason": REASON}
        )
        assert no_confirm.status_code == 422

        # A. Scheduled for after the current period: dates untouched.
        sched = client.post(
            url,
            headers=ah,
            json={"mode": "SCHEDULE", "plan_code": "QUARTERLY", "reason": REASON, "confirm": True},
        )
        assert sched.status_code == 200, sched.text
        row = sched.json()["data"]
        assert row["plan_code"] == "MONTHLY" and row["scheduled_plan_code"] == "QUARTERLY"
        assert _sub_row(ctx, tenant_id)["current_period_end"] == end
        tenant_view = client.get(BASE, headers=auth_header(user_id=owner)).json()["data"]
        assert tenant_view["plan_label"] == "1 Month"
        assert tenant_view["scheduled_plan_label"] == "3 Months"

        # B. Immediate upgrade, keeping the expiry.
        keep = client.post(
            url,
            headers=ah,
            json={
                "mode": "IMMEDIATE",
                "plan_code": "ANNUAL",
                "expiry_mode": "KEEP",
                "reason": REASON,
                "confirm": True,
            },
        )
        assert keep.status_code == 200, keep.text
        assert keep.json()["data"]["plan_code"] == "ANNUAL"
        assert keep.json()["data"]["scheduled_plan_code"] is None
        assert keep.json()["data"]["activation_source"] == "ADMIN_OVERRIDE"
        assert _sub_row(ctx, tenant_id)["current_period_end"] == end

        # C. Correction with a recalculated expiry from today.
        fixed = client.post(
            url,
            headers=ah,
            json={
                "mode": "CORRECTION",
                "plan_code": "SEMIANNUAL",
                "expiry_mode": "RECALCULATE",
                "source": "PROMOTION",
                "reason": REASON,
                "confirm": True,
            },
        )
        assert fixed.status_code == 200, fixed.text
        assert fixed.json()["data"]["activation_source"] == "PROMOTION"
        assert _sub_row(ctx, tenant_id)["current_period_end"] > end + timedelta(days=150)

        # Financial history untouched: still one payment, 1 Month, TZS 15,000.
        payments = _sql(
            ctx,
            "SELECT id, plan_code, plan_label, duration_months, amount_tzs "
            "FROM public.platform_subscription_payments WHERE tenant_id = %s",
            (tenant_id,),
        )
        assert payments == [(UUID(payment_id), "MONTHLY", "1 Month", 1, Decimal("15000.00"))]
        assert (
            _sql(
                ctx,
                "SELECT count(*) FROM public.transactions WHERE tenant_id = %s",
                (tenant_id,),
            )[0][0]
            == 1
        )
        kinds = [
            k
            for (k,) in _sql(
                ctx,
                "SELECT kind FROM public.platform_subscription_adjustments "
                "WHERE tenant_id = %s ORDER BY created_at",
                (tenant_id,),
            )
        ]
        assert kinds == ["SCHEDULE_PLAN", "CHANGE_PLAN", "CORRECTION"]
        assert {
            a
            for (a,) in _sql(
                ctx, "SELECT action FROM public.audit_logs WHERE tenant_id = %s", (tenant_id,)
            )
        } >= {"platform_subscription.plan_change_scheduled", "platform_subscription.plan_changed"}

        # The tenant is told in-app, without the admin's reason.
        feed = client.get(
            "/api/v1/workspace/notifications", headers=auth_header(user_id=owner)
        ).json()["data"]["items"]
        updated = [i for i in feed if i["type"] == "platform_subscription_updated"]
        assert updated and REASON not in str(feed)


def test_scheduled_plan_applies_at_its_time_and_a_payment_supersedes_it(
    selcom: SelcomFake,
) -> None:
    from app.db.session import AsyncSessionLocal
    from app.services.platform_subscriptions import PlatformSubscriptionService

    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, paid_ends_in=timedelta(days=20))
        _sql(
            ctx,
            "UPDATE public.platform_subscriptions SET plan_code = 'MONTHLY' WHERE tenant_id = %s",
            (tenant_id,),
        )
        ah = _admin(ctx)
        r = client.post(
            f"{ADMIN}/tenants/{tenant_id}/change-plan",
            headers=ah,
            json={"mode": "SCHEDULE", "plan_code": "ANNUAL", "reason": REASON, "confirm": True},
        )
        assert r.status_code == 200, r.text

        async def tick(at: datetime) -> None:
            async with AsyncSessionLocal() as db:
                await PlatformSubscriptionService(db).run_tick(now=at)
                await db.commit()

        asyncio.run(tick(datetime.now(UTC) + timedelta(days=1)))
        assert _sub_row(ctx, tenant_id)["plan"] == "MONTHLY"
        asyncio.run(tick(datetime.now(UTC) + timedelta(days=21)))
        assert _sub_row(ctx, tenant_id)["plan"] == "ANNUAL"

        # A new schedule, then the tenant pays for something else: paid wins.
        client.post(
            f"{ADMIN}/tenants/{tenant_id}/change-plan",
            headers=ah,
            json={"mode": "SCHEDULE", "plan_code": "QUARTERLY", "reason": REASON, "confirm": True},
        )
        _paid(ctx, selcom, owner, "MONTHLY")
        sched = _sql(
            ctx,
            "SELECT plan_code, scheduled_plan_code FROM public.platform_subscriptions "
            "WHERE tenant_id = %s",
            (tenant_id,),
        )
        assert sched == [("MONTHLY", None)]


def test_manual_extension_options(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, _ = _tenant(ctx)
        _subscription(ctx, tenant_id, paid_ends_in=timedelta(days=10))
        start = _sub_row(ctx, tenant_id)["current_period_end"]
        ah = _admin(ctx)
        url = f"{ADMIN}/tenants/{tenant_id}/extend"
        body = {"reason": REASON, "confirm": True}
        assert client.post(url, headers=ah, json={**body, "days": 7}).status_code == 200
        assert _sub_row(ctx, tenant_id)["current_period_end"] == start + timedelta(days=7)
        two = client.post(url, headers=ah, json={**body, "days": 7, "months": 1})
        assert two.status_code == 422  # one option at a time
        assert client.post(url, headers=ah, json={**body, "months": 1}).status_code == 200
        until = (datetime.now(UTC) + timedelta(days=200)).date()
        assert (
            client.post(url, headers=ah, json={**body, "until": until.isoformat()}).status_code
            == 200
        )
        assert _sub_row(ctx, tenant_id)["current_period_end"].astimezone().date() >= until - (
            timedelta(days=1)
        )
        earlier = (datetime.now(UTC) + timedelta(days=5)).date().isoformat()
        assert client.post(url, headers=ah, json={**body, "until": earlier}).status_code == 422
        assert (
            _sql(
                ctx,
                "SELECT count(*) FROM public.audit_logs WHERE tenant_id = %s "
                "AND action = 'platform_subscription.manual_extension'",
                (tenant_id,),
            )[0][0]
            == 3
        )


def test_manual_activation_is_marked_and_never_a_payment(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, exempt=True)
        ah = _admin(ctx)
        url = f"{ADMIN}/tenants/{tenant_id}/activate"
        body = {
            "plan_code": "QUARTERLY",
            "months": 3,
            "category": "COMPLIMENTARY",
            "reason": REASON,
            "confirm": True,
        }
        # Legacy full access is only ended explicitly.
        assert client.post(url, headers=ah, json=body).status_code == 422
        r = client.post(url, headers=ah, json={**body, "end_legacy_access": True})
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["status"] == "ACTIVE" and data["activation_source"] == "ADMIN_OVERRIDE"
        assert data["exempt"] is False and data["last_payment_at"] is None
        assert (
            _sql(
                ctx,
                "SELECT count(*) FROM public.platform_subscription_payments WHERE tenant_id = %s",
                (tenant_id,),
            )[0][0]
            == 0
        )
        assert (
            _sql(
                ctx, "SELECT count(*) FROM public.transactions WHERE tenant_id = %s", (tenant_id,)
            )[0][0]
            == 0
        )
        assert _payments(ah, tenant_id=str(tenant_id))["total"] == 0
        adj = _sql(
            ctx,
            "SELECT kind, source, details->>'payment_created', request_id IS NOT NULL "
            "FROM public.platform_subscription_adjustments WHERE tenant_id = %s",
            (tenant_id,),
        )
        assert adj == [("ACTIVATE", "ADMIN_OVERRIDE", "false", True)]
        # The tenant is simply active on the plan; no admin details leak.
        view = client.get(BASE, headers=auth_header(user_id=owner)).json()["data"]
        assert view["status"] == "ACTIVE" and view["plan_label"] == "3 Months"
        assert REASON not in str(view)


def test_manual_expiry_warns_before_shortening_paid_time(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, _ = _tenant(ctx)
        _subscription(ctx, tenant_id, paid_ends_in=timedelta(days=60))
        ah = _admin(ctx)
        url = f"{ADMIN}/tenants/{tenant_id}/set-expiry"
        earlier = (datetime.now(UTC) + timedelta(days=10)).date().isoformat()
        r = client.post(
            url, headers=ah, json={"expiry": earlier, "reason": REASON, "confirm": True}
        )
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "shortens_paid_time"
        ok = client.post(
            url,
            headers=ah,
            json={
                "expiry": earlier,
                "reason": REASON,
                "confirm": True,
                "acknowledge_shortening": True,
            },
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["data"]["days_remaining"] in (9, 10, 11)
        later = (datetime.now(UTC) + timedelta(days=90)).date().isoformat()
        assert (
            client.post(
                url, headers=ah, json={"expiry": later, "reason": REASON, "confirm": True}
            ).status_code
            == 200
        )
        shortened = _sql(
            ctx,
            "SELECT details->>'shortened' FROM public.platform_subscription_adjustments "
            "WHERE tenant_id = %s ORDER BY created_at",
            (tenant_id,),
        )
        assert shortened == [("true",), ("false",)]


def test_payment_never_lifts_an_administrative_suspension(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, paid_ends_in=timedelta(days=5))
        _sql(ctx, "UPDATE public.tenants SET status = 'SUSPENDED' WHERE id = %s", (tenant_id,))
        ah = _admin(ctx)
        ext = client.post(
            f"{ADMIN}/tenants/{tenant_id}/extend",
            headers=ah,
            json={"days": 30, "reason": REASON, "confirm": True},
        )
        assert ext.status_code == 200 and ext.json()["data"]["status"] == "SUSPENDED"
        # Paying is refused while suspended; nothing unblocks the tenant.
        assert _pay(owner).status_code in (403, 422)
        assert selcom.pushes == []
        assert client.get("/api/v1/customers", headers=auth_header(user_id=owner)).status_code in (
            402,
            403,
        )


# ------------------------------------------------------------------ plans


def test_price_change_affects_only_future_purchases_and_history_is_immutable(
    selcom: SelcomFake, temp_plans: list[str]
) -> None:
    with SeededContext() as ctx:
        ah = _admin(ctx)
        code = _new_plan(ah, temp_plans, price=42000)
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=1))
        first = _paid(ctx, selcom, owner, code)
        end_after_first = _sub_row(ctx, tenant_id)["current_period_end"]

        no_reason = client.put(f"{ADMIN}/plans/{code}", headers=ah, json={"price_tzs": 40000})
        assert no_reason.status_code == 422
        dur = client.put(
            f"{ADMIN}/plans/{code}", headers=ah, json={"duration_months": 3, "reason": REASON}
        )
        assert dur.status_code == 422  # duration is never editable
        r = client.put(
            f"{ADMIN}/plans/{code}", headers=ah, json={"price_tzs": 40000, "reason": REASON}
        )
        assert r.status_code == 200, r.text
        plan = next(p for p in r.json()["data"] if p["code"] == code)
        assert Decimal(plan["price_tzs"]) == 40000 and plan["current_version"] == 2
        assert _sub_row(ctx, tenant_id)["current_period_end"] == end_after_first

        second = _paid(ctx, selcom, owner, code)
        rows = dict(
            _sql(
                ctx,
                "SELECT p.id::text, p.amount_tzs FROM public.platform_subscription_payments p "
                "WHERE p.tenant_id = %s",
                (tenant_id,),
            )
        )
        assert rows == {first: Decimal("42000.00"), second: Decimal("40000.00")}
        history = client.get(f"{ADMIN}/plans/{code}/history", headers=ah).json()["data"]
        assert [(h["version"], Decimal(h["price_tzs"]), h["purchases"]) for h in history] == [
            (2, Decimal("40000"), 1),
            (1, Decimal("42000"), 1),
        ]
        assert history[1]["effective_to"] is not None and history[0]["effective_to"] is None

        # The database refuses to rewrite a payment, a version or an audit row.
        for stmt in (
            "UPDATE public.platform_subscription_payments SET amount_tzs = 1 WHERE id = %s",
            "UPDATE public.platform_subscription_payments SET period_end = now() WHERE id = %s",
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                _sql(ctx, stmt, (first,))
            assert ctx._conn is not None
            ctx._conn.rollback()
        with pytest.raises(psycopg.errors.CheckViolation):
            _sql(
                ctx,
                "UPDATE public.platform_subscription_plan_versions SET price_tzs = 1 "
                "WHERE version = 1 AND plan_id = (SELECT id FROM "
                "public.platform_subscription_plans WHERE code = %s)",
                (code,),
            )
        assert ctx._conn is not None
        ctx._conn.rollback()
        with pytest.raises(psycopg.errors.CheckViolation):
            _sql(
                ctx,
                "DELETE FROM public.audit_logs WHERE tenant_id = %s",
                (tenant_id,),
            )
        ctx._conn.rollback()
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            _sql(ctx, "DELETE FROM public.platform_subscription_plans WHERE code = %s", (code,))
        ctx._conn.rollback()
        # Plan metadata changes never notify tenants.
        assert (
            _sql(
                ctx,
                "SELECT count(*) FROM public.platform_subscription_adjustments "
                "WHERE tenant_id = %s",
                (tenant_id,),
            )[0][0]
            == 0
        )


def test_inactive_plan_cannot_be_bought_but_existing_coverage_survives(
    selcom: SelcomFake, temp_plans: list[str]
) -> None:
    with SeededContext() as ctx:
        ah = _admin(ctx)
        code = _new_plan(ah, temp_plans)
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=1))
        _paid(ctx, selcom, owner, code)
        end = _sub_row(ctx, tenant_id)["current_period_end"]

        no_confirm = client.post(
            f"{ADMIN}/plans/{code}/deactivate", headers=ah, json={"reason": REASON}
        )
        assert no_confirm.status_code == 422
        off = client.post(
            f"{ADMIN}/plans/{code}/deactivate", headers=ah, json={"reason": REASON, "confirm": True}
        )
        assert off.status_code == 200, off.text
        listed = client.get(f"{BASE}/plans", headers=auth_header(user_id=owner)).json()["data"]
        assert code not in {p["code"] for p in listed}
        other, other_owner = _tenant(ctx, name="Late Buyer")
        _subscription(ctx, other, trial_ends_in=timedelta(days=1))
        assert _pay(other_owner, plan=code).status_code == 422
        row = _sub_row(ctx, tenant_id)
        assert row["plan"] == code and row["current_period_end"] == end
        view = client.get(BASE, headers=auth_header(user_id=owner)).json()["data"]
        assert view["status"] == "ACTIVE" and view["plan_label"] == "2 Months test"

        archived = client.post(
            f"{ADMIN}/plans/{code}/archive", headers=ah, json={"reason": REASON, "confirm": True}
        )
        assert archived.status_code == 200
        plan = next(p for p in archived.json()["data"] if p["code"] == code)
        assert plan["status"] == "ARCHIVED"
        reactivate = client.post(
            f"{ADMIN}/plans/{code}/activate", headers=ah, json={"reason": REASON, "confirm": True}
        )
        assert reactivate.status_code == 422
        actions = {
            a
            for (a,) in _sql(
                ctx,
                "SELECT action FROM public.audit_logs WHERE metadata->>'code' = %s",
                (code,),
            )
        }
        assert {"platform_plan.created", "platform_plan.deactivated", "platform_plan.archived"} <= (
            actions
        )


def test_custom_plan_is_private_to_its_tenant_and_hides_the_internal_note(
    selcom: SelcomFake, temp_plans: list[str]
) -> None:
    with SeededContext() as ctx:
        ah = _admin(ctx)
        tenant_id, owner = _tenant(ctx, name="Negotiated Co")
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=2))
        other_id, other_owner = _tenant(ctx, name="Someone Else")
        _subscription(ctx, other_id, trial_ends_in=timedelta(days=2))
        r = client.post(
            f"{ADMIN}/tenants/{tenant_id}/custom-plan",
            headers=ah,
            json={
                "label": "Partner 6 Months",
                "duration_months": 6,
                "price_tzs": 60000,
                "internal_note": "SECRET-NOTE board discount",
                "reason": REASON,
                "confirm": True,
            },
        )
        assert r.status_code == 200, r.text
        custom = r.json()["data"]["custom_plans"][0]
        temp_plans.append(custom["code"])
        assert custom["internal_note"] == "SECRET-NOTE board discount"

        mine = client.get(f"{BASE}/plans", headers=auth_header(user_id=owner)).json()["data"]
        assert custom["code"] in {p["code"] for p in mine}
        assert "SECRET-NOTE" not in str(mine)
        theirs = client.get(f"{BASE}/plans", headers=auth_header(user_id=other_owner)).json()
        assert custom["code"] not in {p["code"] for p in theirs["data"]}
        assert _pay(other_owner, plan=custom["code"]).status_code == 422

        _paid(ctx, selcom, owner, custom["code"])
        assert Decimal(
            _sql(
                ctx,
                "SELECT amount_tzs FROM public.platform_subscription_payments WHERE tenant_id = %s",
                (tenant_id,),
            )[0][0]
        ) == Decimal("60000")
        view = client.get(BASE, headers=auth_header(user_id=owner)).json()["data"]
        assert view["plan_label"] == "Partner 6 Months" and "SECRET-NOTE" not in str(view)
        feed = client.get(
            "/api/v1/workspace/notifications", headers=auth_header(user_id=owner)
        ).json()
        assert "SECRET-NOTE" not in str(feed) and REASON not in str(feed)


# ------------------------------------------------------------------ RBAC


_ADMIN_GETS = (
    "/overview",
    "/tenants",
    "/payments",
    "/payments/export.csv",
    "/revenue",
    "/plans",
)


def test_tenants_cannot_reach_any_platform_admin_subscription_api(selcom: SelcomFake) -> None:
    with SeededContext() as ctx:
        tenant_id, owner = _tenant(ctx)
        _subscription(ctx, tenant_id, trial_ends_in=timedelta(days=3))
        h = auth_header(user_id=owner)
        for path in _ADMIN_GETS:
            assert client.get(f"{ADMIN}{path}", headers=h).status_code == 403, path
        assert client.get(f"{ADMIN}/tenants/{tenant_id}", headers=h).status_code == 403
        posts = {
            "/extend": {"days": 30},
            "/activate": {"plan_code": "ANNUAL", "months": 12, "category": "TEST"},
            "/set-expiry": {"expiry": "2030-01-01"},
            "/change-plan": {"mode": "IMMEDIATE", "plan_code": "ANNUAL"},
        }
        for path, body in posts.items():
            r = client.post(
                f"{ADMIN}/tenants/{tenant_id}{path}",
                headers=h,
                json={**body, "reason": REASON, "confirm": True},
            )
            assert r.status_code == 403, path
        assert client.get(f"{ADMIN}/permissions", headers=h).json()["data"]["permissions"] == []
        assert _sub_row(ctx, tenant_id)["current_period_end"] is None


def test_platform_permissions_come_from_the_rbac_catalog(selcom: SelcomFake) -> None:
    """A narrower platform role gets exactly what the catalog grants it."""
    role = f"PSUP_{uuid4().hex[:8].upper()}"
    conn = _connect()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO public.roles (code, name, description) VALUES (%s, 'Support', 'test')",
            (role,),
        )
        cur.execute(
            "INSERT INTO public.role_permissions (role_id, permission_id) "
            "SELECT r.id, p.id FROM public.roles r, public.permissions p WHERE r.code = %s "
            "AND p.code IN ('platform_subscriptions.view', 'platform_subscriptions.manage')",
            (role,),
        )
    conn.commit()
    try:
        with SeededContext() as ctx:
            tenant_id, _ = _tenant(ctx)
            _subscription(ctx, tenant_id, paid_ends_in=timedelta(days=30))
            h = auth_header(user_id=ctx.new_user(role_code=role))
            perms = client.get(f"{ADMIN}/permissions", headers=h).json()["data"]["permissions"]
            assert perms == ["platform_subscriptions.manage", "platform_subscriptions.view"]
            assert client.get(f"{ADMIN}/tenants", headers=h).status_code == 200
            assert client.get(f"{ADMIN}/payments", headers=h).status_code == 403
            assert client.get(f"{ADMIN}/plans", headers=h).status_code == 403
            ext = client.post(
                f"{ADMIN}/tenants/{tenant_id}/extend",
                headers=h,
                json={"days": 7, "reason": REASON, "confirm": True},
            )
            assert ext.status_code == 200
            act = client.post(
                f"{ADMIN}/tenants/{tenant_id}/activate",
                headers=h,
                json={
                    "plan_code": "ANNUAL",
                    "months": 12,
                    "category": "TEST",
                    "reason": REASON,
                    "confirm": True,
                },
            )
            assert act.status_code == 403
            # Manage alone may not shorten paid time (override is required).
            short = client.post(
                f"{ADMIN}/tenants/{tenant_id}/set-expiry",
                headers=h,
                json={
                    "expiry": (date.today() + timedelta(days=3)).isoformat(),
                    "reason": REASON,
                    "confirm": True,
                    "acknowledge_shortening": True,
                },
            )
            assert short.status_code == 403
            # Super Admin holds all six.
            sa = client.get(f"{ADMIN}/permissions", headers=_admin(ctx)).json()["data"]
            assert len(sa["permissions"]) == 6
    finally:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.roles WHERE code = %s", (role,))
        conn.commit()
        conn.close()
