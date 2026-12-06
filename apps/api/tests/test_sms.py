"""SMS: safe templates, honest provider status, opt-in events, masked
delivery log, tenant isolation — and no real SMS is ever sent (the only
adapter registered in this file is an in-memory fake, connected per tenant
through the real /sms/gateways flow)."""

import asyncio
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.main import app
from app.services.sms import SmsService
from app.services.sms_templates import (
    SAMPLE_VALUES,
    TemplateError,
    render,
    segments,
    validate_template,
)
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext
from tests.sms_helpers import FakeSms

client = TestClient(app)


def _ready(headers: dict[str, str], fake: FakeSms, token: str = "tok-123") -> str:
    """Connects the fake provider for this tenant through the real API and
    sends the explicit test SMS that activates it. Returns the gateway id."""
    connected = client.post(
        "/api/v1/sms/gateways",
        headers=headers,
        json={"provider": "fakesms", "sender_id": "INFINITY", "credentials": {"api_token": token}},
    )
    assert connected.status_code == 201, connected.text
    gateway_id = str(connected.json()["data"]["id"])
    tested = client.post(
        f"/api/v1/sms/gateways/{gateway_id}/test", headers=headers, json={"phone": "0700000001"}
    )
    assert tested.status_code == 200, tested.text
    assert tested.json()["data"]["gateway"]["status"] == "active"
    fake.sent.clear()
    fake.tokens.clear()
    return gateway_id


def _admin(ctx: SeededContext, name: str = "Mwanga WiFi") -> tuple[UUID, dict[str, str]]:
    tenant_id = ctx.new_tenant(name=name)
    return tenant_id, auth_header(
        user_id=ctx.new_user(role_code="TENANT_ADMIN", tenant_id=tenant_id)
    )


def _enable(headers: dict[str, str], **events: bool) -> None:
    response = client.put(
        "/api/v1/sms/settings",
        headers=headers,
        json={"enabled": True, "default_language": "sw", "events": events},
    )
    assert response.status_code == 200, response.text


# --- templates ---------------------------------------------------------------


def test_default_templates_render_in_english_and_swahili() -> None:
    values = {"amount": "1,000", "package": "Daily WiFi", "expiry": "05 Dec 2026 18:30"}
    en = render(validate_template("payment_successful", (
        "Your payment of TZS {amount} was successful. "
        "Your {package} package is active until {expiry}."
    )), values)
    assert en == (
        "Your payment of TZS 1,000 was successful. "
        "Your Daily WiFi package is active until 05 Dec 2026 18:30."
    )
    sw = render(
        "Malipo yako ya TZS {amount} yamefanikiwa. "
        "Kifurushi chako cha {package} kinatumika hadi {expiry}.",
        values,
    )
    assert sw.startswith("Malipo yako ya TZS 1,000 yamefanikiwa.")


@pytest.mark.parametrize(
    "body",
    [
        "Paid {amount.__class__}",
        "Paid {0}",
        "Paid {amount!r}",
        "Paid {amount:>10}",
        "Paid {{amount}}",
        "Paid {amount",
        "Paid amount}",
        "Your code {voucher_code}",  # not available for this event
        "{__import__}",
        "",
        "x" * 500,
    ],
)
def test_unsafe_or_invalid_templates_are_rejected(body: str) -> None:
    with pytest.raises(TemplateError):
        validate_template("payment_successful", body)


def test_rendering_never_evaluates_values() -> None:
    out = render("{package}", {"package": "{amount} \x00<b>"})
    # Substituted values are inserted literally (control chars removed),
    # never re-expanded as placeholders.
    assert out == "{amount} <b>"
    assert render("Hi {package}", {}) == "Hi "


def test_segment_counting() -> None:
    assert segments("a" * 160) == 1
    assert segments("a" * 161) == 2
    assert segments("Habari 😀") == 1
    # UCS-2 counts UTF-16 units: 71 emoji = 142 units = 3 parts of 67.
    assert segments("😀" * 71) == 3


# --- provider status & secrets -------------------------------------------------


