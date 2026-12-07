"""Security hardening (2026-12-06 audit): input bounds, injection-safe
generated configs, request body cap, trusted client IP, per-flow abuse
limits, log redaction, and the payouts IDOR matrix."""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.core import client_ip as client_ip_module
from app.core.config import get_settings
from app.core.enums import LedgerDirection, WalletBucket
from app.core.errors import RateLimitedError
from app.core.redaction import REDACTED, redact, redact_event, scrub_text
from app.db.session import AsyncSessionLocal
from app.main import app
from app.middleware.body_limit import MAX_REQUEST_BODY_BYTES
from app.services import abuse_limits
from app.services.wallet import WalletService
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext

client = TestClient(app)


def _tenant_admin(ctx: SeededContext) -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant()
    user_id = ctx.new_user(role_code="TENANT_ADMIN", tenant_id=tenant_id)
    return tenant_id, auth_header(user_id=user_id)


# --- input validation --------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "",
        "   ",
        "x" * 101,
        "Main\nAllowedIPs = 0.0.0.0/0",
        "Main\r\nsecret = attacker",
        "tab\tseparated",
        "line separator",
        "nul\x00byte",
    ],
)
def test_router_name_must_be_one_bounded_line(name: str) -> None:
    with SeededContext() as ctx:
        _, headers = _tenant_admin(ctx)
        response = client.post("/api/v1/routers", headers=headers, json={"name": name})
    assert response.status_code == 422


def test_router_name_is_trimmed_and_normal_names_still_work() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant_admin(ctx)
        response = client.post(
            "/api/v1/routers", headers=headers, json={"name": "  Kariakoo Main (Floor 2)  "}
        )
    assert response.status_code == 201
    assert response.json()["data"]["name"] == "Kariakoo Main (Floor 2)"


def test_generated_server_configs_never_embed_the_raw_router_name() -> None:
    """Routers created before validation existed can still carry any name.
    The WireGuard [Peer] and FreeRADIUS client blocks go into the SHARED
    Network VPS config, so they must stay inert whatever the name is."""
    with SeededContext() as ctx:
        _, headers = _tenant_admin(ctx)
        router_id = client.post("/api/v1/routers", headers=headers, json={"name": "Legacy"}).json()[
            "data"
        ]["id"]
        hostile = "evil {\n}\n[Peer]\nAllowedIPs = 0.0.0.0/0\nclient x {"
        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute("UPDATE public.routers SET name = %s WHERE id = %s", (hostile, router_id))

        wg = client.post(f"/api/v1/routers/{router_id}/provisioning/wireguard", headers=headers)
        assert wg.status_code == 200, wg.text
        radius = client.post(f"/api/v1/routers/{router_id}/provisioning/radius", headers=headers)
        assert radius.status_code == 200, radius.text

    peer = wg.json()["data"]["server_peer_block"]
    nas = radius.json()["data"]["nas_client_block"]
    tunnel_ip = wg.json()["data"]["tunnel_ip"]
    rid = UUID(router_id).hex

    def config_lines(block: str) -> list[str]:
        return [line for line in block.splitlines() if not line.lstrip().startswith("#")]

    # Every name-bearing line is a single comment line; config lines are fixed.
    assert config_lines(peer) == [
        "[Peer]",
        config_lines(peer)[1],  # PublicKey = <generated>
        f"AllowedIPs = {tunnel_ip}/32",
    ]
    assert config_lines(peer)[1].startswith("PublicKey = ")
    assert config_lines(nas)[0] == f"client ib-{rid} {{"
    assert f"    shortname  = ib-{rid}" in config_lines(nas)
    assert config_lines(nas)[-1] == "}"
    assert sum(line.count("{") for line in config_lines(nas)) == 1
    for block in (peer, nas):
        assert not any("evil" in line for line in config_lines(block))


@pytest.mark.parametrize(
    "price,ok",
    [("-5", False), ("1e30", False), ("10.005", False), ("0", True), ("1500.50", True)],
)
def test_package_price_is_non_negative_and_fits_the_column(price: str, ok: bool) -> None:
    with SeededContext() as ctx:
        _, headers = _tenant_admin(ctx)
        response = client.post(
            "/api/v1/packages",
            headers=headers,
            json={"name": f"P {price}", "price_tzs": price, "duration_minutes": 60},
        )
    assert (response.status_code == 201) is ok, response.text


