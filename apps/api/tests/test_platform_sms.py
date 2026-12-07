"""Platform SMS notifications (app/services/platform_sms.py): Infinity
Billing's own SwalaSMS account alerting Platform Admins and notifying
tenants about their account and withdrawals.

The REAL SwalaSmsAdapter runs against an httpx.MockTransport — no SMS is
ever sent. The after-commit Celery hand-off is replaced by a list, and the
tests deliver explicitly, exactly like the worker would.
"""

import asyncio
import hashlib
import hmac
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.services.platform_sms as platform_sms
from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.integrations.sms.registry import register_adapter, unregister_adapter
from app.integrations.sms.swalasms import SwalaSmsAdapter
from app.main import app
from app.services.platform_sms import (
    PlatformSmsService,
    emit_withdrawal_transition,
    mask_admin_phone,
    withdrawal_reference,
)
from app.services.platform_sms_templates import PLATFORM_EVENTS
from app.services.sms_templates import validate_template
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext, _connect
from tests.test_payouts import _credit_available, _enable_payouts, _request_withdrawal

client = TestClient(app)

API_KEY = "swl_live_0123456789abcdef0123"
WEBHOOK_SECRET = "whsec_platform_test_secret_123"
ADMIN_PHONE = "0712000101"
ADMIN_PHONE_2 = "0754000202"
BASE = "/api/v1/super-admin/platform-sms"


@dataclass
class SwalaMock:
    requests: list[httpx.Request] = field(default_factory=list)
    send_status: int = 202
    send_body: dict[str, Any] | None = None
    raise_on_send: type[Exception] | None = None
    sender_status: str = "approved"
    counter: int = 0

    def sends(self) -> list[dict[str, Any]]:
        return [
            json.loads(r.content)
            for r in self.requests
            if r.method == "POST" and r.url.path == "/v1/sms/messages"
        ]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/v1/balance":
            return httpx.Response(200, json={"data": {"balance": 500, "currency": "SMS"}})
        if path == "/v1/sender-ids":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "sender_id": "INFINITY",
                            "status": self.sender_status,
                            "is_usable": self.sender_status == "approved",
                        }
                    ]
                },
            )
        if path == "/v1/sms/messages" and request.method == "POST":
            if self.raise_on_send is not None:
                raise self.raise_on_send("boom", request=request)
            self.counter += 1
            body = self.send_body or {
                "success": True,
                "data": {"uid": f"uid-{self.counter}", "status": "queued"},
            }
            return httpx.Response(self.send_status, json=body)
        if path.startswith("/v1/sms/messages/"):
            return httpx.Response(200, json={"data": {"status": "delivered"}})
        return httpx.Response(404)


@dataclass
class Harness:
    swala: SwalaMock
    queued: list[UUID]
    conn: psycopg.Connection

    def deliver_all(self) -> list[str]:
        ids, self.queued[:] = list(self.queued), []
        return [asyncio.run(_deliver(i)) for i in ids]

    def rows(self, *, event: str | None = None) -> list[tuple[Any, ...]]:
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT event, status, recipient_profile_id, dedupe_key, language, "
                "provider_reference, error_code, subject_id, attempts, sender_id "
                "FROM public.platform_sms_notifications "
                "WHERE event <> 'platform_test' AND (%s::text IS NULL OR event = %s) "
                "ORDER BY created_at",
                (event, event),
            )
            return list(cur.fetchall())


async def _deliver(notification_id: UUID) -> str:
    async with AsyncSessionLocal() as db:
        status = await PlatformSmsService(db).deliver(notification_id)
        await db.commit()
        return status