def test_without_a_connected_gateway_nothing_is_ready(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        provider = client.get("/api/v1/sms", headers=headers).json()["data"]["provider"]
        assert provider["state"] == "not_configured"
        assert provider["provider_code"] is None


def test_sms_is_disabled_by_default_and_events_start_off() -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        data = client.get("/api/v1/sms", headers=headers).json()["data"]
        assert data["provider"]["state"] == "disabled"
        assert data["settings"]["enabled"] is False
        assert all(event["enabled"] is False for event in data["events"])


def test_overview_never_contains_provider_secrets(fake_sms: FakeSms) -> None:
    secret = "sk_live_should_never_leak_123"
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        _ready(headers, fake_sms, token=secret)
        for path in (
            "/api/v1/sms",
            "/api/v1/sms/templates",
            "/api/v1/sms/messages",
            "/api/v1/sms/gateways",
        ):
            assert secret not in client.get(path, headers=headers).text


# --- settings & templates API ---------------------------------------------------


def test_template_override_validation_and_reset() -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        bad = client.put(
            "/api/v1/sms/templates/payment_successful/en",
            headers=headers,
            json={"body": "Paid {amount.__dict__}"},
        )
        assert bad.status_code == 422
        good = client.put(
            "/api/v1/sms/templates/payment_successful/en",
            headers=headers,
            json={"body": "Asante! TZS {amount} received for {package}."},
        )
        assert good.status_code == 200, good.text
        template = next(
            t for t in good.json()["data"]
            if t["event"] == "payment_successful" and t["language"] == "en"
        )
        assert template["is_default"] is False
        assert template["preview"] == "Asante! TZS 1,000 received for Daily WiFi."
        reset = client.delete("/api/v1/sms/templates/payment_successful/en", headers=headers)
        template = next(
            t for t in reset.json()["data"]
            if t["event"] == "payment_successful" and t["language"] == "en"
        )
        assert template["is_default"] is True


def test_unknown_events_and_bad_sender_ids_are_rejected() -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        assert client.put(
            "/api/v1/sms/settings",
            headers=headers,
            json={"enabled": True, "events": {"spam_everyone": True}},
        ).status_code == 422
        assert client.put(
            "/api/v1/sms/settings",
            headers=headers,
            json={"enabled": True, "requested_sender_id": "<script>"},
        ).status_code == 422


def test_preview_uses_sample_values() -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        preview = client.post(
            "/api/v1/sms/templates/preview",
            headers=headers,
            json={"event": "network_notice", "body": "{business}: {message}"},
        ).json()["data"]
        assert preview["preview"] == f"{SAMPLE_VALUES['business']}: {SAMPLE_VALUES['message']}"


# --- sending -------------------------------------------------------------------


def test_manual_send_is_refused_without_a_provider() -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        _enable(headers)
        response = client.post(
            "/api/v1/sms/send",
            headers=headers,
            json={
                "event": "network_notice",
                "language": "en",
                "message": "Maintenance tonight",
                "recipients": ["0712345678"], "consent_confirmed": True,
            },
        )
        assert response.status_code == 409


def test_manual_send_goes_through_the_adapter_and_logs_masked(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        _ready(headers, fake_sms)
        _enable(headers)
        response = client.post(
            "/api/v1/sms/send",
            headers=headers,
            json={
                "event": "network_notice",
                "language": "sw",
                "message": "Matengenezo usiku wa leo saa 5.",
                "recipients": ["0712345678", "+255712345678", "0654000111"],
                "consent_confirmed": True,
            },
        )
        assert response.status_code == 200, response.text
        # Duplicates (same number, two formats) are sent once.
        assert response.json()["data"] == {"queued": 2, "sent": 2, "failed": 0}
        assert {m["to"] for m in fake_sms.sent} == {"255712345678", "255654000111"}
        assert fake_sms.sent[0]["sender_id"] == "INFINITY"
        assert fake_sms.sent[0]["body"] == "Mwanga WiFi: Matengenezo usiku wa leo saa 5."

        log = client.get("/api/v1/sms/messages", headers=headers)
        text = log.text
        assert "255712345678" not in text and "Matengenezo" not in text
        rows = [r for r in log.json()["data"] if r["event"] != "test_message"]
        assert {r["recipient_masked"] for r in rows} == {"25571****678", "25565****111"}
        assert all(r["status"] == "sent" and r["provider"] == "fakesms" for r in rows)


def test_manual_send_daily_limit(fake_sms: FakeSms, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SMS_MANUAL_DAILY_LIMIT", "1")
    get_settings.cache_clear()
    with SeededContext() as ctx:
        _, headers = _admin(ctx)
        _ready(headers, fake_sms)
        _enable(headers)
        body: dict[str, Any] = {
            "event": "support_update",
            "language": "en",
            "message": "Your ticket is resolved.",
            "recipients": ["0712345678"], "consent_confirmed": True,
        }
        assert client.post("/api/v1/sms/send", headers=headers, json=body).status_code == 200
        assert client.post("/api/v1/sms/send", headers=headers, json=body).status_code == 429
        assert len(fake_sms.sent) == 1


def test_only_management_can_send_or_change_settings(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        tenant_id, _ = _admin(ctx)
        care = auth_header(user_id=ctx.new_user(role_code="CUSTOMER_CARE", tenant_id=tenant_id))
        assert client.get("/api/v1/sms", headers=care).status_code == 200
        assert client.put(
            "/api/v1/sms/settings", headers=care, json={"enabled": True}
        ).status_code == 403
        tech = auth_header(
            user_id=ctx.new_user(role_code="NETWORK_TECHNICIAN", tenant_id=tenant_id)
        )
        assert client.get("/api/v1/sms", headers=tech).status_code == 403


def _notify(tenant_id: UUID, event: str) -> Any:
    async def run() -> Any:
        async with AsyncSessionLocal() as db:
            message = await SmsService(db).notify(
                tenant_id=tenant_id,
                event=event,
                phone="255712345678",
                values={"amount": "1,000", "package": "Daily WiFi", "expiry": "05 Dec 2026"},
            )
            await db.commit()
            return message

    return asyncio.run(run())


def test_automatic_events_send_only_when_switched_on(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _admin(ctx)
        _ready(headers, fake_sms)
        # SMS on, but this event off -> nothing sent, nothing logged.
        _enable(headers, payment_successful=False)
        assert _notify(tenant_id, "payment_successful") is None
        assert fake_sms.sent == []

        _enable(headers, payment_successful=True)
        message = _notify(tenant_id, "payment_successful")
        assert message is not None and message.status == "sent"
        # Tenant default language is Swahili.
        assert fake_sms.sent[0]["body"].startswith("Malipo yako ya TZS 1,000 yamefanikiwa.")


def test_event_without_a_gateway_is_logged_as_not_sent(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        tenant_id, headers = _admin(ctx)
        _enable(headers, subscription_activated=True)
        message = _notify(tenant_id, "subscription_activated")
        assert message.status == "not_sent"
        assert message.error_code == "gateway_not_configured"
        assert fake_sms.sent == []


def test_sms_data_is_tenant_isolated(fake_sms: FakeSms) -> None:
    with SeededContext() as ctx:
        _, mine = _admin(ctx)
        _, theirs = _admin(ctx, name="Other ISP")
        _ready(theirs, fake_sms)
        _enable(theirs)
        client.put(
            "/api/v1/sms/templates/network_notice/en",
            headers=theirs,
            json={"body": "OTHER: {message}"},
        )
        client.post(
            "/api/v1/sms/send",
            headers=theirs,
            json={
                "event": "network_notice",
                "language": "en",
                "message": "Hello",
                "recipients": ["0712345678"], "consent_confirmed": True,
            },
        )
        assert client.get("/api/v1/sms/messages", headers=mine).json()["data"] == []
        templates = client.get("/api/v1/sms/templates", headers=mine).json()["data"]
        assert all(t["is_default"] for t in templates)
        overview = client.get("/api/v1/sms", headers=mine).json()["data"]
        assert overview["settings"]["enabled"] is False
        # The other tenant's gateway is neither listed nor used for mine.
        assert client.get("/api/v1/sms/gateways", headers=mine).json()["data"]["gateways"] == []
        assert overview["provider"]["state"] == "not_configured"
