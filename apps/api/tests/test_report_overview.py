"""Reports: real aggregates, Dar es Salaam day boundaries, gateway money
kept apart, tenant isolation and safe CSV export."""

import csv
import io
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.report_range import InvalidRangeError, resolve_range
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext

client = TestClient(app)


def _tx(
    ctx: SeededContext,
    tenant_id: UUID,
    *,
    amount: str,
    status: str = "COMPLETED",
    completed_at: datetime | None = None,
    tx_type: str = "CAPTIVE_PORTAL",
    provider: str = "SELCOM_COLLECTION",
    phone: str = "255712345678",
    reference: str | None = None,
) -> None:
    assert ctx._conn is not None
    when = completed_at or datetime.now(UTC)
    with ctx._conn.cursor() as cur:
        cur.execute(
            "INSERT INTO transactions (id, tenant_id, reference, amount, status, "
            "transaction_type, payment_provider, payer_phone, created_at, completed_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                uuid4(),
                tenant_id,
                reference or f"R-{uuid4().hex[:10]}",
                amount,
                status,
                tx_type,
                provider,
                phone,
                when,
                when if status == "COMPLETED" else None,
            ),
        )


def _finance(ctx: SeededContext) -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant()
    return tenant_id, auth_header(user_id=ctx.new_user(role_code="ACCOUNTANT", tenant_id=tenant_id))


def test_ranges_follow_dar_es_salaam_days() -> None:
    # 22:30 UTC on 3 Dec is 01:30 on 4 Dec in Dar es Salaam (UTC+3).
    now = datetime(2026, 12, 3, 22, 30, tzinfo=UTC)
    today = resolve_range("today", now=now)
    assert today.start_date == date(2026, 12, 4)
    assert today.start == datetime(2026, 12, 3, 21, 0, tzinfo=UTC)
    assert today.end == datetime(2026, 12, 4, 21, 0, tzinfo=UTC)
    assert resolve_range("yesterday", now=now).start_date == date(2026, 12, 3)
    assert resolve_range("7d", now=now).start_date == date(2026, 11, 28)
    assert resolve_range("month", now=now).start_date == date(2026, 12, 1)
    custom = resolve_range("custom", start=date(2026, 1, 1), end=date(2026, 1, 31))
    assert len(custom.days()) == 31
    for bad in (
        {"key": "custom"},
        {"key": "custom", "start": date(2026, 2, 1), "end": date(2026, 1, 1)},
        {"key": "custom", "start": date(2024, 1, 1), "end": date(2026, 1, 1)},
        {"key": "forever"},
    ):
        with pytest.raises(InvalidRangeError):
            resolve_range(
                str(bad["key"]),
                start=bad.get("start"),  # type: ignore[arg-type]
                end=bad.get("end"),  # type: ignore[arg-type]
            )


def test_overview_aggregates_only_verified_money_and_separates_gateways() -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _finance(ctx)
        _tx(ctx, tenant_id, amount="1000")
        _tx(ctx, tenant_id, amount="2500", tx_type="COLLECTION")
        _tx(ctx, tenant_id, amount="9999", status="FAILED")
        _tx(ctx, tenant_id, amount="7777", status="STK_SENT")
        _tx(ctx, tenant_id, amount="5555", status="REQUIRES_REVIEW")
        # Outside the 7-day window.
        _tx(ctx, tenant_id, amount="4000", completed_at=datetime.now(UTC) - timedelta(days=20))

        data = client.get(
            "/api/v1/reports/overview", headers=headers, params={"range": "7d"}
        ).json()["data"]
        revenue = data["revenue"]
        assert revenue["total"] == "3500.00"
        assert revenue["count"] == 2
        assert revenue["infinity_gateway"] == "3500.00"
        assert revenue["own_gateway"] == "0.00"
        assert revenue["captive_portal"] == "1000.00"
        assert revenue["manual_collections"] == "2500.00"
        assert len(revenue["daily"]) == 7
        assert sum(float(d["amount"]) for d in revenue["daily"]) == 3500.0
        assert data["payments"] == {
            "completed": 2,
            "pending": 1,
            "under_review": 1,
            "failed": 1,
        }
        assert data["gateways"] == [
            {"provider": "SELCOM_COLLECTION", "count": 2, "amount": "3500.00"}
        ]
        assert data["range"]["timezone"] == "Africa/Dar_es_Salaam"
        assert data["sessions"]["accounting_connected"] is False

        month = client.get(
            "/api/v1/reports/overview",
            headers=headers,
            params={
                "range": "custom",
                "start": (date.today() - timedelta(days=40)).isoformat(),
                "end": date.today().isoformat(),
            },
        ).json()["data"]
        assert month["revenue"]["total"] == "7500.00"


def test_reports_are_tenant_isolated() -> None:
    with SeededContext() as ctx:
        tenant_a, headers_a = _finance(ctx)
        tenant_b, headers_b = _finance(ctx)
        _tx(ctx, tenant_b, amount="50000")
        data = client.get("/api/v1/reports/overview", headers=headers_a).json()["data"]
        assert data["revenue"]["total"] == "0.00"
        assert data["payments"]["completed"] == 0
        export = client.get(
            "/api/v1/reports/export", headers=headers_a, params={"category": "payments"}
        )
        assert len(list(csv.reader(io.StringIO(export.text)))) == 1  # header only
        assert tenant_a != tenant_b


def test_csv_export_masks_phones_and_neutralizes_formulas() -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _finance(ctx)
        _tx(ctx, tenant_id, amount="1500", reference='=HYPERLINK("http://evil")')
        response = client.get(
            "/api/v1/reports/export",
            headers=headers,
            params={"category": "payments", "range": "today"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/csv")
        assert "attachment" in response.headers["content-disposition"]
        rows = list(csv.reader(io.StringIO(response.text)))
        assert rows[0][2] == "reference"
        assert rows[1][2].startswith("'=")
        assert "255712345678" not in response.text
        assert rows[1][8] == "25571****678"


def test_voucher_export_never_contains_codes() -> None:
    with SeededContext() as ctx:
        tenant_id, _ = _finance(ctx)
        admin = auth_header(user_id=ctx.new_user(role_code="TENANT_ADMIN", tenant_id=tenant_id))
        package_id = client.post(
            "/api/v1/packages",
            headers=admin,
            json={
                "name": "Daily",
                "price_tzs": "1000",
                "duration_minutes": 1440,
                "activation_type": "immediate",
                "status": "active",
            },
        ).json()["data"]["id"]
        client.post(
            "/api/v1/vouchers/batches",
            headers=admin,
            json={"package_id": package_id, "quantity": 3},
        )
        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute("SELECT code FROM offline_vouchers WHERE tenant_id = %s", (tenant_id,))
            codes = [r[0] for r in cur.fetchall()]
        export = client.get(
            "/api/v1/reports/export", headers=admin, params={"category": "vouchers"}
        ).text
        assert all(code not in export for code in codes)
        assert export.count("\n") == 4


def test_report_validation_and_access() -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _finance(ctx)
        assert (
            client.get(
                "/api/v1/reports/overview", headers=headers, params={"range": "custom"}
            ).status_code
            == 422
        )
        assert (
            client.get(
                "/api/v1/reports/export", headers=headers, params={"category": "secrets"}
            ).status_code
            == 422
        )
        tech = auth_header(
            user_id=ctx.new_user(role_code="NETWORK_TECHNICIAN", tenant_id=tenant_id)
        )
        assert client.get("/api/v1/reports/overview", headers=tech).status_code == 403