def _wipe(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute("DELETE FROM public.platform_sms_notifications")
        cur.execute("DELETE FROM public.platform_sms_settings")


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> Iterator[Harness]:
    swala = SwalaMock()
    register_adapter(
        SwalaSmsAdapter(transport=httpx.MockTransport(swala.handler)), availability="beta"
    )
    monkeypatch.setenv("SMS_ENABLED", "true")
    monkeypatch.setenv("PAYMENT_CREDENTIALS_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    queued: list[UUID] = []
    monkeypatch.setattr(platform_sms, "enqueue", queued.append)
    conn = _connect()
    _wipe(conn)
    try:
        yield Harness(swala=swala, queued=queued, conn=conn)
    finally:
        _wipe(conn)
        conn.close()
        unregister_adapter("swalasms")
        get_settings.cache_clear()


def _configure(
    ctx: SeededContext,
    h: Harness,
    *,
    admin_events: tuple[str, ...] = (
        "tenant_signup_admin_alert",
        "withdrawal_approval_admin_alert",
    ),
    events: dict[str, bool] | None = None,
) -> UUID:
    """A Super Admin with a phone, a connected + tested sender, alerts on.
    Returns the admin's id."""
    admin_id = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
    headers = auth_header(user_id=admin_id)
    assert (
        client.put(f"{BASE}/me/phone", headers=headers, json={"phone": ADMIN_PHONE}).status_code
        == 200
    )
    r = client.put(
        f"{BASE}/sender",
        headers=headers,
        json={
            "sender_id": "INFINITY",
            "environment": "live",
            "api_key": API_KEY,
            "webhook_secret": WEBHOOK_SECRET,
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["sender"]["status"] == "pending_test"
    t = client.post(f"{BASE}/sender/test", headers=headers, json={})
    assert t.status_code == 200, t.text
    assert t.json()["data"]["status"] == "sent"
    s = client.put(
        f"{BASE}/settings",
        headers=headers,
        json={
            "enabled": True,
            "default_language": "en",
            "events": events or {},
            "recipients": {e: [str(admin_id)] for e in admin_events},
        },
    )
    assert s.status_code == 200, s.text
    h.swala.requests.clear()
    return admin_id


# --- adapter wire format ----------------------------------------------------------


def test_sender_connect_never_returns_credentials_and_test_sms_uses_documented_wire_format(
    harness: Harness,
) -> None:
    with SeededContext() as ctx:
        admin_id = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        headers = auth_header(user_id=admin_id)
        client.put(f"{BASE}/me/phone", headers=headers, json={"phone": "+255712000101"})
        r = client.put(
            f"{BASE}/sender",
            headers=headers,
            json={"sender_id": "INFINITY", "api_key": API_KEY, "webhook_secret": WEBHOOK_SECRET},
        )
        assert r.status_code == 200
        text = r.text
        assert API_KEY not in text and WEBHOOK_SECRET not in text
        assert r.json()["data"]["sender"]["credential_hints"]["api_key"].endswith("0123")

        t = client.post(f"{BASE}/sender/test", headers=headers, json={})
        overview = client.get(BASE, headers=headers).json()["data"]

    assert t.json()["data"]["status"] == "sent"
    assert t.json()["data"]["provider_reference"] == "uid-1"
    assert overview["sender"]["status"] == "active"
    send = next(r for r in harness.swala.requests if r.method == "POST")
    assert send.headers["Authorization"] == f"Bearer {API_KEY}"
    assert send.headers["Idempotency-Key"].startswith("ibp-")
    payload = json.loads(send.content)
    assert payload == {
        "recipient": "+255712000101",
        "sender_id": "INFINITY",
        "body": payload["body"],
    }
    assert "Infinity Billing" in payload["body"]


def test_unapproved_sender_id_is_recorded_as_a_configuration_error(harness: Harness) -> None:
    harness.swala.sender_status = "pending"
    with SeededContext() as ctx:
        admin_id = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        r = client.put(
            f"{BASE}/sender",
            headers=auth_header(user_id=admin_id),
            json={"sender_id": "INFINITY", "api_key": API_KEY},
        )
    sender = r.json()["data"]["sender"]
    assert sender["status"] == "failed"
    assert sender["last_error"] == "sender_id_pending"


def test_platform_sms_routes_are_super_admin_only(harness: Harness) -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        owner_id = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
        headers = auth_header(user_id=owner_id)
        assert client.get(BASE, headers=headers).status_code == 403
        assert client.get(f"{BASE}/notifications", headers=headers).status_code == 403
        assert (
            client.put(f"{BASE}/me/phone", headers=headers, json={"phone": ADMIN_PHONE}).status_code
            == 403
        )
    assert client.get(BASE).status_code == 401


# --- sign-up alert ------------------------------------------------------------------


def _signup_payload(**overrides: object) -> dict[str, object]:
    unique = uuid4().hex[:8]
    payload: dict[str, object] = {
        "first_name": "Amani",
        "last_name": "Mushi",
        "work_email": f"amani.{unique}@example-test.co.tz",
        "phone": "0712345678",
        "password": "Str0ngPassw0rd",
        "confirm_password": "Str0ngPassw0rd",
        "trading_name": f"Amani Networks {unique}",
        "legal_name": "Amani Networks Ltd",
        "business_type": "ISP",
        "business_email": f"business.{unique}@example-test.co.tz",
        "business_phone": "0713345678",
        "tin": "123-456-789",
        "business_license_number": "LIC-0001",
        "region": "Dar es Salaam",
        "district": "Ilala",
        "ward": "Kariakoo",
        "street_area": "Mchikichini",
        "business_address": "Plot 12, Mchikichini",
        "accept_terms": True,
        "accept_privacy": True,
    }
    payload.update(overrides)
    return payload


def _cleanup_signup(conn: psycopg.Connection, email: str) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT tenant_id FROM public.profiles WHERE email = %s", (email,))
        row = cur.fetchone()
        cur.execute("DELETE FROM public.platform_sms_notifications")
        cur.execute("DELETE FROM auth.users WHERE email = %s", (email,))
        if row and row[0]:
            cur.execute("DELETE FROM public.tenants WHERE id = %s", (row[0],))


def test_signup_queues_one_admin_alert_and_sends_it_without_sensitive_data(
    harness: Harness, mock_supabase_admin: Any
) -> None:
    payload = _signup_payload(language="sw")
    email = str(payload["work_email"])
    try:
        with SeededContext() as ctx:
            admin_id = _configure(ctx, harness)
            r = client.post("/api/v1/onboarding/register", json=payload)
            assert r.status_code == 201, r.text
            # A duplicate submission is refused and queues nothing more.
            dup = client.post("/api/v1/onboarding/register", json=payload)
            assert dup.status_code == 409
            rows = harness.rows(event="tenant_signup_admin_alert")
            assert len(rows) == 1
            assert rows[0][2] == admin_id
            assert rows[0][1] == "queued"
            assert len(harness.queued) == 1

            statuses = harness.deliver_all()
            # Delivering the same notification again (a worker retry) sends nothing.
            again = asyncio.run(_deliver(_first_id(harness)))
    finally:
        _cleanup_signup(harness.conn, email)

    assert statuses == ["sent"]
    assert again == "sent"
    sends = harness.swala.sends()
    assert len(sends) == 1
    body = sends[0]["body"]
    assert sends[0]["recipient"] == "+255712000101"
    assert "New client signup requires approval" in body
    assert str(payload["trading_name"]) in body
    assert "Amani Mushi" in body
    for secret in ("Str0ngPassw0rd", "123-456-789", "LIC-0001", email):
        assert secret not in body


def _first_id(h: Harness) -> UUID:
    with h.conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM public.platform_sms_notifications WHERE event <> 'platform_test' "
            "ORDER BY created_at LIMIT 1"
        )
        row = cur.fetchone()
    assert row is not None
    return UUID(str(row[0]))


def test_signup_with_platform_alerts_off_queues_nothing(
    harness: Harness, mock_supabase_admin: Any
) -> None:
    payload = _signup_payload()
    try:
        r = client.post("/api/v1/onboarding/register", json=payload)
        assert r.status_code == 201
        assert harness.rows() == []
        assert harness.queued == []
    finally:
        _cleanup_signup(harness.conn, str(payload["work_email"]))


def test_signup_succeeds_even_when_notification_queueing_explodes(
    harness: Harness, mock_supabase_admin: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _signup_payload()

    async def _boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("queue exploded")

    try:
        with SeededContext() as ctx:
            _configure(ctx, harness)
            monkeypatch.setattr(PlatformSmsService, "queue", _boom)
            r = client.post("/api/v1/onboarding/register", json=payload)
            assert r.status_code == 201
            with harness.conn.cursor() as cur:
                cur.execute(
                    "SELECT status FROM public.tenants WHERE name = %s", (payload["trading_name"],)
                )
                assert cur.fetchone() == ("PENDING_VERIFICATION",)
    finally:
        _cleanup_signup(harness.conn, str(payload["work_email"]))


# --- approval welcome -----------------------------------------------------------------


def test_approval_sends_one_welcome_sms_in_the_owners_language_and_retry_does_not_duplicate(
    harness: Harness,
) -> None:
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness)
        tenant_id = ctx.new_tenant(name="Mwanga WiFi", status="PENDING_VERIFICATION")
        ctx.new_tenant_verification(tenant_id=tenant_id)
        owner_id = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
        with harness.conn.cursor() as cur:
            cur.execute(
                "UPDATE public.profiles SET phone = '255754000303', first_name = 'Asha', "
                "preferred_language = 'sw' WHERE id = %s",
                (owner_id,),
            )
        headers = auth_header(user_id=admin_id)
        first = client.post(f"/api/v1/admin/tenants/{tenant_id}/approve", headers=headers)
        second = client.post(f"/api/v1/admin/tenants/{tenant_id}/approve", headers=headers)
        assert first.status_code == 200 and second.status_code == 200
        rows = harness.rows(event="tenant_approved_welcome")
        statuses = harness.deliver_all()

    assert len(rows) == 1
    assert rows[0][2] == owner_id
    assert rows[0][4] == "sw"
    assert statuses == ["sent"]
    sends = harness.swala.sends()
    assert len(sends) == 1
    assert sends[0]["recipient"] == "+255754000303"
    body = sends[0]["body"]
    assert body.startswith("Karibu Infinity Billing, Asha.")
    assert "Mwanga WiFi" in body
    assert "password" not in body.lower() and "nenosiri" not in body.lower()
    assert "http" not in body  # no magic link


def test_approval_with_billing_on_sends_the_trial_welcome_instead_of_the_plain_one(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLATFORM_SUBSCRIPTIONS_ENABLED", "true")
    get_settings.cache_clear()
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness)
        tenant_id = ctx.new_tenant(name="Trial Net", status="PENDING_VERIFICATION")
        ctx.new_tenant_verification(tenant_id=tenant_id)
        owner_id = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
        with harness.conn.cursor() as cur:
            cur.execute(
                "UPDATE public.profiles SET phone = '255754000305', preferred_language = 'sw' "
                "WHERE id = %s",
                (owner_id,),
            )
        headers = auth_header(user_id=admin_id)
        client.post(f"/api/v1/admin/tenants/{tenant_id}/approve", headers=headers)
        client.post(f"/api/v1/admin/tenants/{tenant_id}/approve", headers=headers)
        assert harness.rows(event="tenant_approved_welcome") == []
        assert len(harness.rows(event="subscription_trial_started")) == 1
        harness.deliver_all()
    sends = harness.swala.sends()
    assert len(sends) == 1
    body = sends[0]["body"]
    assert body.startswith("Karibu Infinity Billing. Jaribio lako la bure la siku 7 limeanza")
    assert "{trial_end}" not in body and "tarehe " in body
    assert "password" not in body.lower() and "nenosiri" not in body.lower()


def test_welcome_language_falls_back_to_english(harness: Harness) -> None:
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness)
        tenant_id = ctx.new_tenant(name="Kilimo Net", status="PENDING_VERIFICATION")
        ctx.new_tenant_verification(tenant_id=tenant_id)
        owner_id = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
        with harness.conn.cursor() as cur:
            cur.execute(
                "UPDATE public.profiles SET phone = '255754000304', first_name = 'Juma' "
                "WHERE id = %s",
                (owner_id,),
            )
        client.post(
            f"/api/v1/admin/tenants/{tenant_id}/approve", headers=auth_header(user_id=admin_id)
        )
        harness.deliver_all()
    body = harness.swala.sends()[0]["body"]
    assert body.startswith("Welcome to Infinity Billing, Juma.")


def test_sms_provider_failure_never_rolls_back_the_approval(harness: Harness) -> None:
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness)
        harness.swala.send_status = 422
        harness.swala.send_body = {
            "success": False,
            "error_code": "INSUFFICIENT_BALANCE",
            "acceptance_state": "DEFINITELY_NOT_ACCEPTED",
            "message": "Top up",
        }
        tenant_id = ctx.new_tenant(status="PENDING_VERIFICATION")
        ctx.new_tenant_verification(tenant_id=tenant_id)
        owner_id = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
        with harness.conn.cursor() as cur:
            cur.execute(
                "UPDATE public.profiles SET phone = '255754000305' WHERE id = %s", (owner_id,)
            )
        r = client.post(
            f"/api/v1/admin/tenants/{tenant_id}/approve", headers=auth_header(user_id=admin_id)
        )
        statuses = harness.deliver_all()
        with harness.conn.cursor() as cur:
            cur.execute("SELECT status FROM public.tenants WHERE id = %s", (tenant_id,))
            tenant_status = cur.fetchone()
        rows = harness.rows(event="tenant_approved_welcome")

    assert r.status_code == 200
    assert tenant_status == ("ACTIVE",)
    assert statuses == ["rejected"]
    assert rows[0][6] == "insufficient_balance"  # never retried automatically
    assert rows[0][8] == 1


# --- withdrawals ----------------------------------------------------------------------


def test_withdrawal_approval_alert_goes_once_to_chosen_approvers_only(
    harness: Harness, capture_withdrawal_otp: list[str]
) -> None:
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness)
        # A second Super Admin with a phone who was NOT chosen as a recipient.
        other_admin = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        client.put(
            f"{BASE}/me/phone",
            headers=auth_header(user_id=other_admin),
            json={"phone": ADMIN_PHONE_2},
        )
        tenant_id = ctx.new_tenant(name="Pwani Fiber")
        owner_id = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
        headers = auth_header(user_id=owner_id)
        _enable_payouts(ctx, tenant_id=tenant_id)
        asyncio.run(_credit_available(tenant_id, admin_id, "200000.00"))
        withdrawal_id, code = _request_withdrawal(
            ctx, owner_headers=headers, otp_inbox=capture_withdrawal_otp, amount="150000.00"
        )
        confirm = client.post(
            f"/api/v1/payouts/{withdrawal_id}/confirm-2fa", headers=headers, json={"code": code}
        )
        # Retrying the confirmation is refused and queues nothing more.
        retry = client.post(
            f"/api/v1/payouts/{withdrawal_id}/confirm-2fa", headers=headers, json={"code": code}
        )
        rows = harness.rows(event="withdrawal_approval_admin_alert")
        statuses = harness.deliver_all()
        statuses += harness.deliver_all()  # nothing left

    assert confirm.json()["data"]["status"] == "PENDING_APPROVAL"
    assert retry.status_code == 422
    assert [r[2] for r in rows] == [admin_id]
    assert statuses == ["sent"]
    sends = harness.swala.sends()
    assert len(sends) == 1
    body = sends[0]["body"]
    assert "Withdrawal approval required" in body
    assert "TZS 150,000" in body
    assert withdrawal_reference(UUID(withdrawal_id)) in body
    assert "Pwani Fiber" in body
    # No OTP, no destination number, no approval shortcut.
    assert code not in body
    assert "255712345678" not in body and "5678" not in body
    assert "reply" not in body.lower() and "http" not in body.lower()


