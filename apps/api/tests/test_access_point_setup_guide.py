"""Access point setup guide: built from real data only, never reveals the
RADIUS secret, refuses other tenants and non-network roles."""

from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.crypto import encrypt_secret
from app.main import app
from app.services import access_points as ap_module
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext, _sync_dsn

client = TestClient(app)
SECRET = "plain-radius-secret-never-shown"


@pytest.fixture
def agent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ap_module, "network_agent_configured", lambda: True)


def _tenant(ctx: SeededContext, role: str = "TENANT_ADMIN") -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant(name=f"ISP {uuid4().hex[:6]}")
    return tenant_id, auth_header(user_id=ctx.new_user(role_code=role, tenant_id=tenant_id))


def _router(tenant_id: UUID, *, ready: bool) -> tuple[UUID, str]:
    sealed = encrypt_secret(SECRET)
    with psycopg.connect(_sync_dsn(), autocommit=True) as conn:
        row = conn.execute(
            "INSERT INTO routers (tenant_id, name, wireguard_tunnel_ip, hotspot_network_cidr, "
            "hotspot_gateway_ip, hotspot_dns_servers, radius_secret_encrypted) "
            "VALUES (%s, 'Main MikroTik', %s, %s, %s, %s, %s) RETURNING id",
            (
                tenant_id,
                "10.90.0.7" if ready else None,
                "10.5.50.0/24" if ready else None,
                "10.5.50.1" if ready else None,
                "1.1.1.1, 8.8.8.8" if ready else None,
                sealed if ready else None,
            ),
        ).fetchone()
    assert row
    return row[0], sealed


def _ap(headers: dict[str, str], **body: Any) -> dict[str, Any]:
    payload = {"name": "Lobby AP", "vendor": "other", "management_type": "standalone", **body}
    response = client.post("/api/v1/access-points", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _guide(ap_id: str, headers: dict[str, str]) -> Any:
    return client.get(f"/api/v1/access-points/{ap_id}/setup-guide", headers=headers)


def test_guide_without_a_router_is_setup_required() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        ap = _ap(headers)
        response = _guide(ap["id"], headers)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["ready"] is False
    checks = {c["key"]: c["ok"] for c in data["checks"]}
    assert checks["router_linked"] is False
    assert checks["router_hotspot"] is False
    assert data["uplink"] is None
    assert data["router_commands"] is None
    assert data["authentication"]["shared_secret"] == "not_configured"
    assert data["authentication"]["nas_address"] is None


def test_ready_guide_has_real_settings_and_never_the_secret(agent: None) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        router_id, sealed = _router(tenant_id, ready=True)
        ap = _ap(headers, router_id=str(router_id), mac_address="aa-bb-cc-dd-ee-ff")
        response = _guide(ap["id"], headers)
    assert response.status_code == 200, response.text
    assert SECRET not in response.text
    assert sealed not in response.text
    data = response.json()["data"]
    assert data["ready"] is True
    assert data["uplink"] == {
        "router_id": str(router_id),
        "router_name": "Main MikroTik",
        "bridge_interface": "bridge-hotspot",
        "client_network": "10.5.50.0/24",
        "gateway_ip": "10.5.50.1",
        "dns_servers": "1.1.1.1, 8.8.8.8",
    }
    auth = data["authentication"]
    assert auth == {
        "mode": "router_hotspot_radius",
        "nas_router_name": "Main MikroTik",
        "nas_address": "10.90.0.7",
        "auth_port": 1812,
        "accounting_port": 1813,
        "shared_secret": "configured",
    }
    assert data["router_commands"] == (
        "/ip/hotspot/ip-binding add mac-address=AA:BB:CC:DD:EE:FF "
        'type=bypassed comment="Infinity Billing AP: Lobby AP"'
    )


def test_router_command_comment_cannot_inject_routeros(agent: None) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        router_id, _ = _router(tenant_id, ready=True)
        ap = _ap(
            headers,
            name='Evil" ; /system reset-configuration $(x)',
            router_id=str(router_id),
            mac_address="AA:BB:CC:DD:EE:01",
        )
        command = _guide(ap["id"], headers).json()["data"]["router_commands"]
    assert command.count('"') == 2
    assert ";" not in command and "$" not in command
    assert command.endswith('comment="Infinity Billing AP: Evil  system reset-configuration x"')


def test_missing_mac_is_advisory_only(agent: None) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        router_id, _ = _router(tenant_id, ready=True)
        ap = _ap(headers, router_id=str(router_id))
        data = _guide(ap["id"], headers).json()["data"]
    checks = {c["key"]: (c["ok"], c["blocking"]) for c in data["checks"]}
    assert checks["mac_recorded"] == (False, False)
    assert data["ready"] is True
    assert data["router_commands"] is None


def test_router_without_hotspot_or_radius_is_not_ready(agent: None) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        router_id, _ = _router(tenant_id, ready=False)
        ap = _ap(headers, router_id=str(router_id), mac_address="AA:BB:CC:DD:EE:02")
        data = _guide(ap["id"], headers).json()["data"]
    checks = {c["key"]: c["ok"] for c in data["checks"]}
    assert checks == {
        "router_linked": True,
        "router_hotspot": False,
        "router_radius": False,
        "network_agent": True,
        "mac_recorded": True,
    }
    assert data["ready"] is False
    assert data["router_commands"] is None


def test_guide_is_tenant_isolated_and_network_staff_only() -> None:
    with SeededContext() as ctx:
        tenant_a, owner_a = _tenant(ctx)
        _, owner_b = _tenant(ctx)
        ap = _ap(owner_a)
        cross = _guide(ap["id"], owner_b)
        care = auth_header(user_id=ctx.new_user(role_code="CUSTOMER_CARE", tenant_id=tenant_a))
        forbidden = _guide(ap["id"], care)
        tech = auth_header(user_id=ctx.new_user(role_code="NETWORK_TECHNICIAN", tenant_id=tenant_a))
        allowed = _guide(ap["id"], tech)
    assert cross.status_code == 404
    assert forbidden.status_code == 403
    assert allowed.status_code == 200
