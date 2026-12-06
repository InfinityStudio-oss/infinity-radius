"""Tenant SMS gateways: catalog honesty, sealed write-only credentials, the
connect -> explicit test -> active flow, default/disable/replace/
disconnect, retries, idempotency, NextSMS delivery callbacks, Super Admin
view, permissions and tenant isolation. No real SMS is sent: providers are
an in-memory fake, or NextSMS over a mocked HTTP transport."""

import asyncio
import json
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.db.session import AsyncSessionLocal
from app.integrations.sms import registry
from app.integrations.sms.base import SendOutcome, SmsCredentials, SmsStatus
from app.integrations.sms.nextsms import NextSmsAdapter
from app.main import app
from app.models.experience import TenantSmsGateway
from app.payment_gateways.credentials import CredentialIntegrityError
from app.services import sms as sms_module
from app.services.sms import SmsService
from app.services.sms_gateways import open_gateway_credentials
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext, _sync_dsn
from tests.sms_helpers import FakeSms
from tests.test_sms import _admin, _enable, _ready

client = TestClient(app)
SECRET = "fake-tenant-token-ABCDEFGH1234"


def _gateways(headers: dict[str, str]) -> dict[str, Any]:
    response = client.get("/api/v1/sms/gateways", headers=headers)
    assert response.status_code == 200, response.text
    return dict(response.json()["data"])


def _notify(tenant_id: UUID, key: str | None = None, event: str = "payment_successful") -> Any:
    async def run() -> Any:
        async with AsyncSessionLocal() as db:
            message = await SmsService(db).notify(
                tenant_id=tenant_id,
                event=event,
                phone="255712345678",
                values={"amount": "1,000", "package": "Daily", "expiry": "05 Dec 2026"},
                idempotency_key=key,
            )
            await db.commit()
            return message

    return asyncio.run(run())


# --- catalog -------------------------------------------------------------------