def test_withdrawal_tenant_notices_use_truthful_wording_per_state(
    harness: Harness, capture_withdrawal_otp: list[str]
) -> None:
    """Approval by the Super Admin -> APPROVED ("approved and is being
    processed", never "sent"), then the Selcom submission fails closed in
    tests -> FAILED (safe wording, no provider error)."""
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness)
        tenant_id = ctx.new_tenant()
        owner_id = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
        with harness.conn.cursor() as cur:
            cur.execute(
                "UPDATE public.profiles SET phone = '255754000306' WHERE id = %s", (owner_id,)
            )
        headers = auth_header(user_id=owner_id)
        _enable_payouts(ctx, tenant_id=tenant_id)
        asyncio.run(_credit_available(tenant_id, admin_id, "200000.00"))
        withdrawal_id, code = _request_withdrawal(
            ctx, owner_headers=headers, otp_inbox=capture_withdrawal_otp, amount="150000.00"
        )
        client.post(
            f"/api/v1/payouts/{withdrawal_id}/confirm-2fa", headers=headers, json={"code": code}
        )
        approve = client.post(
            f"/api/v1/admin/withdrawals/{withdrawal_id}/approve",
            headers=auth_header(user_id=admin_id),
            json={},
        )
        harness.deliver_all()

    assert approve.json()["data"]["status"] == "FAILED"
    tenant_bodies = [s["body"] for s in harness.swala.sends() if s["recipient"] == "+255754000306"]
    assert len(tenant_bodies) == 2
    assert "has been approved and is being processed" in tenant_bodies[0]
    assert "completed" not in tenant_bodies[0]
    assert "could not be completed" in tenant_bodies[1]
    assert "Selcom" not in tenant_bodies[1]


