"""SwalaSMS: the adapter against a mocked HTTP transport (request shape,
auth, idempotency, status and error mapping exactly as the official
reference at docs.swalasms.com describes), then the tenant flow through
the real API: sealed write-only key, sender ID check, explicit test SMS,
signed delivery webhooks (HMAC-SHA256, replay-safe), tenant isolation and
roles. No request leaves the process and no real SMS is sent."""

import asyncio
import hashlib
import hmac
import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.integrations.sms import registry
from app.integrations.sms.base import SmsCredentials, SmsStatus
from app.integrations.sms.swalasms import SwalaSmsAdapter, parse_webhook
from app.main import app
from app.services import sms as sms_module
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext, _sync_dsn
from tests.sms_helpers import FakeSms
from tests.test_sms import _admin, _enable

client = TestClient(app)
LIVE_KEY = "swl_live_SECRETkey0123456789abcd"
TEST_KEY = "swl_test_SANDBOXkey0123456789abcd"
WEBHOOK_SECRET = "whsec-swala-signing-secret-0001"
CREDS = SmsCredentials({"api_key": LIVE_KEY, "webhook_secret": WEBHOOK_SECRET})
UID = "9f2c1e3a-4b7d-4e2b-9c3e-2f6a7d8b1c4e"


def _adapter(handler: Callable[[httpx.Request], httpx.Response]) -> SwalaSmsAdapter:
    return SwalaSmsAdapter(transport=httpx.MockTransport(handler))


def _accepted(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        202,
        json={
            "success": True,
            "request_uid": "7b19fc2a-6d2b-47c7-95fc-d49ae6d03528",
            "mode": "live",
            "idempotent_replay": False,
            "data": {
                "uid": UID,
                "recipient": "+255712345678",
                "sender_id": "MWANGA",
                "units": 1,
                "status": "queued",
                "queued_at": "2026-12-06T09:00:00+00:00",
                "sent_at": None,
                "delivered_at": None,
                "failure_reason": None,
            },
        },
    )


def _send(adapter: SwalaSmsAdapter, creds: SmsCredentials = CREDS, env: str = "live") -> Any:
    return asyncio.run(
        adapter.send_sms(
            creds,
            to="255712345678",
            body="Hello",
            sender_id="MWANGA",
            reference="0f" * 16,
            environment=env,
        )
    )


def _error(status: int, code: str, acceptance: str = "DEFINITELY_NOT_ACCEPTED") -> Any:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status,
            json={
                "success": False,
                "request_uid": "x",
                "error_code": code,
                "acceptance_state": acceptance,
                "message": "refused",
            },
        )

    return handler


# --- adapter ---------------------------------------------------------------------------


def test_send_request_matches_the_reference() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _accepted(request)

    outcome = _send(_adapter(handler))
    request = seen[0]
    assert request.method == "POST"
    assert str(request.url) == "https://api.swalasms.com/v1/sms/messages"
    assert request.headers["Authorization"] == f"Bearer {LIVE_KEY}"
    assert request.headers["Content-Type"] == "application/json"
    # Our own message id: a retry can never send twice.
    assert request.headers["Idempotency-Key"] == "0f" * 16
    assert json.loads(request.content) == {
        "recipient": "+255712345678",
        "sender_id": "MWANGA",
        "body": "Hello",
    }
    assert outcome.status is SmsStatus.SENT
    assert outcome.provider_reference == UID
    assert outcome.provider_status == "queued"
    assert outcome.error_code is None


def test_key_must_match_the_mode() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return _accepted(request)

    adapter = _adapter(handler)
    # A sandbox key on a live gateway, or a live key on a test gateway, is
    # refused before any request.
    assert _send(adapter, SmsCredentials({"api_key": TEST_KEY}), "live").error_code == (
        "key_environment_mismatch"
    )
    assert _send(adapter, CREDS, "test").error_code == "key_environment_mismatch"
    assert calls == []
    assert _send(adapter, SmsCredentials({"api_key": TEST_KEY}), "test").status is SmsStatus.SENT
    verify = asyncio.run(adapter.verify_configuration(CREDS, environment="test"))
    assert verify.ok is False and verify.error_code == "key_environment_mismatch"


