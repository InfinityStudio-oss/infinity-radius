"""Unified live sessions (hotspot + PPPoE from routers via the Network Agent)
and hotspot disconnect: real mapping, tenant isolation, honest setup state."""

from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.integrations.network_agent.client import NetworkAgentError
from app.integrations.network_agent.schemas import (
    DisconnectResult,
    HotspotActiveSession,
    PppActiveSession,
)
from app.main import app
from app.services import live_sessions as module
from app.services.live_sessions import parse_uptime
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext, _sync_dsn

client = TestClient(app)


class FakeAgent:
    def __init__(self) -> None:
        self.hotspot: dict[UUID, list[HotspotActiveSession]] = {}
        self.ppp: dict[UUID, list[PppActiveSession]] = {}
        self.down: set[UUID] = set()
        self.asked: list[UUID] = []
        self.disconnected: list[tuple[UUID, str]] = []


@pytest.fixture
def agent(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeAgent]:
    fake = FakeAgent()

    class Client:
        async def __aenter__(self) -> "Client":
            return self

        async def __aexit__(self, *a: object) -> None:
            return None

        async def get_active_hotspot_sessions(
            self, *, router_id: UUID
        ) -> list[HotspotActiveSession]:
            fake.asked.append(router_id)
            if router_id in fake.down:
                raise NetworkAgentError("unreachable")
            return fake.hotspot.get(router_id, [])

        async def get_active_ppp_sessions(self, *, router_id: UUID) -> list[PppActiveSession]:
            if router_id in fake.down:
                raise NetworkAgentError("unreachable")
            return fake.ppp.get(router_id, [])

        async def disconnect_hotspot_user(
            self, *, router_id: UUID, session_id: str
        ) -> DisconnectResult:
            fake.disconnected.append((router_id, session_id))
            return DisconnectResult(disconnected=True)

    monkeypatch.setattr(module, "NetworkAgentClient", Client)
    monkeypatch.setattr(module, "network_agent_configured", lambda: True)
    yield fake


def _tenant(ctx: SeededContext, role: str = "TENANT_ADMIN") -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant(name=f"ISP {uuid4().hex[:6]}")
    return tenant_id, auth_header(user_id=ctx.new_user(role_code=role, tenant_id=tenant_id))


def _seed(tenant_id: UUID, *, name: str = "Main MikroTik") -> dict[str, Any]:
    phone = f"2557{uuid4().int % 10**8:08d}"
    username = f"home{uuid4().hex[:8]}"
    with psycopg.connect(_sync_dsn(), autocommit=True) as conn:
        router = conn.execute(
            "INSERT INTO routers (tenant_id, name, wireguard_tunnel_ip) "
            "VALUES (%s, %s, %s) RETURNING id",
            (tenant_id, name, f"10.90.{uuid4().int % 250}.{uuid4().int % 250 + 2}"),
        ).fetchone()
        customer = conn.execute(
            "INSERT INTO customers (tenant_id, customer_number, first_name, last_name, phone) "
            "VALUES (%s, %s, 'Asha', 'Juma', %s) RETURNING id",
            (tenant_id, f"C{uuid4().hex[:10]}", phone),
        ).fetchone()
        package = conn.execute(
            "INSERT INTO packages (tenant_id, name, price_tzs, duration_minutes) "
            "VALUES (%s, 'Daily', 1000, 1440) RETURNING id",
            (tenant_id,),
        ).fetchone()
        assert router and customer and package
        sub = conn.execute(
            "INSERT INTO subscriptions (tenant_id, customer_id, package_id, status, "
            "activated_at, expires_at) "
            "VALUES (%s, %s, %s, 'ACTIVE', now(), now() + interval '1 day') RETURNING id",
            (tenant_id, customer[0], package[0]),
        ).fetchone()
        account = conn.execute(
            "INSERT INTO pppoe_accounts (tenant_id, customer_id, package_id, router_id, username, "
            "password_encrypted, status) VALUES (%s, %s, %s, %s, %s, 'x', 'ACTIVE') RETURNING id",
            (tenant_id, customer[0], package[0], router[0], username),
        ).fetchone()
    assert sub and account
    return {
        "router_id": router[0],
        "customer_id": customer[0],
        "subscription_id": sub[0],
        "account_id": account[0],
        "phone": phone,
        "username": username,
    }