def test_withdrawal_rejection_notifies_the_requester(
    harness: Harness, capture_withdrawal_otp: list[str]
) -> None:
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness)
        tenant_id = ctx.new_tenant()
        owner_id = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
        with harness.conn.cursor() as cur:
            cur.execute(
                "UPDATE public.profiles SET phone = '255754000307' WHERE id = %s", (owner_id,)
            )
        headers = auth_header(user_id=owner_id)
        _enable_payouts(ctx, tenant_id=tenant_id)
        asyncio.run(_credit_available(tenant_id, admin_id, "200000.00"))
        withdrawal_id, code = _request_withdrawal(
            ctx, owner_headers=headers, otp_inbox=capture_withdrawal_otp, amount="150000.00"
        )
        client.post(
            f"/api/v1/payouts/{withdrawal_id}/confirm-2fa", headers=headers, json={"code": code}
        )
        client.post(
            f"/api/v1/admin/withdrawals/{withdrawal_id}/reject",
            headers=auth_header(user_id=admin_id),
            json={"reason": "Destination account could not be verified"},
        )
        harness.deliver_all()

    tenant_bodies = [s["body"] for s in harness.swala.sends() if s["recipient"] == "+255754000307"]
    assert tenant_bodies == [
        "Infinity Billing: Your withdrawal request of TZS 150,000 was not approved. "
        f"Ref: {withdrawal_reference(UUID(withdrawal_id))}. "
        "Please check your dashboard for details."
    ]
    # The rejection reason is internal: it never goes by SMS.
    assert "Destination account" not in tenant_bodies[0]