@pytest.mark.parametrize("amount", ["0", "-100", "1e20", "10.001", "NaN", "Infinity"])
def test_collection_amount_must_be_a_positive_bounded_decimal(amount: str) -> None:
    with SeededContext() as ctx:
        _, headers = _tenant_admin(ctx)
        response = client.post(
            "/api/v1/collections",
            headers=headers,
            json={"amount": amount, "phone": "0712345678"},
        )
    assert response.status_code == 422


def test_oversized_free_text_is_rejected_not_stored() -> None:
    with SeededContext() as ctx:
        _, headers = _tenant_admin(ctx)
        notes = client.post(
            "/api/v1/customers",
            headers=headers,
            json={"first_name": "A", "phone": "0712345678", "notes": "n" * 2001},
        )
        location = client.post(
            "/api/v1/locations", headers=headers, json={"name": "L", "address": "a" * 256}
        )
    assert notes.status_code == 422
    assert location.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {"router": "t" * 2049},
        {"router": "token", "mac_address": "x" * 41},
        {"router": "line\nbreak"},
    ],
)
def test_public_captive_session_input_is_bounded(payload: dict[str, str]) -> None:
    response = client.post("/api/v1/public/captive-portal/session", json=payload)
    assert response.status_code == 422


def test_sql_injection_text_in_search_is_inert() -> None:
    with SeededContext() as ctx_a, SeededContext() as ctx_b:
        _, headers_a = _tenant_admin(ctx_a)
        _, headers_b = _tenant_admin(ctx_b)
        client.post(
            "/api/v1/customers",
            headers=headers_b,
            json={"first_name": "Victim", "phone": "0712000111"},
        )
        for probe in ["' OR 1=1 --", "%' OR '1'='1", "'; DROP TABLE customers; --", "%_%"]:
            response = client.get("/api/v1/customers", headers=headers_a, params={"search": probe})
            assert response.status_code in (200, 422), response.text
            if response.status_code == 200:
                assert response.json()["data"] == []
        oversized = client.get("/api/v1/customers", headers=headers_a, params={"search": "a" * 201})
        assert oversized.status_code == 422


# --- request body cap ---------------------------------------------------------


def test_declared_oversized_body_gets_413_with_security_headers() -> None:
    response = client.post(
        "/api/v1/public/contact",
        content=b"{" + b" " * (MAX_REQUEST_BODY_BYTES + 1) + b"}",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_streamed_oversized_body_is_refused() -> None:
    def chunks():  # no Content-Length: sent chunked
        for _ in range(5):
            yield b" " * (MAX_REQUEST_BODY_BYTES // 4)

    response = client.post(
        "/api/v1/public/contact", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert response.status_code in (400, 413)


# --- client IP ---------------------------------------------------------------


def _scope(headers: dict[str, str], peer: str = "10.0.0.9") -> dict[str, object]:
    return {
        "type": "http",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": (peer, 1234),
    }


def test_client_ip_uses_the_proxy_header_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "environment", "production")
    monkeypatch.setattr(get_settings(), "client_ip_header", None)
    scope = _scope({"X-Real-IP": "197.250.1.2"})
    assert client_ip_module.client_ip_from_scope(scope) == "197.250.1.2"  # type: ignore[arg-type]


def test_client_ip_ignores_a_malformed_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "environment", "production")
    monkeypatch.setattr(get_settings(), "client_ip_header", None)
    scope = _scope({"X-Real-IP": "not-an-ip; DROP"})
    assert client_ip_module.client_ip_from_scope(scope) == "10.0.0.9"  # type: ignore[arg-type]


def test_client_ip_ignores_the_header_in_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "environment", "development")
    monkeypatch.setattr(get_settings(), "client_ip_header", None)
    scope = _scope({"X-Real-IP": "197.250.1.2"})
    assert client_ip_module.client_ip_from_scope(scope) == "10.0.0.9"  # type: ignore[arg-type]


# --- abuse limits ----------------------------------------------------------


@pytest.fixture
def limits_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "abuse_limits_enabled", True)
    # Per-test unique client IPs, so counters from other runs never collide.
    monkeypatch.setattr(get_settings(), "client_ip_header", "X-Real-IP")


def _ip() -> str:
    return f"203.0.113.{uuid.uuid4().int % 250 + 1}"