def _live(headers: dict[str, str], **params: str) -> Any:
    return client.get("/api/v1/sessions/unified", headers=headers, params=params)


def test_parse_uptime() -> None:
    assert parse_uptime("1w2d3h4m5s") == 604800 + 2 * 86400 + 3 * 3600 + 4 * 60 + 5
    assert parse_uptime("45m") == 2700
    assert parse_uptime("1d02:03:04") == 86400 + 7384
    assert parse_uptime("00:00:09") == 9
    assert parse_uptime("soon") is None
    assert parse_uptime("5x") is None
    assert parse_uptime(None) is None


def test_setup_required_without_agent_or_routers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "network_agent_configured", lambda: False)
    with SeededContext() as ctx:
        _, headers = _tenant(ctx)
        data = _live(headers).json()["data"]
    assert data["state"] == "setup_required"
    assert data["missing"] == ["network_agent", "routers"]
    assert data["items"] == [] and data["can_disconnect"] is False


def test_hotspot_and_pppoe_rows_are_joined_to_real_records(agent: FakeAgent) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        ids = _seed(tenant_id)
        rid = ids["router_id"]
        agent.hotspot[rid] = [
            HotspotActiveSession(
                session_id="*1A",
                user=ids["phone"],
                address="10.5.50.20",
                mac_address="AA:BB:CC:00:11:22",
                uptime="1h30m",
                bytes_in=1000,
                bytes_out=5000,
            ),
            HotspotActiveSession(session_id="*1B", user="walk-in", uptime="5m"),
        ]
        agent.ppp[rid] = [
            PppActiveSession(
                session_id="*2",
                user=ids["username"],
                address="100.64.0.9",
                caller_id="DE:AD:BE:EF:00:01",
                uptime="2d",
            ),
            PppActiveSession(session_id="*3", user="someone-elses-user", uptime="1m"),
        ]
        response = _live(headers)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["state"] == "ok" and data["can_disconnect"] is True
    assert data["summary"] == {"total": 4, "hotspot": 2, "pppoe": 2}
    rows = {r["session_id"]: r for r in data["items"]}
    hs = rows["*1A"]
    assert hs["access_type"] == "hotspot"
    assert hs["customer_name"] == "Asha Juma"
    assert hs["package_name"] == "Daily"
    assert hs["subscription_id"] == str(ids["subscription_id"])
    assert hs["subscription_status"] == "ACTIVE"
    assert hs["duration_seconds"] == 5400
    assert (hs["bytes_in"], hs["bytes_out"]) == (1000, 5000)
    assert hs["mac_address"] == "AA:BB:CC:00:11:22"
    assert rows["*1B"]["customer_id"] is None  # not a known customer: never guessed
    ppp = rows["*2"]
    assert ppp["pppoe_account_id"] == str(ids["account_id"])
    assert ppp["bytes_in"] is None and ppp["bytes_out"] is None  # router doesn't report it
    assert ppp["duration_seconds"] == 172800
    assert rows["*3"]["customer_id"] is None and rows["*3"]["pppoe_account_id"] is None
    # Newest first: 5m, 1m sessions before the 2-day one.
    assert data["items"][-1]["session_id"] == "*2"