def test_completed_fires_only_on_success_and_only_once(harness: Harness) -> None:
    """PROCESSING / AMBIGUOUS never notify; SUCCESS notifies once however
    many times reconciliation re-observes it."""
    with SeededContext() as ctx:
        _configure(ctx, harness)
        tenant_id = ctx.new_tenant(name="Rafiki Net")
        owner_id = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
        with harness.conn.cursor() as cur:
            cur.execute(
                "UPDATE public.profiles SET phone = '255754000308' WHERE id = %s", (owner_id,)
            )
        wd = SimpleNamespace(
            id=uuid4(), tenant_id=tenant_id, amount="75000.00", requested_by=owner_id
        )

        async def run(from_status: str, to_status: str) -> None:
            async with AsyncSessionLocal() as db:
                await emit_withdrawal_transition(
                    db, withdrawal=wd, from_status=from_status, to_status=to_status
                )
                await db.commit()

        asyncio.run(run("APPROVED", "PROCESSING"))
        asyncio.run(run("PROCESSING", "AMBIGUOUS"))
        assert harness.rows() == []
        asyncio.run(run("AMBIGUOUS", "SUCCESS"))
        asyncio.run(run("AMBIGUOUS", "SUCCESS"))
        rows = harness.rows()
        harness.deliver_all()

    assert [r[0] for r in rows] == ["withdrawal_completed"]
    body = harness.swala.sends()[0]["body"]
    assert body == (
        "Infinity Billing: Your withdrawal of TZS 75,000 has been completed successfully. "
        f"Ref: {withdrawal_reference(wd.id)}."
    )


def test_tenant_notice_never_goes_to_another_tenants_profile(harness: Harness) -> None:
    """Tenant isolation: a withdrawal whose requester is not a profile of
    the withdrawal's tenant notifies nobody."""
    with SeededContext() as ctx:
        _configure(ctx, harness)
        tenant_a = ctx.new_tenant()
        tenant_b = ctx.new_tenant()
        stranger = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_b)
        with harness.conn.cursor() as cur:
            cur.execute(
                "UPDATE public.profiles SET phone = '255754000309' WHERE id = %s", (stranger,)
            )
        wd = SimpleNamespace(id=uuid4(), tenant_id=tenant_a, amount="1000", requested_by=stranger)

        async def run() -> None:
            async with AsyncSessionLocal() as db:
                await emit_withdrawal_transition(
                    db, withdrawal=wd, from_status="PENDING_APPROVAL", to_status="REJECTED"
                )
                await db.commit()

        asyncio.run(run())
        assert harness.rows() == []


def test_disabled_event_is_not_queued(harness: Harness) -> None:
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness, events={"tenant_approved_welcome": False})
        tenant_id = ctx.new_tenant(status="PENDING_VERIFICATION")
        ctx.new_tenant_verification(tenant_id=tenant_id)
        owner_id = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
        with harness.conn.cursor() as cur:
            cur.execute(
                "UPDATE public.profiles SET phone = '255754000310' WHERE id = %s", (owner_id,)
            )
        client.post(
            f"/api/v1/admin/tenants/{tenant_id}/approve", headers=auth_header(user_id=admin_id)
        )
        assert harness.rows() == []


# --- delivery semantics ----------------------------------------------------------------