def test_resend_verification_is_limited_per_email_without_revealing_existence(
    limits_on: None,
) -> None:
    email = f"nobody-{uuid.uuid4().hex}@example.com"
    statuses = [
        client.post(
            "/api/v1/onboarding/resend-verification-email",
            json={"email": email},
            headers={"X-Real-IP": _ip()},
        ).status_code
        for _ in range(abuse_limits.RESEND_PER_EMAIL.limit + 1)
    ]
    assert statuses[:-1] == [200] * abuse_limits.RESEND_PER_EMAIL.limit
    assert statuses[-1] == 429


def _attempts(limit: abuse_limits.Limit, subject: str, count: int) -> list[int]:
    """Runs `count` attempts in ONE event loop with a fresh Redis client
    (the module caches a client bound to the loop that created it)."""

    async def run() -> list[int]:
        abuse_limits._client = None
        statuses = []
        for _ in range(count):
            try:
                await abuse_limits.enforce((limit, subject), message="x")
                statuses.append(200)
            except RateLimitedError as exc:
                statuses.append(exc.status_code)
        abuse_limits._client = None
        return statuses

    return asyncio.run(run())


def test_signup_is_refused_once_the_email_budget_is_spent(limits_on: None) -> None:
    """The limit runs before any account work: nothing is created."""
    from tests.test_onboarding import _valid_payload

    payload = _valid_payload()
    email = str(payload["work_email"])
    limit = abuse_limits.SIGNUP_PER_EMAIL
    assert _attempts(limit, abuse_limits.email_key(email), limit.limit) == [200] * limit.limit
    abuse_limits._client = None

    response = client.post(
        "/api/v1/onboarding/register", json=payload, headers={"X-Real-IP": _ip()}
    )
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "rate_limited"
    assert response.headers["retry-after"] == str(limit.window_seconds)
    with SeededContext() as ctx:
        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM auth.users WHERE email = %s", (email,))
            row = cur.fetchone()
    assert row is not None and row[0] == 0


def test_resend_verification_is_limited_per_ip(limits_on: None) -> None:
    limit = abuse_limits.RESEND_PER_IP
    statuses = _attempts(limit, f"ip-{uuid.uuid4().hex}", limit.limit + 1)
    assert statuses == [200] * limit.limit + [429]


def test_sms_test_sends_are_limited_per_tenant(limits_on: None) -> None:
    limit = abuse_limits.SMS_TEST_PER_TENANT
    statuses = _attempts(limit, str(uuid.uuid4()), limit.limit + 1)
    assert statuses == [200] * limit.limit + [429]
    # Another tenant's budget is untouched.
    assert _attempts(limit, str(uuid.uuid4()), 1) == [200]


def test_limits_are_off_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "abuse_limits_enabled", False)
    limit = abuse_limits.SMS_TEST_PER_TENANT
    assert set(_attempts(limit, str(uuid.uuid4()), limit.limit + 5)) == {200}


def test_email_keys_hold_no_personal_data() -> None:
    key = abuse_limits.email_key("Someone@Example.com ")
    assert "someone" not in key and "@" not in key
    assert key == abuse_limits.email_key("someone@example.com")


# --- log redaction -----------------------------------------------------------


def test_redaction_masks_secret_keys_at_any_depth() -> None:
    event = redact_event(
        None,
        "info",
        {
            "event": "call",
            "headers": {"Authorization": "Bearer abc", "Cookie": "sb=1", "x-request-id": "r"},
            "credentials": {"api_key": "k", "client_secret": "s"},
            "payload": [{"password": "p", "phone": "255712345678"}],
            "api_token": "t",
            "tenant_id": "tenant",
            "input_tokens": 12,
        },
    )
    assert event["headers"]["Authorization"] == REDACTED
    assert event["headers"]["Cookie"] == REDACTED
    assert event["headers"]["x-request-id"] == "r"
    assert event["credentials"] == REDACTED
    assert event["payload"][0]["password"] == REDACTED
    assert event["api_token"] == REDACTED
    assert event["tenant_id"] == "tenant"
    assert event["input_tokens"] == 12


def test_redaction_scrubs_secrets_formatted_into_text() -> None:
    text = scrub_text(
        "GET https://p.example/x?api_key=SECRET&page=2 Authorization: Bearer sk-live-abcdefghij "
        "token eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlLXZhbHVl"
    )
    assert "SECRET" not in text
    assert "sk-live-abcdefghij" not in text
    assert "eyJzdWIiOiIxMjM0NTY3ODkwIn0" not in text
    assert "page=2" in text
    assert redact(("password=x", 3)) == ("password=[REDACTED]", 3)


# --- IDOR: payouts -------------------------------------------------------------