@pytest.mark.parametrize(
    ("status", "code", "expected", "error", "transient"),
    [
        (401, "AUTHENTICATION_FAILED", SmsStatus.FAILED, "auth_failed", False),
        (422, "INVALID_SENDER", SmsStatus.REJECTED, "invalid_sender", False),
        (422, "INVALID_RECIPIENT", SmsStatus.REJECTED, "invalid_recipient", False),
        (422, "INSUFFICIENT_BALANCE", SmsStatus.REJECTED, "insufficient_balance", False),
        (422, "POLICY_BLOCKED", SmsStatus.REJECTED, "policy_blocked", False),
        (422, "DAILY_LIMIT_REACHED", SmsStatus.REJECTED, "daily_limit_reached", False),
        (422, "SOMETHING_NEW", SmsStatus.REJECTED, "rejected", False),
        (400, "POLICY_BLOCKED", SmsStatus.REJECTED, "invalid_request", False),
        (409, "IDEMPOTENCY_CONFLICT", SmsStatus.FAILED, "idempotency_conflict", False),
        (429, "RATE_LIMITED", SmsStatus.FAILED, "rate_limited", True),
        (503, "TEMPORARY_UNAVAILABLE", SmsStatus.UNKNOWN, "provider_unavailable", True),
        (502, "", SmsStatus.FAILED, "provider_unavailable", True),
    ],
)
def test_errors_are_mapped_and_only_transient_ones_retried(
    status: int, code: str, expected: SmsStatus, error: str, transient: bool
) -> None:
    outcome = _send(_adapter(_error(status, code)))
    assert outcome.status is expected
    assert outcome.error_code == error
    assert outcome.transient is transient
    assert outcome.provider_reference is None


def test_network_failures_are_retryable_thanks_to_idempotency() -> None:
    def refused(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    def slow(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    connect = _send(_adapter(refused))
    assert (connect.status, connect.transient) == (SmsStatus.FAILED, True)
    timeout = _send(_adapter(slow))
    # Outcome unknown, but a retry reuses the Idempotency-Key.
    assert (timeout.status, timeout.error_code, timeout.transient) == (
        SmsStatus.UNKNOWN,
        "timeout",
        True,
    )


def test_accepted_without_an_id_is_unknown() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(202, json={"success": True, "data": {"status": "queued"}})

    outcome = _send(_adapter(handler))
    assert outcome.status is SmsStatus.UNKNOWN
    assert outcome.error_code == "unreadable_response"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("queued", SmsStatus.SENT),
        ("processing", SmsStatus.SENT),
        ("scheduled", SmsStatus.SENT),
        ("sent", SmsStatus.SENT),
        ("delivered", SmsStatus.DELIVERED),
        ("DELIVERED", SmsStatus.DELIVERED),
        ("failed", SmsStatus.FAILED),
        ("expired", SmsStatus.UNKNOWN),
        ("", SmsStatus.UNKNOWN),
        (None, SmsStatus.UNKNOWN),
    ],
)
def test_status_normalization_never_guesses_delivered(raw: str | None, expected: SmsStatus) -> None:
    assert SwalaSmsAdapter().normalize_status(raw) is expected


def test_status_lookup_and_balance() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {LIVE_KEY}"
        if request.url.path == f"/v1/sms/messages/{UID}":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {
                        "uid": UID,
                        "status": "delivered",
                        "delivered_at": "2026-12-06T09:00:07+00:00",
                    },
                },
            )
        assert request.url.path == "/v1/balance"
        return httpx.Response(
            200, json={"success": True, "data": {"balance": 1250, "currency": "SMS"}}
        )

    adapter = _adapter(handler)
    report = asyncio.run(adapter.get_delivery_status(CREDS, provider_reference=UID))
    assert report is not None
    assert report.status is SmsStatus.DELIVERED
    assert report.done_at is not None and report.done_at.isoformat().startswith("2026-12-06T09")
    balance = asyncio.run(adapter.get_balance(CREDS))
    assert (balance.available, balance.display) == (True, "1,250 SMS")
    assert asyncio.run(adapter.verify_configuration(CREDS, environment="live")).ok is True