def _queue_one_alert(ctx: SeededContext, h: Harness) -> UUID:
    tenant_id = ctx.new_tenant(status="PENDING_VERIFICATION")
    ctx.new_tenant_verification(tenant_id=tenant_id)
    owner_id = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
    with h.conn.cursor() as cur:
        cur.execute("UPDATE public.profiles SET phone = '255754000311' WHERE id = %s", (owner_id,))
    return tenant_id


def test_transient_failure_is_retried_with_the_same_idempotency_key_and_sends_once(
    harness: Harness,
) -> None:
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness)
        tenant_id = _queue_one_alert(ctx, harness)
        client.post(
            f"/api/v1/admin/tenants/{tenant_id}/approve", headers=auth_header(user_id=admin_id)
        )
        note_id = harness.queued[0]

        harness.swala.raise_on_send = httpx.ReadTimeout
        first = harness.deliver_all()
        # Not yet due: a sweep that runs early sends nothing.
        early = asyncio.run(_deliver(note_id))
        with harness.conn.cursor() as cur:
            cur.execute(
                "UPDATE public.platform_sms_notifications SET next_attempt_at = now() "
                "WHERE id = %s",
                (note_id,),
            )
        harness.swala.raise_on_send = None
        second = asyncio.run(_deliver(note_id))
        third = asyncio.run(_deliver(note_id))

    assert first == ["queued"]
    assert early == "queued"
    assert second == "sent"
    assert third == "sent"
    keys = {
        r.headers["Idempotency-Key"]
        for r in harness.swala.requests
        if r.method == "POST" and r.url.path == "/v1/sms/messages"
    }
    assert keys == {f"ibp-{note_id.hex}-0"}
    # Two HTTP attempts (the first timed out), one Idempotency-Key: SwalaSMS
    # returns the first message for a repeated key and sends nothing new.
    assert len(harness.swala.sends()) == 2


def test_permanent_failure_is_not_retried_and_manual_resend_is_bounded(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLATFORM_SMS_MAX_RESENDS", "1")
    get_settings.cache_clear()
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness)
        headers = auth_header(user_id=admin_id)
        tenant_id = _queue_one_alert(ctx, harness)
        harness.swala.send_status = 422
        harness.swala.send_body = {
            "success": False,
            "error_code": "INVALID_RECIPIENT",
            "acceptance_state": "DEFINITELY_NOT_ACCEPTED",
            "message": "bad number",
        }
        client.post(f"/api/v1/admin/tenants/{tenant_id}/approve", headers=headers)
        note_id = harness.queued[0]
        assert harness.deliver_all() == ["rejected"]

        log = client.get(f"{BASE}/notifications", headers=headers).json()["data"]
        entry = next(n for n in log if n["id"] == str(note_id))
        assert entry["can_retry"] is True
        assert entry["error_code"] == "invalid_recipient"
        assert entry["recipient_masked"].startswith("25575")
        assert "255754000311" not in json.dumps(log)

        harness.swala.send_status = 202
        harness.swala.send_body = None
        retry = client.post(f"{BASE}/notifications/{note_id}/retry", headers=headers)
        assert retry.status_code == 200
        assert harness.deliver_all() == ["sent"]
        again = client.post(f"{BASE}/notifications/{note_id}/retry", headers=headers)

    assert again.status_code == 409  # already sent
    keys = [
        r.headers["Idempotency-Key"]
        for r in harness.swala.requests
        if r.method == "POST" and r.url.path == "/v1/sms/messages"
    ]
    assert keys == [f"ibp-{note_id.hex}-0", f"ibp-{note_id.hex}-1"]


def test_sender_not_active_records_a_configuration_error_and_sends_nothing(
    harness: Harness,
) -> None:
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness)
        tenant_id = _queue_one_alert(ctx, harness)
        client.post(
            f"/api/v1/admin/tenants/{tenant_id}/approve", headers=auth_header(user_id=admin_id)
        )
        with harness.conn.cursor() as cur:
            cur.execute("UPDATE public.platform_sms_settings SET gateway_status = 'failed'")
        statuses = harness.deliver_all()
        rows = harness.rows()
    assert statuses == ["not_sent"]
    assert rows[0][6] == "sender_not_ready"
    assert harness.swala.sends() == []


def test_admin_alert_is_not_sent_to_someone_who_lost_super_admin(harness: Harness) -> None:
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness, admin_events=("withdrawal_approval_admin_alert",))
        wd = SimpleNamespace(
            id=uuid4(), tenant_id=ctx.new_tenant(), amount="5000", requested_by=None
        )

        async def run() -> None:
            async with AsyncSessionLocal() as db:
                await emit_withdrawal_transition(
                    db, withdrawal=wd, from_status="DRAFT", to_status="PENDING_APPROVAL"
                )
                await db.commit()

        asyncio.run(run())
        with harness.conn.cursor() as cur:
            cur.execute("DELETE FROM public.profile_roles WHERE profile_id = %s", (admin_id,))
        statuses = harness.deliver_all()
        rows = harness.rows()
    assert statuses == ["not_sent"]
    assert rows[0][6] == "recipient_not_authorized"
    assert harness.swala.sends() == []


