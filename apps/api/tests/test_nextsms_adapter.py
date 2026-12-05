"""NextSMS adapter against a mocked HTTP transport — request shape, status
mapping and failure classification exactly as the official reference
(nextsms.co.tz/api-docs) describes. No request leaves the process."""

import asyncio
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.integrations.sms.base import SmsCredentials, SmsStatus
from app.integrations.sms.nextsms import NextSmsAdapter

CREDS = SmsCredentials({"api_token": "tok-secret-1234567890", "callback_token": "cb-verify"})


def _adapter(handler: Callable[[httpx.Request], httpx.Response]) -> NextSmsAdapter:
    return NextSmsAdapter(transport=httpx.MockTransport(handler))


def _send(adapter: NextSmsAdapter, environment: str = "live") -> Any:
    return asyncio.run(
        adapter.send_sms(
            CREDS,
            to="255712345678",
            body="Hello",
            sender_id="MWANGA",
            reference="a" * 60,
            environment=environment,
        )
    )


def _accepted(_: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "messages": [
                {
                    "to": "255712345678",
                    "status": {
                        "groupId": 18,
                        "groupName": "PENDING",
                        "id": 51,
                        "name": "ENROUTE (SENT)",
                    },
                    "messageId": 7391827364512378881,
                    "smsCount": 1,
                }
            ]
        },
    )


def test_send_request_matches_the_reference() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _accepted(request)

    outcome = _send(_adapter(handler))
    request = seen[0]
    assert request.method == "POST"
    assert request.url == "https://messaging-service.co.tz/api/sms/v2/text/single"
    assert request.headers["Authorization"] == "Bearer tok-secret-1234567890"
    body = json.loads(request.content)
    assert body == {"from": "MWANGA", "to": "255712345678", "text": "Hello", "reference": "a" * 50}
    assert outcome.status is SmsStatus.SENT
    # Very large ids are kept as text, exactly.
    assert outcome.provider_reference == "7391827364512378881"
    assert outcome.provider_status == "ENROUTE (SENT)"


def test_test_environment_uses_the_test_path() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return _accepted(request)

    _send(_adapter(handler), environment="test")
    assert seen == ["/api/sms/v2/test/text/single"]


def test_rejected_message_has_no_reference() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "messages": [
                    {
                        "to": "255712345678",
                        "status": {
                            "groupId": 19,
                            "groupName": "REJECTED",
                            "id": 69,
                            "name": "REJECTED_INVALID_DESTINATION",
                        },
                        "sendReference": "x",
                    }
                ]
            },
        )

    outcome = _send(_adapter(handler))
    assert outcome.status is SmsStatus.REJECTED
    assert outcome.provider_reference is None
    assert outcome.error_code == "rejected_invalid_destination"
    assert outcome.transient is False


@pytest.mark.parametrize(
    ("status_code", "expected", "code", "transient"),
    [
        (401, SmsStatus.FAILED, "auth_failed", False),
        (422, SmsStatus.REJECTED, "invalid_request", False),
        (429, SmsStatus.FAILED, "auth_locked", False),
        (500, SmsStatus.FAILED, "provider_unavailable", True),
        (503, SmsStatus.FAILED, "provider_unavailable", True),
    ],
)
def test_http_errors_are_classified(
    status_code: int, expected: SmsStatus, code: str, transient: bool
) -> None:
    outcome = _send(_adapter(lambda _: httpx.Response(status_code, json={"success": False})))
    assert (outcome.status, outcome.error_code, outcome.transient) == (expected, code, transient)


def test_connection_refused_is_transient_but_a_timeout_is_unknown() -> None:
    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    refused_outcome = _send(_adapter(refused))
    assert refused_outcome.status is SmsStatus.FAILED and refused_outcome.transient
    timed_out = _send(_adapter(timeout))
    # It may have been accepted: never retried, never called "failed".
    assert timed_out.status is SmsStatus.UNKNOWN and not timed_out.transient


@pytest.mark.parametrize(
    ("name", "group", "expected"),
    [
        ("DELIVERED", "DELIVERED", SmsStatus.DELIVERED),
        ("ENROUTE (SENT)", "PENDING", SmsStatus.SENT),
        ("ACCEPTED", "PENDING", SmsStatus.SENT),
        ("PENDING_WAITING_DELIVERY", "PENDING", SmsStatus.SENT),
        ("UNDELIVERABLE", "DELIVERED", SmsStatus.FAILED),
        ("EXPIRED", "DELIVERED", SmsStatus.FAILED),
        ("FAILED_NOT_ENOUGH_CREDITS", "REJECTED", SmsStatus.FAILED),
        ("REJECTED_DND", "REJECTED", SmsStatus.REJECTED),
        ("MISSING_TO", "REJECTED", SmsStatus.REJECTED),
        ("UNKNOWN", "DELIVERED", SmsStatus.UNKNOWN),
        ("SOMETHING_NEW", "DELIVERED", SmsStatus.UNKNOWN),
        ("SOMETHING_NEW", "PENDING", SmsStatus.SENT),
        (None, None, SmsStatus.UNKNOWN),
    ],
)
def test_status_normalization(name: str | None, group: str | None, expected: SmsStatus) -> None:
    assert NextSmsAdapter().normalize_status(name, group) is expected


def test_delivery_report_and_balance() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v2/reports":
            assert request.url.params["messageId"] == "7391827364512378881"
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "messageId": "7391827364512378881",
                            "doneAt": "2026-10-20 10:15:30",
                            "status": {"groupName": "DELIVERED", "name": "DELIVERED"},
                        }
                    ]
                },
            )
        assert request.url.path == "/api/v2/balance"
        return httpx.Response(200, json={"sms_balance": 125000.5, "display": "125,000.5 TZS"})

    adapter = _adapter(handler)
    report = asyncio.run(
        adapter.get_delivery_status(CREDS, provider_reference="7391827364512378881")
    )
    assert report is not None and report.status is SmsStatus.DELIVERED
    assert report.done_at is not None and report.done_at.utcoffset() is not None
    balance = asyncio.run(adapter.get_balance(CREDS))
    assert balance.available and balance.display == "125,000.5 TZS"
    verify = asyncio.run(adapter.verify_configuration(CREDS, environment="live"))
    assert verify.ok


def test_verification_fails_on_a_bad_token_without_sending() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(401, json={"success": False})

    verify = asyncio.run(_adapter(handler).verify_configuration(CREDS, environment="live"))
    assert not verify.ok and verify.error_code == "auth_failed"
    assert all("text" not in p for p in paths)


def test_credentials_never_print_their_values() -> None:
    assert "tok-secret" not in repr(CREDS)
    assert "tok-secret" not in str(CREDS)
    assert "cb-verify" not in f"{CREDS}"
