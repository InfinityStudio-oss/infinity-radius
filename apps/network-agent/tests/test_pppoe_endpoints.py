"""PPPoE support on the agent: /ppp/active listing and disconnect (RouterOS
API calls monkeypatched at the mikrotik_client boundary, like the hotspot
tests), and /radius/pppoe-user, which must pin the subscriber to its own
router's source address and to PPP. The RADIUS database is replaced by a
recording fake cursor; no real database or router is touched."""

import json
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.router_registry import RouterConnection, get_router_registry
from app.main import app
from app.schemas.mikrotik import DisconnectResult, PppActiveSession
from app.services import mikrotik_client, radius_provisioning
from tests.signing_helpers import sign

CURRENT_KEY = "test-agent-key-current"
ROUTER_ID = uuid4()
_CONNECTION = RouterConnection(router_id=ROUTER_ID, host="10.90.0.2", username="a", password="p")


class _Registry:
    def resolve(self, router_id: UUID) -> RouterConnection | None:
        return _CONNECTION if router_id == ROUTER_ID else None


@pytest.fixture(autouse=True)
def _registry() -> Iterator[None]:
    app.dependency_overrides[get_router_registry] = lambda: _Registry()
    yield
    app.dependency_overrides.pop(get_router_registry, None)


client = TestClient(app)


def _post(path: str, payload: dict[str, Any]) -> Any:
    body = json.dumps(payload).encode()
    headers = sign(key=CURRENT_KEY, method="POST", path=path, body=body)
    headers["Content-Type"] = "application/json"
    return client.post(path, content=body, headers=headers)


def test_lists_active_ppp_sessions(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(conn: RouterConnection) -> list[PppActiveSession]:
        assert conn is _CONNECTION
        return [PppActiveSession(session_id="*1", user="asha.home", service="pppoe", uptime="1h")]

    monkeypatch.setattr(mikrotik_client, "get_active_ppp_sessions", fake)
    path = f"/routers/{ROUTER_ID}/ppp/active"
    response = client.get(path, headers=sign(key=CURRENT_KEY, method="GET", path=path))
    assert response.status_code == 200
    assert response.json()[0]["user"] == "asha.home"


def test_ppp_disconnect_by_username(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    async def fake(conn: RouterConnection, username: str) -> DisconnectResult:
        seen.append(username)
        return DisconnectResult(disconnected=True)

    monkeypatch.setattr(mikrotik_client, "disconnect_ppp_user", fake)
    response = _post(f"/routers/{ROUTER_ID}/ppp/disconnect", {"username": "asha.home"})
    assert response.status_code == 200
    assert response.json()["disconnected"] is True
    assert seen == ["asha.home"]


def test_ppp_disconnect_rejects_unsafe_usernames() -> None:
    response = _post(f"/routers/{ROUTER_ID}/ppp/disconnect", {"username": "x; /system reset"})
    assert response.status_code == 422


def test_ppp_routes_require_a_signature() -> None:
    assert client.get(f"/routers/{ROUTER_ID}/ppp/active").status_code in (401, 403)


class _Cursor:
    def __init__(self, log: list[tuple[str, tuple[Any, ...]]]) -> None:
        self.log = log

    def execute(self, query: Any, params: tuple[Any, ...] = ()) -> None:
        self.log.append((str(query), params))

    def __enter__(self) -> "_Cursor":
        return self

    def __exit__(self, *a: object) -> None:
        return None


class _Conn:
    def __init__(self) -> None:
        self.log: list[tuple[str, tuple[Any, ...]]] = []
        self.committed = False

    def cursor(self) -> _Cursor:
        return _Cursor(self.log)

    def commit(self) -> None:
        self.committed = True

    def __enter__(self) -> "_Conn":
        return self

    def __exit__(self, *a: object) -> None:
        return None


def test_pppoe_user_is_pinned_to_its_router_and_to_ppp(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = _Conn()
    monkeypatch.setattr(radius_provisioning, "_connect", lambda: conn)
    package = str(uuid4())
    response = _post(
        "/radius/pppoe-user",
        {
            "username": "asha.home",
            "package_id": package,
            "password": "s3cret-pass",
            "nas_source_ip": "10.90.0.7",
            "expires_epoch": 1767225600,
        },
    )
    assert response.status_code == 200, response.text
    inserted = [p for q, p in conn.log if q.startswith("INSERT INTO radcheck")]
    attributes = {(p[1], p[2], p[3]) for p in inserted}
    assert ("Packet-Src-IP-Address", "==", "10.90.0.7") in attributes
    assert ("Framed-Protocol", "==", "PPP") in attributes
    assert ("Expiration", ":=", "1767225600") in attributes
    assert ("Cleartext-Password", ":=", "s3cret-pass") in attributes
    # Every old check row is replaced, not appended to.
    assert conn.log[0][0].startswith("DELETE FROM radcheck WHERE username")
    groups = [p for q, p in conn.log if "INSERT INTO radusergroup" in q]
    assert groups == [("asha.home", f"pkg_{package}")]
    assert conn.committed


def test_pppoe_user_rejects_a_non_ip_nas_and_phone_like_usernames(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(radius_provisioning, "_connect", lambda: _Conn())
    base = {"package_id": str(uuid4()), "password": "s3cret-pass", "expires_epoch": None}
    assert (
        _post(
            "/radius/pppoe-user", {**base, "username": "asha.home", "nas_source_ip": "evil.example"}
        ).status_code
        == 422
    )
    assert (
        _post(
            "/radius/pppoe-user", {**base, "username": "255712345678", "nas_source_ip": "10.90.0.7"}
        ).status_code
        == 422
    )