def test_signup_alert_hourly_ceiling_records_instead_of_sending(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLATFORM_SMS_SIGNUP_ALERTS_PER_HOUR", "0")
    get_settings.cache_clear()
    with SeededContext() as ctx:
        _configure(ctx, harness)
        tenant_id = ctx.new_tenant(status="PENDING_VERIFICATION")
        owner = SimpleNamespace(full_name="Test Owner", first_name="Test")

        async def run() -> None:
            async with AsyncSessionLocal() as db:
                tenant = SimpleNamespace(id=tenant_id, name="Spam Co")
                await platform_sms.emit_tenant_signup_submitted(db, tenant=tenant, owner=owner)  # type: ignore[arg-type]
                await db.commit()

        asyncio.run(run())
        rows = harness.rows()
    assert rows[0][1] == "not_sent"
    assert rows[0][6] == "platform_rate_limited"
    assert harness.queued == []


# --- webhook ----------------------------------------------------------------------------


def test_platform_delivery_webhook_is_signature_checked_and_idempotent(harness: Harness) -> None:
    with SeededContext() as ctx:
        admin_id = _configure(ctx, harness)
        tenant_id = _queue_one_alert(ctx, harness)
        client.post(
            f"/api/v1/admin/tenants/{tenant_id}/approve", headers=auth_header(user_id=admin_id)
        )
        harness.deliver_all()
        reference = harness.rows()[0][5]
        body = json.dumps(
            {
                "event": "sms.delivered",
                "message_id": reference,
                "to": "0754000311",
                "status": "delivered",
                "delivered_at": "2026-12-07T10:00:00Z",
            }
        ).encode()
        good = hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
        url = "/api/v1/webhooks/sms/platform/swalasms"
        unsigned = client.post(url, content=body)
        forged = client.post(url, content=body, headers={"X-SwalaSMS-Signature": "0" * 64})
        ok = client.post(url, content=body, headers={"X-SwalaSMS-Signature": good})
        replay = client.post(url, content=body, headers={"X-SwalaSMS-Signature": good})
        late = json.dumps(
            {"event": "sms.failed", "message_id": reference, "status": "failed"}
        ).encode()
        late_sig = hmac.new(WEBHOOK_SECRET.encode(), late, hashlib.sha256).hexdigest()
        backwards = client.post(url, content=late, headers={"X-SwalaSMS-Signature": late_sig})
        rows = harness.rows()

    assert unsigned.status_code == 401 and forged.status_code == 401
    assert ok.status_code == 200 and replay.status_code == 200 and backwards.status_code == 200
    assert rows[0][1] == "delivered"


# --- templates & settings ------------------------------------------------------------------


def test_templates_have_both_languages_and_reject_unknown_placeholders(harness: Harness) -> None:
    with SeededContext() as ctx:
        admin_id = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        headers = auth_header(user_id=admin_id)
        listed = client.get(f"{BASE}/templates", headers=headers).json()["data"]
        bad = client.post(
            f"{BASE}/templates/preview",
            headers=headers,
            json={"event": "withdrawal_approved", "body": "Your OTP is {otp} {amount.__class__}"},
        )
        good = client.post(
            f"{BASE}/templates/preview",
            headers=headers,
            json={
                "event": "withdrawal_approved",
                "body": "Approved TZS {amount}. Ref: {reference}",
            },
        )
        saved = client.put(
            f"{BASE}/templates/withdrawal_approved/sw",
            headers=headers,
            json={"body": "Imeidhinishwa TZS {amount}. Kumbukumbu: {reference}."},
        )
        after = client.get(f"{BASE}/templates", headers=headers).json()["data"]
        reset = client.delete(f"{BASE}/templates/withdrawal_approved/sw", headers=headers)
        final = client.get(f"{BASE}/templates", headers=headers).json()["data"]

    assert {(t["event"], t["language"]) for t in listed} == {
        (e, lang) for e in PLATFORM_EVENTS for lang in ("en", "sw")
    }
    assert all(t["segments"] >= 1 and t["characters"] == len(t["preview"]) for t in listed)
    assert bad.status_code == 422
    assert good.json()["data"]["preview"] == "Approved TZS 250,000. Ref: WD-1A2B3C4D"
    assert saved.status_code == 200 and reset.status_code == 200
    custom = next(t for t in after if t["event"] == "withdrawal_approved" and t["language"] == "sw")
    assert custom["is_default"] is False
    restored = next(
        t for t in final if t["event"] == "withdrawal_approved" and t["language"] == "sw"
    )
    assert restored["is_default"] is True


def test_recipients_must_be_super_admins_with_a_valid_phone(harness: Harness) -> None:
    with SeededContext() as ctx:
        admin_id = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        no_phone_admin = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        tenant_id = ctx.new_tenant()
        tenant_user = ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id)
        headers = auth_header(user_id=admin_id)
        client.put(f"{BASE}/me/phone", headers=headers, json={"phone": ADMIN_PHONE})
        bad_phone = client.put(f"{BASE}/me/phone", headers=headers, json={"phone": "12345"})

        def save(ids: list[UUID]) -> int:
            return client.put(
                f"{BASE}/settings",
                headers=headers,
                json={
                    "enabled": True,
                    "recipients": {"tenant_signup_admin_alert": [str(i) for i in ids]},
                },
            ).status_code

        tenant_user_status = save([tenant_user])
        no_phone_status = save([no_phone_admin])
        ok_status = save([admin_id])
        tenant_event_status = client.put(
            f"{BASE}/settings",
            headers=headers,
            json={"enabled": True, "recipients": {"tenant_approved_welcome": [str(admin_id)]}},
        ).status_code
        overview = client.get(BASE, headers=headers).json()["data"]

    assert bad_phone.status_code == 422
    assert (tenant_user_status, no_phone_status, ok_status, tenant_event_status) == (
        422,
        422,
        200,
        422,
    )
    me = next(a for a in overview["admins"] if a["is_me"])
    assert me["phone_masked"] == "+255 7** *** 101"
    assert "0712000101" not in json.dumps(overview) and "255712000101" not in json.dumps(overview)