def test_catalog_marks_only_documented_providers_connectable(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        catalog = {p["code"]: p for p in _gateways(headers)["catalog"]}
        assert catalog["nextsms"]["availability"] == "beta"
        assert catalog["nextsms"]["connectable"] is True
        assert [f["key"] for f in catalog["nextsms"]["credential_fields"]] == [
            "api_token",
            "callback_token",
        ]
        assert catalog["swalasms"]["availability"] == "beta"
        assert catalog["swalasms"]["connectable"] is True
        assert [f["key"] for f in catalog["swalasms"]["credential_fields"]] == [
            "api_key",
            "webhook_secret",
        ]
        assert catalog["swalasms"]["docs_url"] == "https://swalasms.com/developers"
        assert "signed_webhooks" in catalog["swalasms"]["capabilities"]
        for code in ("africastalking", "blessedtexts", "kilakona"):
            assert catalog[code]["availability"] == "coming_soon"
            assert catalog[code]["connectable"] is False
            assert catalog[code]["credential_fields"] == []
            refused = client.post(
                "/api/v1/sms/gateways",
                headers=headers,
                json={"provider": code, "sender_id": "MWANGA", "credentials": {"x": "y"}},
            )
            assert refused.status_code == 409, code


# --- connect / credentials ---------------------------------------------------------


def test_connect_seals_credentials_and_sends_nothing(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        response = client.post(
            "/api/v1/sms/gateways",
            headers=headers,
            json={
                "provider": "fakesms",
                "sender_id": "MWANGA",
                "credentials": {"api_token": SECRET},
            },
        )
        assert response.status_code == 201, response.text
        data = response.json()["data"]
        assert SECRET not in response.text
        assert data["status"] == "pending_test"
        assert data["is_default"] is False
        assert data["credential_hints"] == {"api_token": "••••1234"}
        assert data["last_verified_at"] is not None
        assert fake_sms.sent == []  # connecting never sends

        with psycopg.connect(_sync_dsn()) as conn:
            stored = conn.execute(
                "SELECT credentials_encrypted, credential_hints::text FROM tenant_sms_gateways "
                "WHERE id = %s",
                (data["id"],),
            ).fetchone()
            audit = conn.execute(
                "SELECT string_agg(metadata::text, ' ') FROM audit_logs WHERE target_id = %s",
                (data["id"],),
            ).fetchone()
        assert stored is not None and SECRET not in stored[0] and SECRET not in stored[1]
        assert audit is not None and audit[0] and SECRET not in audit[0]


def test_bad_credentials_are_reported_and_unknown_fields_refused(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        bad = client.post(
            "/api/v1/sms/gateways",
            headers=headers,
            json={
                "provider": "fakesms",
                "sender_id": "MWANGA",
                "credentials": {"api_token": "bad-token"},
            },
        ).json()["data"]
        assert bad["status"] == "failed" and bad["last_error"] == "auth_failed"
        assert (
            client.post(
                "/api/v1/sms/gateways",
                headers=headers,
                json={
                    "provider": "fakesms",
                    "sender_id": "MWANGA",
                    "credentials": {"api_token": "x", "password": "y"},
                },
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/sms/gateways",
                headers=headers,
                json={"provider": "fakesms", "sender_id": "<b>", "credentials": {"api_token": "x"}},
            ).status_code
            == 422
        )


def test_ciphertext_is_bound_to_its_gateway(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        _, mine = _admin(ctx)
        _, theirs = _admin(ctx, name="Other ISP")
        my_id = _ready(mine, fake_sms)
        their_id = _ready(theirs, fake_sms, token="their-token")
        with psycopg.connect(_sync_dsn(), autocommit=True) as conn:
            conn.execute(
                "UPDATE tenant_sms_gateways SET credentials_encrypted = "
                "(SELECT credentials_encrypted FROM tenant_sms_gateways WHERE id = %s) "
                "WHERE id = %s",
                (my_id, their_id),
            )

        async def open_theirs() -> None:
            async with AsyncSessionLocal() as db:
                row = await db.get(TenantSmsGateway, UUID(their_id))
                assert row is not None
                open_gateway_credentials(row)

        with pytest.raises(CredentialIntegrityError):
            asyncio.run(open_theirs())


# --- test / default / disable / replace / disconnect ----------------------------------


def test_only_an_explicit_test_activates_and_defaults(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _admin(ctx)
        _enable(headers, payment_successful=True)
        gateway_id = client.post(
            "/api/v1/sms/gateways",
            headers=headers,
            json={"provider": "fakesms", "sender_id": "MWANGA", "credentials": {"api_token": "t"}},
        ).json()["data"]["id"]
        # Pending test: cannot be default, and events are not sent.
        assert (
            client.post(f"/api/v1/sms/gateways/{gateway_id}/default", headers=headers).status_code
            == 409
        )
        message = _notify(tenant_id)
        assert message.status == "not_sent" and fake_sms.sent == []

        tested = client.post(
            f"/api/v1/sms/gateways/{gateway_id}/test", headers=headers, json={"phone": "0712345678"}
        ).json()["data"]
        assert tested["gateway"]["status"] == "active"
        assert tested["gateway"]["is_default"] is True
        assert tested["message"]["event"] == "test_message"
        assert tested["message"]["recipient_masked"] == "25571****678"
        assert fake_sms.sent[0]["to"] == "255712345678"
        assert fake_sms.sent[0]["sender_id"] == "MWANGA"

        assert _notify(tenant_id).status == "sent"


def test_disable_replace_and_disconnect(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _admin(ctx)
        _enable(headers, payment_successful=True)
        gateway_id = _ready(headers, fake_sms)

        replaced = client.put(
            f"/api/v1/sms/gateways/{gateway_id}/credentials",
            headers=headers,
            json={"credentials": {"api_token": "new-token-XYZ"}},
        ).json()["data"]
        # New credentials must be proven again before anything is sent.
        assert replaced["status"] == "pending_test"
        assert _notify(tenant_id).status == "not_sent"
        client.post(
            f"/api/v1/sms/gateways/{gateway_id}/test", headers=headers, json={"phone": "0712345678"}
        )
        assert fake_sms.tokens[-1] == "new-token-XYZ"

        disabled = client.post(f"/api/v1/sms/gateways/{gateway_id}/disable", headers=headers)
        assert disabled.json()["data"]["status"] == "disabled"
        assert disabled.json()["data"]["is_default"] is False
        sent_before = len(fake_sms.sent)
        assert _notify(tenant_id).status == "not_sent"
        assert len(fake_sms.sent) == sent_before

        assert (
            client.delete(f"/api/v1/sms/gateways/{gateway_id}", headers=headers).status_code == 200
        )
        assert _gateways(headers)["gateways"] == []


# --- retries & idempotency ---------------------------------------------------------------


class FlakySms(FakeSms):
    code = "flakysms"
    name = "Flaky SMS"

    def __init__(self, outcomes: list[SendOutcome]) -> None:
        super().__init__()
        self.outcomes = outcomes
        self.calls = 0

    async def send_sms(self, credentials: SmsCredentials, **kwargs: Any) -> SendOutcome:
        self.calls += 1
        if self.calls == 1:  # the activating test SMS
            return SendOutcome(SmsStatus.SENT, provider_reference="t")
        return self.outcomes.pop(0)


@pytest.fixture
def flaky(fake_sms: FakeSms, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[FlakySms]]:
    holder: list[FlakySms] = []

    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(sms_module, "_sleep", no_sleep)
    yield holder
    registry.unregister_adapter("flakysms")


def _flaky_tenant(ctx: SeededContext, adapter: FlakySms) -> UUID:
    registry.register_adapter(adapter)
    tenant_id, headers = _admin(ctx)
    _enable(headers, payment_successful=True)
    gateway_id = client.post(
        "/api/v1/sms/gateways",
        headers=headers,
        json={"provider": "flakysms", "sender_id": "MWANGA", "credentials": {"api_token": "t"}},
    ).json()["data"]["id"]
    client.post(
        f"/api/v1/sms/gateways/{gateway_id}/test", headers=headers, json={"phone": "0712345678"}
    )
    return tenant_id


def test_transient_failures_are_retried_then_recorded(flaky: list[FlakySms]) -> None:
    transient = SendOutcome(SmsStatus.FAILED, error_code="provider_unavailable", transient=True)
    adapter = FlakySms([transient, transient, SendOutcome(SmsStatus.SENT, provider_reference="r")])
    with SeededContext() as ctx:
        message = _notify(_flaky_tenant(ctx, adapter))
        assert message.status == "sent" and message.attempts == 3

    adapter = FlakySms([transient, transient, transient, transient])
    with SeededContext() as ctx:
        message = _notify(_flaky_tenant(ctx, adapter))
        assert message.status == "failed" and message.attempts == 3
        assert adapter.outcomes  # the fourth was never attempted


def test_unknown_and_permanent_outcomes_are_never_retried(flaky: list[FlakySms]) -> None:
    adapter = FlakySms(
        [
            SendOutcome(SmsStatus.UNKNOWN, error_code="timeout"),
            SendOutcome(
                SmsStatus.REJECTED, error_code="rejected_dnd", provider_status="REJECTED_DND"
            ),
        ]
    )
    with SeededContext() as ctx:
        tenant_id = _flaky_tenant(ctx, adapter)
        first = _notify(tenant_id)
        assert first.status == "unknown" and first.attempts == 1
        second = _notify(tenant_id)
        assert second.status == "rejected" and second.provider_status == "REJECTED_DND"
        assert second.attempts == 1


def test_idempotency_key_sends_an_event_once(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _admin(ctx)
        _ready(headers, fake_sms)
        _enable(headers, payment_successful=True)
        assert _notify(tenant_id, key="tx-1") is not None
        assert _notify(tenant_id, key="tx-1") is None
        assert _notify(tenant_id, key="tx-2") is not None
        assert len(fake_sms.sent) == 2


# --- NextSMS delivery callback ----------------------------------------------------------


@pytest.fixture
def mocked_nextsms(fake_sms: FakeSms) -> Iterator[list[dict[str, Any]]]:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v2/balance":
            return httpx.Response(200, json={"display": "10 TZS"})
        sent.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "messages": [
                    {
                        "status": {"groupName": "PENDING", "name": "ENROUTE (SENT)"},
                        "messageId": f"9000{len(sent)}",
                    }
                ]
            },
        )

    registry._ADAPTERS["nextsms"] = NextSmsAdapter(transport=httpx.MockTransport(handler))
    yield sent
    registry._ADAPTERS["nextsms"] = NextSmsAdapter()


def test_nextsms_callback_requires_the_tenant_verify_token(
    mocked_nextsms: list[dict[str, Any]],
) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        _, other = _admin(ctx, name="Other ISP")
        gateway = client.post(
            "/api/v1/sms/gateways",
            headers=headers,
            json={
                "provider": "nextsms",
                "sender_id": "MWANGA",
                "credentials": {"api_token": SECRET, "callback_token": "verify-me-123456"},
            },
        ).json()["data"]
        tested = client.post(
            f"/api/v1/sms/gateways/{gateway['id']}/test",
            headers=headers,
            json={"phone": "0712345678"},
        ).json()["data"]
        assert tested["message"]["status"] == "sent"
        assert mocked_nextsms[0]["from"] == "MWANGA"
        reference = tested["message"]["provider_reference"]
        url = f"/api/v1/webhooks/sms/nextsms/{gateway['id']}"

        for token in ("wrong", None, ""):
            body = {"token": token, "messageId": reference, "status": "DELIVERED", "id": "73"}
            assert client.post(url, json=body).status_code in (400, 401)
        ok = client.post(
            url,
            json={"token": "verify-me-123456", "messageId": reference, "status": "DELIVERED"},
        )
        assert ok.status_code == 200
        rows = client.get("/api/v1/sms/messages", headers=headers).json()["data"]
        delivered = next(r for r in rows if r["provider_reference"] == reference)
        assert delivered["status"] == "delivered" and delivered["delivered_at"]

        # A late "sent" never moves a delivered message backwards.
        client.post(
            url, json={"token": "verify-me-123456", "messageId": reference, "status": "ACCEPTED"}
        )
        rows = client.get("/api/v1/sms/messages", headers=headers).json()["data"]
        assert (
            next(r for r in rows if r["provider_reference"] == reference)["status"] == "delivered"
        )
        # Another tenant cannot see or touch this gateway.
        assert (
            client.post(f"/api/v1/sms/gateways/{gateway['id']}/disable", headers=other).status_code
            == 404
        )


# --- permissions, Super Admin, isolation ----------------------------------------------------


def test_permissions(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _admin(ctx)
        gateway_id = _ready(headers, fake_sms)
        care = auth_header(user_id=ctx.new_user(role_code="CUSTOMER_CARE", tenant_id=tenant_id))
        assert _gateways(care)["can_manage"] is False
        for method, path, body in (
            (
                "post",
                "/api/v1/sms/gateways",
                {"provider": "fakesms", "sender_id": "ABC", "credentials": {}},
            ),
            ("post", f"/api/v1/sms/gateways/{gateway_id}/test", {"phone": "0712345678"}),
            ("post", f"/api/v1/sms/gateways/{gateway_id}/disable", None),
            ("delete", f"/api/v1/sms/gateways/{gateway_id}", None),
            ("get", f"/api/v1/sms/gateways/{gateway_id}/balance", None),
        ):
            kwargs: dict[str, Any] = {"headers": care}
            if body is not None:
                kwargs["json"] = body
            assert getattr(client, method)(path, **kwargs).status_code == 403, path
        tech = auth_header(
            user_id=ctx.new_user(role_code="NETWORK_TECHNICIAN", tenant_id=tenant_id)
        )
        assert client.get("/api/v1/sms/gateways", headers=tech).status_code == 403


def test_super_admin_sees_health_but_never_credentials(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _admin(ctx)
        _ready(headers, fake_sms, token=SECRET)
        admin = auth_header(user_id=ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None))
        response = client.get("/api/v1/super-admin/sms", headers=admin)
        assert response.status_code == 200, response.text
        assert SECRET not in response.text and "credentials" not in response.text
        row = next(r for r in response.json()["data"] if r["tenant_id"] == str(tenant_id))
        assert row["provider"] == "fakesms" and row["gateway_status"] == "active"
        assert client.get("/api/v1/super-admin/sms", headers=headers).status_code == 403


def test_each_tenant_sends_only_through_its_own_gateway(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        mine_id, mine = _admin(ctx)
        theirs_id, theirs = _admin(ctx, name="Other ISP")
        _ready(mine, fake_sms, token="mine-token")
        _ready(theirs, fake_sms, token="their-token")
        _enable(mine, payment_successful=True)
        _enable(theirs, payment_successful=True)
        _notify(mine_id)
        _notify(theirs_id)
        assert fake_sms.tokens == ["mine-token", "their-token"]
