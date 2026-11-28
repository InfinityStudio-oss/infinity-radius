"""Public website contact form (POST /api/v1/public/contact).

The email provider is replaced with a recording fake so no real email is
sent; Redis is the real local instance (unique sender addresses per test
keep their rate-limit windows independent).
"""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.integrations.resend.schemas import EmailSendResult
from app.integrations.resend.templates.contact import contact_inquiry_email
from app.main import app
from app.services import contact as contact_module

client = TestClient(app)
URL = "/api/v1/public/contact"


class _RecordingEmailService:
    calls: list[dict[str, Any]] = []
    succeed = True

    async def send_contact_inquiry(self, **kwargs: Any) -> EmailSendResult:
        type(self).calls.append(kwargs)
        if type(self).succeed:
            return EmailSendResult(sent=True, provider_message_id="msg_test")
        return EmailSendResult(sent=False, provider_message_id=None, error_message="boom")


@pytest.fixture(autouse=True)
def _fake_email(monkeypatch: pytest.MonkeyPatch) -> type[_RecordingEmailService]:
    _RecordingEmailService.calls = []
    _RecordingEmailService.succeed = True
    monkeypatch.setattr(contact_module, "ResendEmailService", _RecordingEmailService)
    return _RecordingEmailService


def _payload(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "Amani Mushi",
        "email": f"amani-{uuid4().hex[:10]}@example.co.tz",
        "business": "Amani Networks Ltd",
        "phone": "+255 712 345 678",
        "business_type": "WISP",
        "message": "We run 12 hotspot sites in Arusha and want to try the platform.",
    }
    body.update(overrides)
    return body


def test_valid_enquiry_is_emailed_to_the_inbox_with_reply_to_the_sender() -> None:
    payload = _payload()
    response = client.post(URL, json=payload)

    assert response.status_code == 202
    assert response.json() == {"success": True, "data": {"received": True}, "meta": None}
    assert len(_RecordingEmailService.calls) == 1
    call = _RecordingEmailService.calls[0]
    assert call["to"] == get_settings().contact_inbox_email
    assert call["email"] == payload["email"]
    assert call["business_type"] == "WISP"


def test_blank_optional_fields_are_sent_as_missing_not_empty() -> None:
    response = client.post(URL, json=_payload(business="  ", phone="", business_type=""))

    assert response.status_code == 202
    call = _RecordingEmailService.calls[0]
    assert call["business"] is None
    assert call["phone"] is None
    assert call["business_type"] is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"email": "not-an-email"},
        {"name": ""},
        {"message": "hi"},
        {"message": "x" * 5001},
    ],
)
def test_invalid_input_is_rejected_and_nothing_is_sent(overrides: dict[str, Any]) -> None:
    response = client.post(URL, json=_payload(**overrides))

    assert response.status_code == 422
    assert _RecordingEmailService.calls == []


def test_honeypot_looks_successful_but_sends_nothing() -> None:
    response = client.post(URL, json=_payload(website="http://spam.example"))

    assert response.status_code == 202
    assert _RecordingEmailService.calls == []


def test_a_failed_send_is_reported_never_claimed_as_sent() -> None:
    _RecordingEmailService.succeed = False

    response = client.post(URL, json=_payload())

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "contact_unavailable"
    assert get_settings().contact_inbox_email in error["message"]


def test_one_sender_is_capped_per_window() -> None:
    payload = _payload()
    limit = get_settings().contact_rate_limit_per_email

    statuses = [client.post(URL, json=payload).status_code for _ in range(limit + 1)]

    assert statuses[:limit] == [202] * limit
    assert statuses[limit] == 429
    assert len(_RecordingEmailService.calls) == limit


def test_sender_cap_ignores_email_case() -> None:
    address = f"Case-{uuid4().hex[:10]}@Example.co.tz"
    limit = get_settings().contact_rate_limit_per_email
    for i in range(limit):
        variant = address.upper() if i % 2 else address.lower()
        assert client.post(URL, json=_payload(email=variant)).status_code == 202

    assert client.post(URL, json=_payload(email=address)).status_code == 429


def test_fails_open_when_redis_is_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    def _broken(self: object) -> object:
        raise ConnectionError("redis is gone")

    monkeypatch.setattr(contact_module.ContactService, "_get_client", _broken)

    response = client.post(URL, json=_payload())

    assert response.status_code == 202
    assert len(_RecordingEmailService.calls) == 1


def test_email_template_escapes_visitor_input_and_keeps_subject_on_one_line() -> None:
    subject, html = contact_inquiry_email(
        app_url="https://www.infinitybilling.co.tz",
        name="Eve\nBcc: victim@example.com",
        email="eve@example.com",
        business="<b>Evil</b> Corp",
        phone=None,
        business_type=None,
        message="<script>alert(1)</script>\nline two",
    )

    assert "\n" not in subject
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "<b>Evil</b>" not in html
    assert "line two" in html and "<br />line two" in html