# --- pure helpers ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0712000101", "+255 7** *** 101"),
        ("255612000101", "+255 6** *** 101"),
    ],
)
def test_admin_phone_masking(raw: str, expected: str) -> None:
    normalized = platform_sms.valid_phone(raw)
    assert mask_admin_phone(normalized) == expected


@pytest.mark.parametrize("raw", ["0712345678", "06 1234 5678", "+255712345678", "255712345678"])
def test_tanzania_numbers_normalize(raw: str) -> None:
    assert platform_sms.valid_phone(raw) in ("255712345678", "255612345678")


@pytest.mark.parametrize("raw", ["12345", "0812345678", "+254712345678", "", None])
def test_malformed_numbers_are_rejected(raw: str | None) -> None:
    assert platform_sms.valid_phone(raw) is None


def test_builtin_templates_are_valid_single_segment_where_possible() -> None:
    from app.services.platform_sms_templates import SAMPLE_VALUES
    from app.services.sms_templates import render, segments

    for code, spec in PLATFORM_EVENTS.items():
        for body in (spec.en, spec.sw):
            assert validate_template(code, body, PLATFORM_EVENTS) == body
            rendered = render(body, SAMPLE_VALUES)
            assert segments(rendered) <= 2, (code, rendered)
            for banned in ("password", "otp", "nida", "http", "reply"):
                assert banned not in rendered.lower(), (code, banned)


def test_hand_off_happens_only_after_the_business_transaction_commits(
    harness: Harness,
) -> None:
    """Releasing the notification's own savepoints must not hand the id to
    the worker: the row is not visible to it until the business commit."""
    with SeededContext() as ctx:
        _configure(ctx, harness, admin_events=("withdrawal_approval_admin_alert",))
        wd = SimpleNamespace(
            id=uuid4(), tenant_id=ctx.new_tenant(), amount="5000", requested_by=None
        )
        seen: dict[str, int] = {}

        async def run() -> None:
            async with AsyncSessionLocal() as db:
                await emit_withdrawal_transition(
                    db, withdrawal=wd, from_status="DRAFT", to_status="PENDING_APPROVAL"
                )
                seen["before_commit"] = len(harness.queued)
                await db.commit()
                seen["after_commit"] = len(harness.queued)

        asyncio.run(run())

        async def rolled_back() -> None:
            wd2 = SimpleNamespace(
                id=uuid4(), tenant_id=wd.tenant_id, amount="5000", requested_by=None
            )
            async with AsyncSessionLocal() as db:
                await emit_withdrawal_transition(
                    db, withdrawal=wd2, from_status="DRAFT", to_status="PENDING_APPROVAL"
                )
                await db.rollback()
                await db.commit()

        harness.queued.clear()
        asyncio.run(rolled_back())

    assert seen == {"before_commit": 0, "after_commit": 1}
    assert harness.queued == []  # business rollback: nothing queued, nothing handed off


def test_invited_super_admins_are_eligible_but_disabled_ones_are_not(harness: Harness) -> None:
    """Super Admins created by scripts.assign_super_admin keep profile status
    "invited"; they must still be listed (and able to send themselves a test
    SMS). A disabled profile is never a recipient."""
    with SeededContext() as ctx:
        invited = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        disabled = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        client.put(
            f"{BASE}/me/phone", headers=auth_header(user_id=invited), json={"phone": ADMIN_PHONE}
        )
        client.put(
            f"{BASE}/me/phone", headers=auth_header(user_id=disabled), json={"phone": ADMIN_PHONE_2}
        )
        with harness.conn.cursor() as cur:
            cur.execute("UPDATE public.profiles SET status = 'invited' WHERE id = %s", (invited,))
            cur.execute("UPDATE public.profiles SET status = 'disabled' WHERE id = %s", (disabled,))
        overview = client.get(BASE, headers=auth_header(user_id=invited)).json()["data"]
        ids = {a["profile_id"] for a in overview["admins"]}
        me = next((a for a in overview["admins"] if a["is_me"]), None)
        saved = client.put(
            f"{BASE}/settings",
            headers=auth_header(user_id=invited),
            json={"enabled": True, "recipients": {"tenant_signup_admin_alert": [str(invited)]}},
        )
        refused = client.put(
            f"{BASE}/settings",
            headers=auth_header(user_id=invited),
            json={"enabled": True, "recipients": {"tenant_signup_admin_alert": [str(disabled)]}},
        )

    assert str(invited) in ids and str(disabled) not in ids
    assert me is not None and me["has_valid_phone"] is True
    assert saved.status_code == 200
    assert refused.status_code == 422