def test_verification_never_sends() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(f"{request.method} {request.url.path}")
        return httpx.Response(401, json={"success": False, "error_code": "AUTHENTICATION_FAILED"})

    result = asyncio.run(_adapter(handler).verify_configuration(CREDS, environment="live"))
    assert result.ok is False and result.error_code == "auth_failed"
    assert paths == ["GET /v1/balance"]


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        ([{"sender_id": "MWANGA", "status": "approved", "is_usable": True}], None),
        ([{"sender_id": "mwanga", "status": "approved", "is_usable": True}], None),
        ([{"sender_id": "MWANGA", "status": "pending", "is_usable": False}], "sender_id_pending"),
        (
            [{"sender_id": "MWANGA", "status": "rejected", "is_usable": False}],
            "sender_id_rejected",
        ),
        (
            [{"sender_id": "OTHER", "status": "approved", "is_usable": True}],
            "sender_id_not_on_account",
        ),
    ],
)
def test_sender_id_check(entries: list[dict[str, Any]], expected: str | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/sender-ids"
        return httpx.Response(200, json={"success": True, "data": entries})

    assert asyncio.run(_adapter(handler).verify_sender_id(CREDS, "MWANGA")) == expected


def test_sender_id_check_defers_when_the_key_cannot_read_senders() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"success": False})

    assert asyncio.run(_adapter(handler).verify_sender_id(CREDS, "MWANGA")) is None


def test_webhook_signature_is_hmac_sha256_of_the_exact_body() -> None:
    body = b'{"event":"sms.delivered","message_id":"x","status":"delivered"}'
    good = hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert SwalaSmsAdapter.verify_signature(CREDS, body, good) is True
    assert SwalaSmsAdapter.verify_signature(CREDS, body, good.upper()) is True
    assert SwalaSmsAdapter.verify_signature(CREDS, body + b" ", good) is False
    assert SwalaSmsAdapter.verify_signature(CREDS, body, "0" * 64) is False
    assert SwalaSmsAdapter.verify_signature(CREDS, body, None) is False
    # No secret stored: nothing verifies.
    no_secret = SmsCredentials({"api_key": LIVE_KEY})
    assert SwalaSmsAdapter.verify_signature(no_secret, body, good) is False


def test_webhook_parsing_ignores_non_sms_events() -> None:
    parsed = parse_webhook(
        {
            "event": "sms.failed",
            "message_id": UID,
            "status": "failed",
            "delivered_at": None,
        }
    )
    assert parsed == (UID, "failed", None)
    assert parse_webhook({"event": "wallet.topup.completed", "order_uid": "x"}) is None
    assert parse_webhook({"event": "sms.delivered"}) is None
    assert parse_webhook(["not", "a", "dict"]) is None


def test_credentials_never_print_their_values() -> None:
    assert LIVE_KEY not in repr(CREDS) and WEBHOOK_SECRET not in str(CREDS)


# --- tenant flow through the API -------------------------------------------------------


@pytest.fixture
def swala(fake_sms: FakeSms) -> Iterator[dict[str, Any]]:
    """SwalaSMS over a mocked transport. `state` controls the sender-ID
    list and records every send body and Idempotency-Key."""
    state: dict[str, Any] = {
        "sent": [],
        "keys": [],
        "auth": [],
        "senders": [{"sender_id": "MWANGA", "status": "approved", "is_usable": True}],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        state["auth"].append(request.headers.get("Authorization"))
        if request.url.path == "/v1/balance":
            return httpx.Response(200, json={"success": True, "data": {"balance": 40}})
        if request.url.path == "/v1/sender-ids":
            return httpx.Response(200, json={"success": True, "data": state["senders"]})
        if request.method == "GET" and request.url.path.startswith("/v1/sms/messages/"):
            uid = request.url.path.rsplit("/", 1)[-1]
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {
                        "uid": uid,
                        "status": "delivered",
                        "delivered_at": "2026-12-06T09:00:07+00:00",
                    },
                },
            )
        state["sent"].append(json.loads(request.content))
        state["keys"].append(request.headers.get("Idempotency-Key"))
        return httpx.Response(
            202,
            json={
                "success": True,
                "data": {
                    "uid": f"00000000-0000-4000-9000-{len(state['sent']):012d}",
                    "status": "queued",
                },
            },
        )

    registry.register_adapter(SwalaSmsAdapter(transport=httpx.MockTransport(handler)))
    yield state
    registry.unregister_adapter("swalasms")


