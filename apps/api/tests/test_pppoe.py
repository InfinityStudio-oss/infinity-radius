"""PPPoE accounts: create (one-time password reveal), honest RADIUS sync
states, lifecycle (suspend/reactivate/renew/disable/expire), password
reset, disconnect and live sessions through the Network Agent, CSV export,
permissions, audit without secrets, and tenant isolation.

The RADIUS transports and the Network Agent are replaced by recording
fakes at the app.services.pppoe boundary (the local .env defines real agent
keys; these tests must never reach a real agent or router). The
direct-database transport's SQL is covered against the real local RADIUS
schema in test_radius_sync.py.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.integrations.network_agent.schemas import DisconnectResult, PppActiveSession
from app.main import app
from app.services import pppoe as pppoe_module
from app.services.radius_provisioning import RadiusUnavailableError
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext, _sync_dsn

client = TestClient(app)


class FakeRadius:
    def __init__(self) -> None:
        self.transport = "network_agent"
        self.fail = False
        self.provisioned: dict[str, dict[str, Any]] = {}
        self.revoked: list[str] = []
        self.disconnected: list[tuple[UUID, str]] = []
        self.active: dict[UUID, list[PppActiveSession]] = {}

    async def provision(self, **kwargs: Any) -> str:
        if self.transport == "unavailable" or self.fail:
            raise RadiusUnavailableError("down")
        self.provisioned[kwargs["username"]] = kwargs
        return self.transport

    async def revoke(self, *, username: str) -> str:
        if self.transport == "unavailable" or self.fail:
            raise RadiusUnavailableError("down")
        self.provisioned.pop(username, None)
        self.revoked.append(username)
        return self.transport


@pytest.fixture
def radius(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeRadius]:
    fake = FakeRadius()
    monkeypatch.setattr(pppoe_module, "provision_pppoe_access", fake.provision)
    monkeypatch.setattr(pppoe_module, "revoke_access", fake.revoke)
    monkeypatch.setattr(pppoe_module, "describe_transport", lambda: fake.transport)

    class FakeAgent:
        async def __aenter__(self) -> "FakeAgent":
            return self

        async def __aexit__(self, *a: object) -> None:
            return None

        async def disconnect_ppp_user(self, *, router_id: UUID, username: str) -> DisconnectResult:
            fake.disconnected.append((router_id, username))
            return DisconnectResult(disconnected=True)

        async def get_active_ppp_sessions(self, *, router_id: UUID) -> list[PppActiveSession]:
            return fake.active.get(router_id, [])

    monkeypatch.setattr(pppoe_module, "NetworkAgentClient", FakeAgent)
    yield fake


def _seed_network(tenant_id: UUID, *, tunnel_ip: str | None = "auto") -> dict[str, UUID]:
    if tunnel_ip == "auto":
        tunnel_ip = f"10.{uuid4().int % 200 + 20}.{uuid4().int % 250}.{uuid4().int % 250 + 2}"
    with psycopg.connect(_sync_dsn(), autocommit=True) as conn:
        customer = conn.execute(
            "INSERT INTO customers (tenant_id, customer_number, first_name, last_name, phone) "
            "VALUES (%s, %s, 'Asha', 'Juma', %s) RETURNING id",
            (tenant_id, f"C{uuid4().hex[:10]}", f"2557{uuid4().int % 10**8:08d}"),
        ).fetchone()
        package = conn.execute(
            "INSERT INTO packages (tenant_id, name, price_tzs, duration_minutes, "
            "download_speed_kbps, upload_speed_kbps) "
            "VALUES (%s, 'Home 10 Mbps', 50000, 43200, 10240, 5120) RETURNING id",
            (tenant_id,),
        ).fetchone()
        router = conn.execute(
            "INSERT INTO routers (tenant_id, name, wireguard_tunnel_ip) "
            "VALUES (%s, 'Main MikroTik', %s) RETURNING id",
            (tenant_id, tunnel_ip),
        ).fetchone()
    assert customer and package and router
    return {"customer_id": customer[0], "package_id": package[0], "router_id": router[0]}


def _tenant(ctx: SeededContext, role: str = "TENANT_ADMIN") -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant(name=f"ISP {uuid4().hex[:6]}")
    return tenant_id, auth_header(user_id=ctx.new_user(role_code=role, tenant_id=tenant_id))


def _create(headers: dict[str, str], ids: dict[str, UUID], **extra: Any) -> Any:
    body = {
        "customer_id": str(ids["customer_id"]),
        "package_id": str(ids["package_id"]),
        "router_id": str(ids["router_id"]),
        "username": extra.pop("username", f"asha{uuid4().hex[:6]}"),
        **extra,
    }
    return client.post("/api/v1/pppoe", headers=headers, json=body)


# --- create ---------------------------------------------------------------------------


def test_create_reveals_password_once_and_pins_radius_to_the_router(radius: FakeRadius) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        ids = _seed_network(tenant_id, tunnel_ip="10.77.0.9")
        response = _create(headers, ids, username="Asha.Home")
        assert response.status_code == 201, response.text
        data = response.json()["data"]
        password = data["password"]
        assert len(password) == 12
        account = data["account"]
        assert account["username"] == "asha.home"
        assert account["status"] == "ACTIVE"
        assert account["radius_sync_status"] == "synced"
        assert account["package_name"] == "Home 10 Mbps"
        # Expiry defaults to one package period.
        expires = datetime.fromisoformat(account["expires_at"])
        assert timedelta(days=29) < expires - datetime.now(UTC) <= timedelta(days=30)

        sent = radius.provisioned["asha.home"]
        assert sent["nas_source_ip"] == "10.77.0.9"
        assert sent["password"] == password
        assert sent["package_id"] == ids["package_id"]
        assert sent["expires_epoch"] == int(expires.timestamp())

        # Never readable again: not in the read, list or export.
        account_id = account["id"]
        for path in (f"/api/v1/pppoe/{account_id}", "/api/v1/pppoe", "/api/v1/pppoe/export.csv"):
            assert password not in client.get(path, headers=headers).text
        with psycopg.connect(_sync_dsn()) as conn:
            stored = conn.execute(
                "SELECT password_encrypted FROM pppoe_accounts WHERE id = %s", (account_id,)
            ).fetchone()
            audit = conn.execute(
                "SELECT string_agg(metadata::text, ' ') FROM audit_logs WHERE target_id = %s",
                (account_id,),
            ).fetchone()
        assert stored is not None and password not in stored[0]
        assert audit is not None and "asha.home" in audit[0] and password not in audit[0]


def test_usernames_are_validated_and_globally_unique(radius: FakeRadius) -> None:
    with SeededContext() as ctx:
        tenant_a, a = _tenant(ctx)
        tenant_b, b = _tenant(ctx)
        ids_a = _seed_network(tenant_a)
        ids_b = _seed_network(tenant_b)
        for bad in ("255712345678", "ab", "has space", "x;drop"):
            assert _create(a, ids_a, username=bad).status_code == 422, bad
        assert _create(a, ids_a, username="shared.name").status_code == 201
        clash = _create(b, ids_b, username="shared.name")
        assert clash.status_code == 409
        assert "taken" in clash.text and str(tenant_a) not in clash.text


def test_setup_required_is_reported_not_faked(radius: FakeRadius) -> None:
    radius.transport = "unavailable"
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        setup = client.get("/api/v1/pppoe/setup", headers=headers).json()["data"]
        assert setup == {
            "transport": "unavailable",
            "can_provision": False,
            "can_query_routers": False,
            "can_manage": True,
        }
        account = _create(headers, _seed_network(tenant_id)).json()["data"]["account"]
        assert account["status"] == "PENDING"
        assert account["radius_sync_status"] == "setup_required"
        assert radius.provisioned == {}
        sessions = client.get("/api/v1/pppoe/sessions", headers=headers).json()["data"]
        assert sessions["state"] == "setup_required"
        assert (
            client.post(f"/api/v1/pppoe/{account['id']}/disconnect", headers=headers).status_code
            == 409
        )

        # Once a transport exists, a resync really provisions it.
        radius.transport = "network_agent"
        synced = client.post(f"/api/v1/pppoe/{account['id']}/resync", headers=headers)
        assert synced.json()["data"]["status"] == "ACTIVE"
        assert synced.json()["data"]["radius_sync_status"] == "synced"


def test_router_without_a_tunnel_needs_setup(radius: FakeRadius) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        account = _create(headers, _seed_network(tenant_id, tunnel_ip=None)).json()["data"]
        assert account["account"]["radius_sync_status"] == "setup_required"
        assert account["account"]["radius_sync_error"] == "router_tunnel_missing"
        assert radius.provisioned == {}


def test_failed_sync_is_recorded_as_failed(radius: FakeRadius) -> None:
    radius.fail = True
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        account = _create(headers, _seed_network(tenant_id)).json()["data"]["account"]
        assert account["status"] == "PENDING"
        assert account["radius_sync_status"] == "failed"
        assert account["radius_sync_error"] == "radius_unreachable"


# --- lifecycle ---------------------------------------------------------------------------


def test_suspend_reactivate_renew_disable(radius: FakeRadius) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        account = _create(headers, _seed_network(tenant_id), username="musa.shop").json()["data"][
            "account"
        ]
        base = f"/api/v1/pppoe/{account['id']}"

        suspended = client.post(f"{base}/suspend", headers=headers, json={"reason": "Unpaid"})
        assert suspended.json()["data"]["status"] == "SUSPENDED"
        assert "musa.shop" not in radius.provisioned and radius.revoked == ["musa.shop"]

        active = client.post(f"{base}/reactivate", headers=headers).json()["data"]
        assert active["status"] == "ACTIVE" and "musa.shop" in radius.provisioned

        before = datetime.fromisoformat(active["expires_at"])
        renewed = client.post(f"{base}/renew", headers=headers).json()["data"]
        assert datetime.fromisoformat(renewed["expires_at"]) - before == timedelta(days=30)
        assert renewed["status"] == "ACTIVE"

        disabled = client.post(f"{base}/disable", headers=headers).json()["data"]
        assert disabled["status"] == "DISABLED" and "musa.shop" not in radius.provisioned
        assert client.post(f"{base}/renew", headers=headers).status_code == 409


def test_expiry_shows_immediately_and_the_sweep_revokes(radius: FakeRadius) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        past = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
        account = _create(headers, _seed_network(tenant_id), username="old.user").json()["data"][
            "account"
        ]
        client.patch(f"/api/v1/pppoe/{account['id']}", headers=headers, json={"expires_at": past})
        # Reads as expired before any sweep has run.
        read = client.get(f"/api/v1/pppoe/{account['id']}", headers=headers).json()["data"]
        assert read["status"] == "EXPIRED"
        filtered = client.get("/api/v1/pppoe?status=EXPIRED", headers=headers).json()["data"]
        assert [a["username"] for a in filtered] == ["old.user"]

        import asyncio

        from app.db.session import AsyncSessionLocal
        from app.services.pppoe import PppoeService

        async def sweep() -> dict[str, int]:
            async with AsyncSessionLocal() as db:
                result = await PppoeService(db).expire_due()
                await db.commit()
                return result

        result = asyncio.run(sweep())
        assert result["expired"] >= 1
        assert "old.user" in radius.revoked
        with psycopg.connect(_sync_dsn()) as conn:
            row = conn.execute(
                "SELECT status FROM pppoe_accounts WHERE id = %s", (account["id"],)
            ).fetchone()
        assert row == ("EXPIRED",)
        assert (
            client.post(f"/api/v1/pppoe/{account['id']}/reactivate", headers=headers).status_code
            == 409
        )


def test_expiry_sweep_route_needs_internal_auth() -> None:
    # Refused without a valid internal signature (503 when the internal key
    # is not configured at all: app.core.internal_auth fails closed).
    assert client.post("/api/v1/internal/pppoe/expire-due").status_code in (401, 403, 503)


def test_reset_password_returns_a_new_one_once(radius: FakeRadius) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        created = _create(headers, _seed_network(tenant_id), username="reset.me").json()["data"]
        account_id = created["account"]["id"]
        reset = client.post(
            f"/api/v1/pppoe/{account_id}/reset-password", headers=headers, json={}
        ).json()["data"]
        assert reset["password"] != created["password"]
        assert radius.provisioned["reset.me"]["password"] == reset["password"]
        chosen = client.post(
            f"/api/v1/pppoe/{account_id}/reset-password",
            headers=headers,
            json={"password": "Chosen-Pass-9"},
        )
        assert chosen.json()["data"]["password"] == "Chosen-Pass-9"
        assert (
            client.post(
                f"/api/v1/pppoe/{account_id}/reset-password",
                headers=headers,
                json={"password": "short"},
            ).status_code
            == 422
        )


# --- router operations ---------------------------------------------------------------------


def test_disconnect_and_live_sessions_go_through_the_agent(radius: FakeRadius) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        ids = _seed_network(tenant_id)
        account = _create(headers, ids, username="live.user").json()["data"]["account"]
        radius.active[ids["router_id"]] = [
            PppActiveSession(session_id="*1", user="live.user", address="10.0.0.5", uptime="2h"),
            # Another tenant's subscriber on a shared view must never leak.
            PppActiveSession(session_id="*2", user="someone.else", address="10.0.0.6"),
        ]
        live = client.get("/api/v1/pppoe/sessions", headers=headers).json()["data"]
        assert live["state"] == "ok"
        assert [s["username"] for s in live["sessions"]] == ["live.user"]
        assert live["sessions"][0]["account_id"] == account["id"]

        result = client.post(f"/api/v1/pppoe/{account['id']}/disconnect", headers=headers)
        assert result.json()["data"] == {"disconnected": True, "detail": None}
        assert radius.disconnected == [(ids["router_id"], "live.user")]


# --- list / export / permissions / isolation --------------------------------------------------


def test_search_and_csv_export(radius: FakeRadius) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        ids = _seed_network(tenant_id)
        _create(headers, ids, username="alpha.one")
        _create(headers, ids, username="beta.two")
        found = client.get("/api/v1/pppoe?search=alpha", headers=headers).json()
        assert [a["username"] for a in found["data"]] == ["alpha.one"]
        assert found["meta"]["total"] == 1
        by_name = client.get("/api/v1/pppoe?search=asha", headers=headers).json()["meta"]["total"]
        assert by_name == 2
        export = client.get("/api/v1/pppoe/export.csv", headers=headers)
        assert export.status_code == 200
        assert export.headers["content-type"].startswith("text/csv")
        lines = export.text.strip().splitlines()
        assert lines[0].startswith("username,customer,phone,package,router,status")
        assert len(lines) == 3


def test_permissions(radius: FakeRadius) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _tenant(ctx)
        ids = _seed_network(tenant_id)
        account = _create(headers, ids).json()["data"]["account"]
        tech = auth_header(
            user_id=ctx.new_user(role_code="NETWORK_TECHNICIAN", tenant_id=tenant_id)
        )
        assert _create(tech, ids).status_code == 201
        care = auth_header(user_id=ctx.new_user(role_code="CUSTOMER_CARE", tenant_id=tenant_id))
        assert client.get("/api/v1/pppoe", headers=care).status_code == 200
        assert client.get("/api/v1/pppoe/setup", headers=care).json()["data"]["can_manage"] is False
        for path in ("suspend", "disconnect", "reset-password", "renew", "disable"):
            response = client.post(f"/api/v1/pppoe/{account['id']}/{path}", headers=care, json={})
            assert response.status_code == 403, path
        assert _create(care, ids).status_code == 403
        cashier = auth_header(user_id=ctx.new_user(role_code="CASHIER", tenant_id=tenant_id))
        assert client.get("/api/v1/pppoe", headers=cashier).status_code == 403


def test_tenant_isolation(radius: FakeRadius) -> None:
    with SeededContext() as ctx:
        tenant_a, a = _tenant(ctx)
        tenant_b, b = _tenant(ctx)
        ids_a = _seed_network(tenant_a)
        ids_b = _seed_network(tenant_b)
        account = _create(a, ids_a, username="tenant.a.user").json()["data"]["account"]

        # B cannot see, change or operate A's account.
        assert client.get("/api/v1/pppoe", headers=b).json()["data"] == []
        assert client.get(f"/api/v1/pppoe/{account['id']}", headers=b).status_code == 404
        for path in ("suspend", "disconnect", "reset-password", "renew", "disable", "resync"):
            response = client.post(f"/api/v1/pppoe/{account['id']}/{path}", headers=b, json={})
            assert response.status_code == 404, path
        assert "tenant.a.user" not in client.get("/api/v1/pppoe/export.csv", headers=b).text

        # Nor attach A's customer, package or router to an account of its own.
        for key in ("customer_id", "package_id", "router_id"):
            mixed = {**ids_b, key: ids_a[key]}
            assert _create(b, mixed).status_code == 422, key
        mine = _create(b, ids_b).json()["data"]["account"]
        moved = client.patch(
            f"/api/v1/pppoe/{mine['id']}", headers=b, json={"router_id": str(ids_a["router_id"])}
        )
        assert moved.status_code == 422