def test_other_tenants_routers_and_customers_never_leak(agent: FakeAgent) -> None:
    with SeededContext() as ctx:
        tenant_a, headers_a = _tenant(ctx)
        tenant_b, _ = _tenant(ctx)
        a = _seed(tenant_a)
        b = _seed(tenant_b)
        # B's customer's phone appears on A's router: still no B details.
        agent.hotspot[a["router_id"]] = [HotspotActiveSession(session_id="*9", user=b["phone"])]
        agent.ppp[a["router_id"]] = [PppActiveSession(session_id="*8", user=b["username"])]
        agent.hotspot[b["router_id"]] = [HotspotActiveSession(session_id="*7", user=b["phone"])]
        data = _live(headers_a).json()["data"]
        foreign_filter = _live(headers_a, router_id=str(b["router_id"])).json()["data"]
    assert b["router_id"] not in agent.asked
    assert {r["session_id"] for r in data["items"]} == {"*9", "*8"}
    assert all(r["customer_id"] is None for r in data["items"])
    assert foreign_filter["items"] == []


def test_unreachable_router_is_reported_and_others_still_shown(agent: FakeAgent) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        up = _seed(tenant_id, name="Up Router")
        down = _seed(tenant_id, name="Down Router")
        agent.down.add(down["router_id"])
        agent.hotspot[up["router_id"]] = [HotspotActiveSession(session_id="*1", user=up["phone"])]
        data = _live(headers).json()["data"]
    assert data["unreachable_routers"] == ["Down Router"]
    assert [r["router_name"] for r in data["items"]] == ["Up Router"]


def test_filters_and_view_only_roles(agent: FakeAgent) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        ids = _seed(tenant_id)
        agent.hotspot[ids["router_id"]] = [HotspotActiveSession(session_id="*1", user=ids["phone"])]
        agent.ppp[ids["router_id"]] = [PppActiveSession(session_id="*2", user=ids["username"])]
        only_ppp = _live(headers, access_type="pppoe").json()["data"]
        searched = _live(headers, search=ids["phone"][-6:]).json()["data"]
        bad = _live(headers, access_type="voip")
        care = auth_header(user_id=ctx.new_user(role_code="CUSTOMER_CARE", tenant_id=tenant_id))
        care_view = _live(care).json()["data"]
    assert [r["access_type"] for r in only_ppp["items"]] == ["pppoe"]
    assert {r["session_id"] for r in searched["items"]} == {"*1", "*2"}  # same customer
    assert bad.status_code == 422
    assert care_view["state"] == "ok" and care_view["can_disconnect"] is False


def test_hotspot_disconnect_is_checked_and_audited(agent: FakeAgent) -> None:
    with SeededContext() as ctx:
        tenant_a, headers_a = _tenant(ctx)
        tenant_b, _ = _tenant(ctx)
        a = _seed(tenant_a)
        b = _seed(tenant_b)
        url = "/api/v1/sessions/hotspot/disconnect"
        ok = client.post(
            url, headers=headers_a, json={"router_id": str(a["router_id"]), "session_id": "*1A"}
        )
        foreign = client.post(
            url, headers=headers_a, json={"router_id": str(b["router_id"]), "session_id": "*1"}
        )
        bad_id = client.post(
            url, headers=headers_a, json={"router_id": str(a["router_id"]), "session_id": "1; drop"}
        )
        care = auth_header(user_id=ctx.new_user(role_code="CUSTOMER_CARE", tenant_id=tenant_a))
        forbidden = client.post(
            url, headers=care, json={"router_id": str(a["router_id"]), "session_id": "*1"}
        )
        with psycopg.connect(_sync_dsn(), autocommit=True) as conn:
            audit = conn.execute(
                "SELECT count(*) FROM audit_logs WHERE tenant_id = %s "
                "AND action = 'hotspot.session_disconnected'",
                (tenant_a,),
            ).fetchone()
    assert ok.status_code == 200 and ok.json()["data"]["disconnected"] is True
    assert agent.disconnected == [(a["router_id"], "*1A")]
    assert foreign.status_code == 404
    assert bad_id.status_code == 422
    assert forbidden.status_code == 403
    assert audit and audit[0] == 1


def test_hotspot_disconnect_without_agent_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "network_agent_configured", lambda: False)
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        ids = _seed(tenant_id)
        response = client.post(
            "/api/v1/sessions/hotspot/disconnect",
            headers=headers,
            json={"router_id": str(ids["router_id"]), "session_id": "*1"},
        )
    assert response.status_code == 409