async def _credit(tenant_id: UUID, actor_id: UUID, amount: str) -> None:
    async with AsyncSessionLocal() as db:
        await WalletService(db).create_adjustment(
            tenant_id=tenant_id,
            wallet_bucket=WalletBucket.AVAILABLE,
            direction=LedgerDirection.CREDIT,
            amount=Decimal(amount),
            reason="test setup",
            actor_id=actor_id,
        )
        await db.commit()


def _payout_tenant(ctx: SeededContext, admin_id: UUID) -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant()
    owner = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
    ctx.new_settlement_config(tenant_id=tenant_id)
    ctx.new_tenant_feature_flags(tenant_id=tenant_id, payout_enabled=True)
    ctx.new_tenant_verification(tenant_id=tenant_id, status="APPROVED", email_verified=True)
    asyncio.run(_credit(tenant_id, admin_id, "1000.00"))
    return tenant_id, auth_header(user_id=owner)


def _destination(headers: dict[str, str]) -> str:
    response = client.post(
        "/api/v1/payouts/destinations",
        headers=headers,
        json={
            "label": "M-Pesa",
            "channel": "mobile_money",
            "destination_code": "MPESA",
            "account_name": "Owner",
            "account_number": "255712345678",
            "is_default": True,
        },
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def test_tenant_a_cannot_see_use_or_act_on_tenant_b_payouts(
    capture_withdrawal_otp: list[str],
) -> None:
    with SeededContext() as ctx:
        admin = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        _, headers_a = _payout_tenant(ctx, admin)
        _, headers_b = _payout_tenant(ctx, admin)

        destination_b = _destination(headers_b)
        created = client.post(
            "/api/v1/payouts",
            headers=headers_b,
            json={"destination_id": destination_b, "amount": "300.00"},
        )
        assert created.status_code == 201, created.text
        withdrawal_b = created.json()["withdrawal"]["id"]
        otp_b = capture_withdrawal_otp[-1]

        # Read
        assert client.get(f"/api/v1/payouts/{withdrawal_b}", headers=headers_a).status_code == 404
        events = client.get(f"/api/v1/payouts/{withdrawal_b}/events", headers=headers_a)
        assert events.status_code == 404
        listed = client.get("/api/v1/payouts", headers=headers_a).json()["data"]
        assert withdrawal_b not in [w["id"] for w in listed]
        destinations_a = client.get("/api/v1/payouts/destinations", headers=headers_a).json()
        assert destination_b not in [d["id"] for d in destinations_a["data"]]

        # Act — even holding B's real OTP
        for path, body in (
            (f"/api/v1/payouts/{withdrawal_b}/confirm-2fa", {"code": otp_b}),
            (f"/api/v1/payouts/{withdrawal_b}/cancel", {"reason": "not mine"}),
            (f"/api/v1/payouts/{withdrawal_b}/resend-otp", None),
        ):
            response = client.post(path, headers=headers_a, json=body)
            assert response.status_code == 404, (path, response.status_code, response.text)

        # Use B's destination for A's own withdrawal
        stolen = client.post(
            "/api/v1/payouts",
            headers=headers_a,
            json={"destination_id": destination_b, "amount": "100.00"},
        )
        assert stolen.status_code in (404, 422), stolen.text

        # B's withdrawal is untouched.
        mine = client.get(f"/api/v1/payouts/{withdrawal_b}", headers=headers_b).json()["data"]
        assert mine["status"] == "DRAFT"


def test_tenant_a_cannot_read_tenant_b_location() -> None:
    with SeededContext() as ctx_a, SeededContext() as ctx_b:
        _, headers_a = _tenant_admin(ctx_a)
        _, headers_b = _tenant_admin(ctx_b)
        location_b = client.post(
            "/api/v1/locations", headers=headers_b, json={"name": "B Site"}
        ).json()["data"]["id"]
        response = client.get(f"/api/v1/locations/{location_b}", headers=headers_a)
    assert response.status_code == 404


# --- RLS defence in depth ------------------------------------------------------


def test_every_public_table_has_row_level_security_enabled() -> None:
    """Supabase grants anon/authenticated access to every public table and the
    anon key is public, so a table without RLS is open through the Data API.
    A new migration that creates a table must enable RLS on it."""
    with SeededContext() as ctx:
        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute(
                "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') "
                "AND NOT c.relrowsecurity ORDER BY 1"
            )
            unprotected = [row[0] for row in cur.fetchall()]
    assert unprotected == []