def _connect(headers: dict[str, str], **extra: Any) -> dict[str, Any]:
    body = {
        "provider": "swalasms",
        "sender_id": "MWANGA",
        "credentials": {"api_key": LIVE_KEY},
        **extra,
    }
    response = client.post("/api/v1/sms/gateways", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return dict(response.json()["data"])


def _sign(body: bytes, secret: str = WEBHOOK_SECRET) -> dict[str, str]:
    return {
        "X-SwalaSMS-Signature": hmac.new(secret.encode(), body, hashlib.sha256).hexdigest(),
        "Content-Type": "application/json",
    }


def test_connect_seals_the_key_verifies_and_sends_nothing(swala: dict[str, Any]) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        gateway = _connect(headers)
        overview = client.get("/api/v1/sms/gateways", headers=headers)
        with psycopg.connect(_sync_dsn(), autocommit=True) as conn:
            stored = conn.execute(
                "SELECT credentials_encrypted FROM tenant_sms_gateways WHERE id = %s",
                (gateway["id"],),
            ).fetchone()
    assert gateway["status"] == "pending_test"
    assert gateway["last_verified_at"] is not None and gateway["last_error"] is None
    assert gateway["credential_hints"] == {"api_key": "••••abcd", "webhook_secret": None}
    assert gateway["webhook_url"] is None or gateway["webhook_url"].endswith(
        f"/webhooks/sms/swalasms/{gateway['id']}"
    )
    assert swala["sent"] == []
    assert swala["auth"] and all(a == f"Bearer {LIVE_KEY}" for a in swala["auth"])
    assert stored is not None and LIVE_KEY not in stored[0]
    assert LIVE_KEY not in overview.text


def test_an_unapproved_sender_fails_verification(swala: dict[str, Any]) -> None:
    swala["senders"] = [{"sender_id": "MWANGA", "status": "pending", "is_usable": False}]
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        gateway = _connect(headers)
    assert gateway["status"] == "failed"
    assert gateway["last_error"] == "sender_id_pending"


def test_test_sms_activates_in_english_or_swahili(swala: dict[str, Any]) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        gateway = _connect(headers)
        tested = client.post(
            f"/api/v1/sms/gateways/{gateway['id']}/test",
            headers=headers,
            json={"phone": "0712345678", "language": "sw"},
        )
        assert tested.status_code == 200, tested.text
        data = tested.json()["data"]
        assert data["gateway"]["status"] == "active" and data["gateway"]["is_default"] is True
        message = data["message"]
        assert message["status"] == "sent"
        assert message["sender_id"] == "MWANGA"
        assert message["provider_reference"] == "00000000-0000-4000-9000-000000000001"
        assert message["recipient_masked"] == "25571****678"
        assert swala["sent"] == [
            {
                "recipient": "+255712345678",
                "sender_id": "MWANGA",
                "body": (
                    "Jaribio la SMS la Infinity Billing. "
                    "Muunganisho wa SwalaSMS unafanya kazi."
                ),
            }
        ]
        assert swala["keys"] == [message["id"].replace("-", "")]

        client.post(
            f"/api/v1/sms/gateways/{gateway['id']}/test",
            headers=headers,
            json={"phone": "+255 712 345 678"},
        )
        assert swala["sent"][-1]["body"] == (
            "Infinity Billing SMS test. Your SwalaSMS integration is working."
        )
        log = client.get("/api/v1/sms/messages", headers=headers).json()["data"]
        assert len(log) == 2
        stats = client.get("/api/v1/sms/gateways", headers=headers).json()["data"]["gateways"][0]
        assert stats["stats"]["sent_30d"] == 2


def test_signed_webhook_updates_once_and_refuses_forgeries(swala: dict[str, Any]) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        _, other = _admin(ctx, name="Other ISP")
        gateway = _connect(
            headers, credentials={"api_key": LIVE_KEY, "webhook_secret": WEBHOOK_SECRET}
        )
        message = client.post(
            f"/api/v1/sms/gateways/{gateway['id']}/test",
            headers=headers,
            json={"phone": "0712345678"},
        ).json()["data"]["message"]
        url = f"/api/v1/webhooks/sms/swalasms/{gateway['id']}"
        body = json.dumps(
            {
                "event": "sms.delivered",
                "message_id": message["provider_reference"],
                "to": "0712345678",
                "status": "delivered",
                "sender_id": "MWANGA",
                "error": None,
                "delivered_at": "2026-12-06T12:15:00+03:00",
                "timestamp": 1796548500,
            }
        ).encode()

        assert client.post(url, content=body).status_code == 401
        assert client.post(url, content=body, headers=_sign(body, "wrong")).status_code == 401
        tampered = body.replace(b"delivered", b"failed", 1)
        assert client.post(url, content=tampered, headers=_sign(body)).status_code == 401
        # The same signed body sent to another gateway (or provider) is refused.
        other_gateway = _connect(other)
        assert (
            client.post(
                f"/api/v1/webhooks/sms/swalasms/{other_gateway['id']}",
                content=body,
                headers=_sign(body),
            ).status_code
            == 401
        )
        assert client.post(
            f"/api/v1/webhooks/sms/nextsms/{gateway['id']}", content=body
        ).status_code in (400, 401)

        def row() -> dict[str, Any]:
            log = client.get("/api/v1/sms/messages", headers=headers).json()["data"]
            return dict(next(m for m in log if m["id"] == message["id"]))

        assert row()["status"] == "sent"
        assert client.post(url, content=body, headers=_sign(body)).status_code == 200
        first = row()
        assert first["status"] == "delivered"
        assert first["delivered_at"].startswith("2026-12-06T09:15:00")
        # Replaying it changes nothing at all.
        assert client.post(url, content=body, headers=_sign(body)).status_code == 200
        assert row() == first
        # A later "failed" can't undo a delivery.
        failed = body.replace(b'"sms.delivered"', b'"sms.failed"').replace(
            b'"status": "delivered"', b'"status": "failed"'
        )
        assert client.post(url, content=failed, headers=_sign(failed)).status_code == 200
        assert row() == first
        # Top-up events are authentic but not ours: acknowledged, ignored.
        topup = b'{"event":"wallet.topup.completed","order_uid":"x","timestamp":1}'
        assert client.post(url, content=topup, headers=_sign(topup)).status_code == 200


def test_failed_webhook_marks_failed(swala: dict[str, Any]) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        gateway = _connect(
            headers, credentials={"api_key": LIVE_KEY, "webhook_secret": WEBHOOK_SECRET}
        )
        message = client.post(
            f"/api/v1/sms/gateways/{gateway['id']}/test",
            headers=headers,
            json={"phone": "0712345678"},
        ).json()["data"]["message"]
        body = json.dumps(
            {
                "event": "sms.failed",
                "message_id": message["provider_reference"],
                "status": "failed",
                "error": "Number unreachable",
                "delivered_at": None,
            }
        ).encode()
        url = f"/api/v1/webhooks/sms/swalasms/{gateway['id']}"
        assert client.post(url, content=body, headers=_sign(body)).status_code == 200
        log = client.get("/api/v1/sms/messages", headers=headers).json()["data"]
        assert log[0]["status"] == "failed" and log[0]["delivered_at"] is None


def test_status_lookup_refreshes_a_message(swala: dict[str, Any]) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        gateway = _connect(headers)
        message = client.post(
            f"/api/v1/sms/gateways/{gateway['id']}/test",
            headers=headers,
            json={"phone": "0712345678"},
        ).json()["data"]["message"]
        refreshed = client.post(
            f"/api/v1/sms/gateways/messages/{message['id']}/refresh", headers=headers
        )
    assert refreshed.status_code == 200
    assert refreshed.json()["data"]["status"] == "delivered"


def test_adding_a_webhook_secret_keeps_the_key_and_the_activation(
    swala: dict[str, Any],
) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _admin(ctx)
        gateway = _connect(headers)
        client.post(
            f"/api/v1/sms/gateways/{gateway['id']}/test",
            headers=headers,
            json={"phone": "0712345678"},
        )
        updated = client.put(
            f"/api/v1/sms/gateways/{gateway['id']}/credentials",
            headers=headers,
            json={"credentials": {"webhook_secret": WEBHOOK_SECRET}},
        )
        assert updated.status_code == 200, updated.text
        data = updated.json()["data"]
        assert data["status"] == "active"
        assert data["credential_hints"]["api_key"] == "••••abcd"
        assert data["credential_hints"]["webhook_secret"] == "••••0001"
        assert WEBHOOK_SECRET not in updated.text

        # A new API key must be proven again.
        rotated = client.put(
            f"/api/v1/sms/gateways/{gateway['id']}/credentials",
            headers=headers,
            json={"credentials": {"api_key": "swl_live_ROTATEDkey000000000wxyz"}},
        ).json()["data"]
        assert rotated["status"] == "pending_test"
        assert rotated["credential_hints"]["webhook_secret"] == "••••0001"

        with psycopg.connect(_sync_dsn(), autocommit=True) as conn:
            audits = conn.execute(
                "SELECT action, metadata::text FROM audit_logs WHERE tenant_id = %s",
                (tenant_id,),
            ).fetchall()
    actions = [a for a, _ in audits]
    assert "sms.gateway_connected" in actions
    assert actions.count("sms.gateway_credentials_replaced") == 2
    assert "sms.gateway_test_sent" in actions
    for _, metadata in audits:
        assert LIVE_KEY not in metadata and WEBHOOK_SECRET not in metadata
        assert "ROTATED" not in metadata


def test_changing_the_sender_requires_a_new_test(swala: dict[str, Any]) -> None:
    swala["senders"].append({"sender_id": "MWANGA NET", "status": "approved", "is_usable": True})
    with SeededContext() as ctx:
        tenant_id, headers = _admin(ctx)
        gateway = _connect(headers)
        client.post(
            f"/api/v1/sms/gateways/{gateway['id']}/test",
            headers=headers,
            json={"phone": "0712345678"},
        )
        changed = client.put(
            f"/api/v1/sms/gateways/{gateway['id']}/sender",
            headers=headers,
            json={"sender_id": "MWANGA NET"},
        ).json()["data"]
        assert changed["sender_id"] == "MWANGA NET"
        assert changed["status"] == "pending_test"
        bad = client.put(
            f"/api/v1/sms/gateways/{gateway['id']}/sender",
            headers=headers,
            json={"sender_id": "NOT;VALID"},
        )
        assert bad.status_code == 422
        with psycopg.connect(_sync_dsn(), autocommit=True) as conn:
            audit = conn.execute(
                "SELECT metadata->>'sender_id' FROM audit_logs "
                "WHERE tenant_id = %s AND action = 'sms.gateway_sender_changed'",
                (tenant_id,),
            ).fetchall()
    assert audit == [("MWANGA NET",)]


def test_reverify_sends_nothing(swala: dict[str, Any]) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        gateway = _connect(headers)
        verified = client.post(f"/api/v1/sms/gateways/{gateway['id']}/verify", headers=headers)
    assert verified.status_code == 200
    assert verified.json()["data"]["last_error"] is None
    assert swala["sent"] == []


def test_sms_disabled_sends_nothing(swala: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        gateway = _connect(headers)
        monkeypatch.setenv("SMS_ENABLED", "false")
        get_settings.cache_clear()
        tested = client.post(
            f"/api/v1/sms/gateways/{gateway['id']}/test",
            headers=headers,
            json={"phone": "0712345678"},
        ).json()["data"]
    assert tested["message"]["status"] == "not_sent"
    assert tested["message"]["error_code"] == "sms_disabled"
    assert tested["gateway"]["status"] != "active"
    assert swala["sent"] == []


def test_invalid_phone_is_refused_server_side(swala: dict[str, Any]) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        gateway = _connect(headers)
        for phone in ("0812345678", "25571234567", "+254712345678", "071234567x"):
            response = client.post(
                f"/api/v1/sms/gateways/{gateway['id']}/test",
                headers=headers,
                json={"phone": phone},
            )
            assert response.status_code == 422, phone
    assert swala["sent"] == []


def test_rate_limit_is_retried_with_the_same_idempotency_key(
    fake_sms: FakeSms, monkeypatch: pytest.MonkeyPatch
) -> None:
    keys: list[str | None] = []
    answers = [429, 503, 202]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path in ("/v1/balance", "/v1/sender-ids"):
            return httpx.Response(401, json={"success": False})
        keys.append(request.headers.get("Idempotency-Key"))
        code = answers.pop(0)
        if code == 202:
            return httpx.Response(
                202, json={"success": True, "data": {"uid": UID, "status": "queued"}}
            )
        return _error(
            code,
            "RATE_LIMITED" if code == 429 else "TEMPORARY_UNAVAILABLE",
            "UNKNOWN" if code == 503 else "DEFINITELY_NOT_ACCEPTED",
        )(request)

    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(sms_module, "_sleep", no_sleep)
    registry.register_adapter(SwalaSmsAdapter(transport=httpx.MockTransport(handler)))
    try:
        with SeededContext() as ctx:
            tenant_id, headers = _admin(ctx)
            gateway_id = _connect_unverified(ctx, tenant_id, headers)
            message = client.post(
                f"/api/v1/sms/gateways/{gateway_id}/test",
                headers=headers,
                json={"phone": "0712345678"},
            ).json()["data"]["message"]
    finally:
        registry.unregister_adapter("swalasms")
    assert message["status"] == "sent" and message["attempts"] == 3
    assert len(keys) == 3 and len(set(keys)) == 1


def _connect_unverified(ctx: SeededContext, tenant_id: Any, headers: dict[str, str]) -> str:
    """Connects with a key that cannot read the balance (verification
    fails), which still allows the explicit test SMS."""
    response = client.post(
        "/api/v1/sms/gateways",
        headers=headers,
        json={"provider": "swalasms", "sender_id": "MWANGA", "credentials": {"api_key": LIVE_KEY}},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def test_tenant_isolation_and_roles(swala: dict[str, Any]) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _admin(ctx)
        _, other = _admin(ctx, name="Other ISP")
        gateway = _connect(headers)
        gid = gateway["id"]
        for method, path, body in (
            ("post", f"/api/v1/sms/gateways/{gid}/test", {"phone": "0712345678"}),
            ("put", f"/api/v1/sms/gateways/{gid}/sender", {"sender_id": "OTHER"}),
            ("post", f"/api/v1/sms/gateways/{gid}/verify", None),
            ("put", f"/api/v1/sms/gateways/{gid}/credentials", {"credentials": {}}),
        ):
            kwargs: dict[str, Any] = {"headers": other}
            if body is not None:
                kwargs["json"] = body
            assert getattr(client, method)(path, **kwargs).status_code == 404, path
        assert client.get("/api/v1/sms/gateways", headers=other).json()["data"]["gateways"] == []

        care = auth_header(user_id=ctx.new_user(role_code="CUSTOMER_CARE", tenant_id=tenant_id))
        assert (
            client.put(
                f"/api/v1/sms/gateways/{gid}/sender", headers=care, json={"sender_id": "OTHER"}
            ).status_code
            == 403
        )
        assert client.post(f"/api/v1/sms/gateways/{gid}/verify", headers=care).status_code == 403
        admin = auth_header(user_id=ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None))
        view = client.get("/api/v1/super-admin/sms", headers=admin)
    assert view.status_code == 200
    assert LIVE_KEY not in view.text and "abcd" not in view.text
    assert swala["sent"] == []


def test_manual_send_requires_consent(swala: dict[str, Any]) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        gateway = _connect(headers)
        client.post(
            f"/api/v1/sms/gateways/{gateway['id']}/test",
            headers=headers,
            json={"phone": "0712345678"},
        )
        _enable(headers)
        body: dict[str, Any] = {
            "event": "network_notice",
            "language": "en",
            "message": "Maintenance tonight 22:00-23:00.",
            "recipients": ["0712345678"],
        }
        refused = client.post("/api/v1/sms/send", headers=headers, json=body)
        assert refused.status_code == 422
        sent_before = len(swala["sent"])
        ok = client.post(
            "/api/v1/sms/send", headers=headers, json={**body, "consent_confirmed": True}
        )
        assert ok.status_code == 200, ok.text
    assert len(swala["sent"]) == sent_before + 1
