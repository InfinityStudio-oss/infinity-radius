"""Access points, router overview/detail, live sessions, the controller
SSRF guard and the Omada adapter's honesty."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app
from app.network_controllers.base import (
    Availability,
    ControllerCredentials,
    ControllerNotAvailableError,
)
from app.network_controllers.omada import OmadaControllerAdapter
from app.network_controllers.url_safety import UnsafeControllerUrlError, validate_controller_url
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext

client = TestClient(app)
APS = "/api/v1/access-points"


@pytest.fixture(autouse=True)
def _no_network_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    """The local .env defines Network Agent keys; these tests assert what
    the UI shows when no agent is deployed, so pin it to unset."""
    settings = get_settings()
    monkeypatch.setattr(settings, "network_agent_base_url", None)
    monkeypatch.setattr(settings, "network_agent_api_key", None)


def _tenant(ctx: SeededContext, role: str = "TENANT_ADMIN") -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant()
    return tenant_id, auth_header(user_id=ctx.new_user(role_code=role, tenant_id=tenant_id))


def _router(headers: dict[str, str], name: str = "Main Router") -> str:
    response = client.post("/api/v1/routers", headers=headers, json={"name": name})
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


# --- access points ----------------------------------------------------------


def test_new_access_point_is_never_shown_online() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        router_id = _router(headers)
        created = client.post(
            APS,
            headers=headers,
            json={
                "name": "Lobby AP",
                "vendor": "mikrotik",
                "management_type": "router_managed",
                "model": "cAP ax",
                "mac_address": "aa-bb-cc-dd-ee-01",
                "ip_address": "10.10.0.21",
                "router_id": router_id,
            },
        )
        assert created.status_code == 201, created.text
        ap = created.json()["data"]
        assert ap["status"] == "unknown"
        assert ap["sync_state"] == "setup_required"
        assert ap["client_count"] is None
        assert ap["last_seen_at"] is None
        assert ap["mac_address"] == "AA:BB:CC:DD:EE:01"
        assert ap["router_name"] == "Main Router"
        assert ap["radius_state"] == "not_configured"

        overview = client.get(APS, headers=headers).json()["data"]
        assert overview["summary"] == {
            "total": 1,
            "online": 0,
            "offline": 0,
            "unknown": 1,
            "active_clients": None,
            "pending_sync": 1,
        }
        vendors = {v["vendor"]: v for v in overview["vendors"]}
        assert vendors["tp_link_omada"]["live_status"] == "coming_soon"
        # No Network Agent deployed -> MikroTik live status needs setup.
        assert vendors["mikrotik"]["live_status"] == "setup_required"


def test_status_fields_cannot_be_written_by_a_tenant() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        body = {
            "name": "Fake AP",
            "vendor": "other",
            "management_type": "standalone",
            "status": "online",
            "client_count": 42,
        }
        assert client.post(APS, headers=headers, json=body).status_code == 422
        ap_id = client.post(
            APS,
            headers=headers,
            json={"name": "AP", "vendor": "other", "management_type": "standalone"},
        ).json()["data"]["id"]
        patch = client.patch(f"{APS}/{ap_id}", headers=headers, json={"status": "online"})
        assert patch.status_code == 422


def test_access_point_validation() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        cases: list[dict[str, Any]] = [
            {"name": "A", "vendor": "other", "management_type": "router_managed"},
            {"name": "A", "vendor": "mikrotik", "management_type": "router_managed"},
            {"name": "A", "vendor": "other", "management_type": "standalone", "mac_address": "zz"},
            {
                "name": "A",
                "vendor": "other",
                "management_type": "standalone",
                "ip_address": "999.1.1.1",
            },
            {"name": "A", "vendor": "cisco", "management_type": "standalone"},
        ]
        for body in cases:
            assert client.post(APS, headers=headers, json=body).status_code == 422, body


def test_duplicate_mac_is_a_conflict() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        body = {
            "name": "A",
            "vendor": "tp_link_omada",
            "management_type": "controller_managed",
            "mac_address": "AA:BB:CC:00:00:01",
        }
        assert client.post(APS, headers=headers, json=body).status_code == 201
        assert client.post(APS, headers=headers, json=body).status_code == 409


def test_access_points_are_tenant_isolated() -> None:
    with SeededContext() as ctx:
        _, mine = _tenant(ctx)
        _, theirs = _tenant(ctx)
        their_router = _router(theirs, "Their Router")
        ap_id = client.post(
            APS,
            headers=theirs,
            json={"name": "Theirs", "vendor": "other", "management_type": "standalone"},
        ).json()["data"]["id"]

        assert client.get(APS, headers=mine).json()["data"]["items"] == []
        assert client.get(f"{APS}/{ap_id}", headers=mine).status_code == 404
        assert client.patch(f"{APS}/{ap_id}", headers=mine, json={"name": "x"}).status_code == 404
        assert client.delete(f"{APS}/{ap_id}", headers=mine).status_code == 404
        # Cannot link an AP to another tenant's router.
        linked = client.post(
            APS,
            headers=mine,
            json={
                "name": "Mine",
                "vendor": "mikrotik",
                "management_type": "router_managed",
                "router_id": their_router,
            },
        )
        assert linked.status_code == 422


def test_only_network_staff_manage_access_points() -> None:
    with SeededContext() as ctx:
        tenant_id, _ = _tenant(ctx)
        cashier = auth_header(user_id=ctx.new_user(role_code="CASHIER", tenant_id=tenant_id))
        body = {"name": "A", "vendor": "other", "management_type": "standalone"}
        assert client.post(APS, headers=cashier, json=body).status_code == 403
        assert client.get(APS, headers=cashier).json()["data"]["can_manage"] is False
        tech = auth_header(
            user_id=ctx.new_user(role_code="NETWORK_TECHNICIAN", tenant_id=tenant_id)
        )
        assert client.post(APS, headers=tech, json=body).status_code == 201


def test_access_point_update_and_delete() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        ap_id = client.post(
            APS,
            headers=headers,
            json={"name": "Old", "vendor": "other", "management_type": "standalone"},
        ).json()["data"]["id"]
        updated = client.patch(
            f"{APS}/{ap_id}", headers=headers, json={"name": "New", "ip_address": "192.168.88.2"}
        ).json()["data"]
        assert updated["name"] == "New" and updated["ip_address"] == "192.168.88.2"
        assert updated["status"] == "unknown"
        assert client.delete(f"{APS}/{ap_id}", headers=headers).status_code == 204
        assert client.get(f"{APS}/{ap_id}", headers=headers).status_code == 404


# --- routers ----------------------------------------------------------------


def test_router_overview_reports_real_provisioning_state_only() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        router_id = _router(headers)
        overview = client.get("/api/v1/routers/overview", headers=headers).json()["data"]
        row = overview["items"][0]
        assert row["id"] == router_id
        assert row["status"] == "unknown"
        assert row["radius_state"] == "not_configured"
        assert row["hotspot_state"] == "not_configured"
        assert row["network_agent_state"] == "not_configured"
        # No accounting source -> "no data", not zero sessions.
        assert row["active_sessions"] is None
        assert overview["summary"]["accounting_connected"] is False
        assert overview["summary"]["online"] == 0

        detail = client.get(f"/api/v1/routers/{router_id}/detail", headers=headers).json()["data"]
        assert detail["router"]["id"] == router_id
        assert any(a["action"] == "router.created" for a in detail["activity"])


def test_router_detail_is_tenant_isolated() -> None:
    with SeededContext() as ctx:
        _, mine = _tenant(ctx)
        _, theirs = _tenant(ctx)
        router_id = _router(theirs)
        assert client.get(f"/api/v1/routers/{router_id}/detail", headers=mine).status_code == 404
        assert client.get("/api/v1/routers/overview", headers=mine).json()["data"]["items"] == []


# --- live sessions ----------------------------------------------------------


def _seed_sessions(ctx: SeededContext, tenant_id: UUID, router_id: str) -> dict[str, UUID]:
    """Writes accounting rows the way RADIUS accounting will: a customer,
    a device, a subscription and two sessions (one live, one closed)."""
    assert ctx._conn is not None
    ids = {k: uuid4() for k in ("customer", "device", "package", "sub", "live", "closed")}
    now = datetime.now(UTC)
    with ctx._conn.cursor() as cur:
        cur.execute(
            "INSERT INTO customers (id, tenant_id, customer_number, phone, first_name) "
            "VALUES (%s, %s, %s, '255712000111', 'Asha')",
            (ids["customer"], tenant_id, f"C-{ids['customer'].hex[:8]}"),
        )
        cur.execute(
            "INSERT INTO customer_devices (id, tenant_id, customer_id, mac_address) "
            "VALUES (%s, %s, %s, 'AA:BB:CC:11:22:33')",
            (ids["device"], tenant_id, ids["customer"]),
        )
        cur.execute(
            "INSERT INTO packages (id, tenant_id, name, price_tzs, duration_minutes) "
            "VALUES (%s, %s, 'Daily WiFi', 1000, 1440)",
            (ids["package"], tenant_id),
        )
        cur.execute(
            "INSERT INTO subscriptions (id, tenant_id, customer_id, package_id, status) "
            "VALUES (%s, %s, %s, %s, 'ACTIVE')",
            (ids["sub"], tenant_id, ids["customer"], ids["package"]),
        )
        cur.execute(
            "INSERT INTO user_sessions (id, tenant_id, subscription_id, customer_id, router_id, "
            "device_id, ip_address, bytes_in, bytes_out, started_at, status) "
            "VALUES (%s, %s, %s, %s, %s, %s, '10.5.0.20', 1000, 4000, %s, 'active')",
            (ids["live"], tenant_id, ids["sub"], ids["customer"], router_id, ids["device"],
             now - timedelta(minutes=30)),
        )
        cur.execute(
            "INSERT INTO user_sessions (id, tenant_id, customer_id, router_id, ip_address, "
            "started_at, ended_at, status) VALUES (%s, %s, %s, %s, '10.5.0.21', %s, %s, 'closed')",
            (ids["closed"], tenant_id, ids["customer"], router_id,
             now - timedelta(hours=3), now - timedelta(hours=2)),
        )
    return ids


def test_live_sessions_say_not_connected_when_no_accounting_exists() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        data = client.get("/api/v1/sessions/live", headers=headers).json()["data"]
        assert data["items"] == []
        assert data["summary"]["accounting_connected"] is False
        assert data["summary"]["data_source"] == "radius_accounting"


def test_live_sessions_enrich_filter_and_search() -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        router_id = _router(headers)
        ids = _seed_sessions(ctx, tenant_id, router_id)

        data = client.get("/api/v1/sessions/live", headers=headers).json()["data"]
        assert data["summary"] == {
            "active": 1,
            "closed": 1,
            "accounting_connected": True,
            "data_source": "radius_accounting",
        }
        live = next(r for r in data["items"] if r["id"] == str(ids["live"]))
        assert live["customer_name"] == "Asha"
        assert live["package_name"] == "Daily WiFi"
        assert live["router_name"] == "Main Router"
        assert live["mac_address"] == "AA:BB:CC:11:22:33"
        assert live["bytes_total"] == 5000
        assert 1700 <= live["duration_seconds"] <= 1900
        closed = next(r for r in data["items"] if r["id"] == str(ids["closed"]))
        assert closed["duration_seconds"] == 3600

        def ids_for(**params: Any) -> set[str]:
            got = client.get("/api/v1/sessions/live", headers=headers, params=params)
            assert got.status_code == 200, got.text
            return {r["id"] for r in got.json()["data"]["items"]}

        assert ids_for(state="active") == {str(ids["live"])}
        assert ids_for(state="closed") == {str(ids["closed"])}
        assert ids_for(package_id=str(ids["package"])) == {str(ids["live"])}
        assert ids_for(search="11:22:33") == {str(ids["live"])}
        assert ids_for(search="10.5.0.21") == {str(ids["closed"])}
        assert ids_for(search="255712000111") == {str(ids["live"]), str(ids["closed"])}
        assert ids_for(router_id=str(uuid4())) == set()
        assert client.get(
            "/api/v1/sessions/live", headers=headers, params={"state": "bogus"}
        ).status_code == 422

        overview = client.get("/api/v1/routers/overview", headers=headers).json()["data"]
        assert overview["items"][0]["active_sessions"] == 1


def test_live_sessions_are_tenant_isolated() -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        _seed_sessions(ctx, tenant_id, _router(headers))
        _, other = _tenant(ctx)
        data = client.get("/api/v1/sessions/live", headers=other).json()["data"]
        assert data["items"] == [] and data["summary"]["active"] == 0
        assert data["summary"]["accounting_connected"] is False


# --- controller architecture -----------------------------------------------


def _resolver(addresses: list[str]) -> Any:
    return lambda host, port: addresses


@pytest.mark.parametrize(
    "url,addresses",
    [
        ("http://controller.example", ["203.0.113.10"]),
        ("https://user:pw@controller.example", ["203.0.113.10"]),
        ("https://localhost:8043", ["127.0.0.1"]),
        ("https://controller.example", ["127.0.0.1"]),
        ("https://controller.example", ["10.0.0.5"]),
        ("https://controller.example", ["192.168.1.10"]),
        ("https://controller.example", ["169.254.169.254"]),
        ("https://controller.example", ["100.64.0.1"]),
        ("https://controller.example", ["::1"]),
        ("https://controller.example", ["::ffff:10.0.0.1"]),
        ("https://controller.example", ["fd00:ec2::254"]),
        # One bad answer among good ones is enough to refuse (DNS rebinding).
        ("https://controller.example", ["8.8.8.8", "10.1.1.1"]),
    ],
)
def test_ssrf_guard_blocks_internal_targets(url: str, addresses: list[str]) -> None:
    with pytest.raises(UnsafeControllerUrlError):
        validate_controller_url(url, resolver=_resolver(addresses))


def test_ssrf_guard_accepts_public_and_opted_in_private_targets() -> None:
    target = validate_controller_url(
        "https://omada.example.com:8043", resolver=_resolver(["8.8.8.8"])
    )
    assert target.port == 8043 and target.addresses == ("8.8.8.8",)
    # An approved private topology may opt in, but metadata stays blocked.
    validate_controller_url(
        "https://omada.lan", allow_private=True, resolver=_resolver(["10.8.0.2"])
    )
    with pytest.raises(UnsafeControllerUrlError):
        validate_controller_url(
            "https://omada.lan", allow_private=True, resolver=_resolver(["169.254.169.254"])
        )


def test_omada_adapter_never_pretends_to_work() -> None:
    adapter = OmadaControllerAdapter()
    assert adapter.availability is Availability.COMING_SOON
    creds = ControllerCredentials(
        base_url="https://omada.example.com", controller_id="x", client_id="y", client_secret="z"
    )
    with pytest.raises(ControllerNotAvailableError):
        asyncio.run(adapter.verify_controller(creds))
    with pytest.raises(ControllerNotAvailableError):
        asyncio.run(adapter.list_access_points(creds, site_id="s"))
