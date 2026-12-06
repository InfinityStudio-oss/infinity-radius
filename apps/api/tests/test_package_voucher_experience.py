"""Package units/access types and the voucher register (lifecycle, revoke,
print) — including tenant isolation on every new route."""

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.units import speed_to_kbps, validity_to_minutes
from app.main import app
from app.schemas.billing import PackageCreate, PackageUpdate
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext, _sync_dsn

client = TestClient(app)


def _tenant(ctx: SeededContext, role: str = "TENANT_ADMIN") -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant(name=f"ISP {uuid4().hex[:6]}")
    return tenant_id, auth_header(user_id=ctx.new_user(role_code=role, tenant_id=tenant_id))


def _package(headers: dict[str, str], **extra: Any) -> dict[str, Any]:
    body = {"name": "Monthly Unlimited", "price_tzs": "15000", **extra}
    response = client.post("/api/v1/packages", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


# --- units -------------------------------------------------------------------------


def test_validity_and_speed_units_normalise_to_minutes_and_kbps() -> None:
    assert validity_to_minutes(30, "days") == 43200
    assert validity_to_minutes(1, "months") == 43200
    assert validity_to_minutes(1, "weeks") == 10080
    assert validity_to_minutes(3, "hours") == 180
    # MikroTik reads "k" as 1,000 bit/s.
    assert speed_to_kbps(Decimal("5"), "mbps") == 5000
    assert speed_to_kbps(Decimal("1.5"), "mbps") == 1500
    assert speed_to_kbps(Decimal("1"), "gbps") == 1_000_000
    with pytest.raises(ValueError):
        speed_to_kbps(Decimal("0.0005"), "mbps")
    with pytest.raises(ValueError):
        validity_to_minutes(10, "months")  # fine
        validity_to_minutes(100, "months")  # over five years


def test_schema_refuses_both_raw_and_human_values() -> None:
    with pytest.raises(ValueError):
        PackageCreate.model_validate(
            {
                "name": "x",
                "price_tzs": "1",
                "duration_minutes": 60,
                "validity": {"value": 1, "unit": "hours"},
            }
        )


def test_update_changes_only_reports_sent_fields() -> None:
    update = PackageUpdate.model_validate({"download_speed": {"value": "10", "unit": "mbps"}})
    assert update.changes() == {"download_speed_kbps": 10000}
    cleared = PackageUpdate.model_validate({"bytes_limit": None, "name": None})
    assert cleared.changes() == {"bytes_limit": None}


# --- packages API --------------------------------------------------------------------


def test_create_package_with_human_units_and_default_access_types() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        data = _package(
            headers,
            validity={"value": 30, "unit": "days"},
            download_speed={"value": "5", "unit": "mbps"},
            upload_speed={"value": "2", "unit": "mbps"},
        )
    assert data["duration_minutes"] == 43200
    assert data["download_speed_kbps"] == 5000
    assert data["upload_speed_kbps"] == 2000
    assert data["access_types"] == ["hotspot", "voucher", "pppoe"]


def test_access_types_are_validated_and_canonical() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        empty = client.post(
            "/api/v1/packages",
            headers=headers,
            json={"name": "x", "price_tzs": "1", "access_types": []},
        )
        bogus = client.post(
            "/api/v1/packages",
            headers=headers,
            json={"name": "x", "price_tzs": "1", "access_types": ["radius"]},
        )
        ok = _package(headers, access_types=["pppoe", "hotspot", "pppoe"])
    assert empty.status_code == 422
    assert bogus.status_code == 422
    assert ok["access_types"] == ["hotspot", "pppoe"]


def test_patch_package_updates_and_clears_limits() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        pkg = _package(headers, bytes_limit=1_000_000_000)
        response = client.patch(
            f"/api/v1/packages/{pkg['id']}",
            headers=headers,
            json={
                "validity": {"value": 7, "unit": "days"},
                "bytes_limit": None,
                "status": "archived",
                "access_types": ["pppoe"],
            },
        )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["duration_minutes"] == 10080
    assert data["bytes_limit"] is None
    assert data["status"] == "archived"
    assert data["access_types"] == ["pppoe"]
    assert data["name"] == "Monthly Unlimited"


def test_patch_package_is_tenant_isolated_and_management_only() -> None:
    with SeededContext() as ctx:
        _, owner_a = _tenant(ctx)
        _, owner_b = _tenant(ctx)
        pkg = _package(owner_a)
        cross = client.patch(f"/api/v1/packages/{pkg['id']}", headers=owner_b, json={"name": "x"})
        tenant_a = UUID(pkg["tenant_id"])
        cashier = auth_header(user_id=ctx.new_user(role_code="CASHIER", tenant_id=tenant_a))
        forbidden = client.patch(
            f"/api/v1/packages/{pkg['id']}", headers=cashier, json={"name": "x"}
        )
    assert cross.status_code == 404
    assert forbidden.status_code == 403


def test_voucher_batch_refused_for_package_without_voucher_access() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        pkg = _package(headers, access_types=["pppoe"])
        response = client.post(
            "/api/v1/vouchers/batches",
            headers=headers,
            json={"package_id": pkg["id"], "quantity": 2},
        )
    assert response.status_code == 422


# --- vouchers ------------------------------------------------------------------------


def _batch(headers: dict[str, str], quantity: int = 3) -> tuple[dict[str, Any], dict[str, Any]]:
    pkg = _package(headers, validity={"value": 1, "unit": "days"})
    response = client.post(
        "/api/v1/vouchers/batches",
        headers=headers,
        json={"package_id": pkg["id"], "quantity": quantity, "prefix": "IB"},
    )
    assert response.status_code == 201, response.text
    return pkg, response.json()["data"]


def test_voucher_register_shows_lifecycle_and_package() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        pkg, _ = _batch(headers, quantity=2)
        response = client.get("/api/v1/vouchers/codes", headers=headers)
    assert response.status_code == 200
    rows = response.json()["data"]
    assert len(rows) == 2
    for row in rows:
        assert row["lifecycle"] == "AVAILABLE"
        assert row["package_name"] == pkg["name"]
        assert row["package_id"] == pkg["id"]
        assert row["customer_name"] is None


def test_redeemed_voucher_is_active_with_customer_and_expiry() -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        _batch(headers, quantity=1)
        code = client.get("/api/v1/vouchers/codes", headers=headers).json()["data"][0]["code"]
        with psycopg.connect(_sync_dsn(), autocommit=True) as conn:
            row = conn.execute(
                "INSERT INTO customers (tenant_id, customer_number, first_name, last_name, phone) "
                "VALUES (%s, %s, 'Asha', 'Juma', %s) RETURNING id",
                (tenant_id, f"C{uuid4().hex[:10]}", f"2557{uuid4().int % 10**8:08d}"),
            ).fetchone()
        assert row
        redeem = client.post(
            "/api/v1/vouchers/redeem",
            headers=headers,
            json={"code": code, "customer_id": str(row[0])},
        )
        assert redeem.status_code == 200, redeem.text
        listed = client.get("/api/v1/vouchers/codes", headers=headers).json()["data"][0]
    assert listed["lifecycle"] == "ACTIVE"
    assert listed["customer_name"] == "Asha Juma"
    assert listed["expires_at"] is not None


def test_revoke_only_available_vouchers_and_tenant_isolated() -> None:
    with SeededContext() as ctx:
        _, owner_a = _tenant(ctx)
        _, owner_b = _tenant(ctx)
        _batch(owner_a, quantity=1)
        voucher = client.get("/api/v1/vouchers/codes", headers=owner_a).json()["data"][0]
        cross = client.post(f"/api/v1/vouchers/codes/{voucher['id']}/revoke", headers=owner_b)
        first = client.post(f"/api/v1/vouchers/codes/{voucher['id']}/revoke", headers=owner_a)
        again = client.post(f"/api/v1/vouchers/codes/{voucher['id']}/revoke", headers=owner_a)
        listed = client.get("/api/v1/vouchers/codes", headers=owner_a).json()["data"][0]
    assert cross.status_code == 404
    assert first.status_code == 200
    assert first.json()["data"]["status"] == "VOID"
    assert again.status_code == 409
    assert listed["lifecycle"] == "REVOKED"


def test_print_batch_returns_only_available_codes_and_tenant_branding() -> None:
    with SeededContext() as ctx:
        _, owner_a = _tenant(ctx)
        _, owner_b = _tenant(ctx)
        pkg, batch = _batch(owner_a, quantity=3)
        codes = client.get("/api/v1/vouchers/codes", headers=owner_a).json()["data"]
        client.post(f"/api/v1/vouchers/codes/{codes[0]['id']}/revoke", headers=owner_a)
        cross = client.get(f"/api/v1/vouchers/batches/{batch['id']}/print", headers=owner_b)
        printed = client.get(f"/api/v1/vouchers/batches/{batch['id']}/print", headers=owner_a)
    assert cross.status_code == 404
    assert printed.status_code == 200
    data = printed.json()["data"]
    assert data["package_name"] == pkg["name"]
    assert data["duration_minutes"] == 1440
    assert data["tenant_name"].startswith("ISP ")
    printed_codes = {c["code"] for c in data["codes"]}
    assert len(printed_codes) == 2
    assert codes[0]["code"] not in printed_codes


def test_pppoe_only_package_is_not_offered_on_the_captive_portal() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        hotspot = _package(headers, name="Daily")
        _package(headers, name="Home fibre", access_types=["pppoe"])
        studio = client.get("/api/v1/captive-portal/studio", headers=headers)
    assert studio.status_code == 200, studio.text
    names = [p["name"] for p in studio.json()["data"]["packages"]]
    assert names == [hotspot["name"]]
