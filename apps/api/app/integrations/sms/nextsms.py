"""NextSMS (Tanzania): adapter built from the provider's official API
reference, https://nextsms.co.tz/api-docs ("Developer API v2"), reviewed
2026-12-05.

What the reference specifies, and this adapter relies on:

  Base URL          https://messaging-service.co.tz
  Auth              Authorization: Bearer <API token>  (dashboard: Customer
                    Profile -> Customization -> API Keys)
  Send              POST /api/sms/v2/text/single
                    {"from": <sender ID>, "to": "255XXXXXXXXX", "text": ...,
                     "reference": <= 50 chars}
  Test mode         POST /api/sms/v2/test/text/single: same body, "nothing
                    sent or charged"
  Send response     {"messages": [{"to", "status": {"groupId", "groupName",
                    "id", "name", "description"}, "messageId", "smsCount",
                    "price"}]}; a rejected message has no messageId.
                    messageId is a very large number: kept as text.
  Delivery reports  GET /api/v2/reports?messageId=...  -> {"results": [{...,
                    "doneAt", "status": {"groupName", "name"}}]}
  Callbacks         POST to the tenant's Delivery Callback URL with
                    {"token", "messageId", "status", "id"}; `token` is the
                    tenant-chosen Verify Token. No retries (5 s timeout).
  Balance           GET /api/v2/balance -> {"sms_balance", "type", "display"}
  Errors            401 bad token / inactive account; 422 field errors;
                    429 too many FAILED sign-ins (locks the IP for 15 min);
                    500 provider-side error.

Status mapping follows the reference's status table: PENDING group
(ENROUTE, ACCEPTED, DISPATCHED, PENDING_WAITING_DELIVERY) = sent;
DELIVERED = delivered; EXPIRED / DELETED / UNDELIVERABLE / SKIPPED /
DISCARDED / FAILED_* = failed; REJECTED_* / MISSING_TO = rejected
("REJECTED means never sent"); UNKNOWN = unknown.
"""

from datetime import datetime
from typing import Any

import httpx
import structlog

from app.integrations.sms.base import (
    BalanceResult,
    DeliveryStatus,
    HealthResult,
    SendOutcome,
    SmsCredentialField,
    SmsCredentials,
    SmsStatus,
    VerifyResult,
)

logger = structlog.get_logger("integrations.sms.nextsms")

BASE_URL = "https://messaging-service.co.tz"
_SEND_LIVE = "/api/sms/v2/text/single"
_SEND_TEST = "/api/sms/v2/test/text/single"
_REPORTS = "/api/v2/reports"
_BALANCE = "/api/v2/balance"
_TIMEOUT = httpx.Timeout(15.0, connect=5.0)

_SENT_NAMES = {"PENDING_WAITING_DELIVERY", "ENROUTE (SENT)", "ENROUTE", "ACCEPTED", "DISPATCHED"}
_FAILED_NAMES = {
    "EXPIRED",
    "DELETED",
    "UNDELIVERABLE",
    "SKIPPED",
    "DISCARDED",
    "FAILED",
    "FAILED_NOT_ENOUGH_CREDITS",
    "FAILED_SENDER",
}


class NextSmsAdapter:
    code = "nextsms"
    name = "NextSMS"
    credential_fields: tuple[SmsCredentialField, ...] = (
        SmsCredentialField("api_token", secret=True, required=True),
        # Optional: only needed for delivery-report callbacks.
        SmsCredentialField("callback_token", secret=True, required=False),
    )
    supports_test_environment = True
    supports_delivery_webhook = True

    def __init__(
        self, *, base_url: str = BASE_URL, transport: httpx.AsyncBaseTransport | None = None
    ):
        self._base_url = base_url
        self._transport = transport

    def _client(self, credentials: SmsCredentials) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            timeout=_TIMEOUT,
            transport=self._transport,
            headers={
                "Authorization": f"Bearer {credentials['api_token']}",
                "Accept": "application/json",
            },
        )

    # --- status -----------------------------------------------------------

    def normalize_status(self, raw: str | None, group: str | None = None) -> SmsStatus:
        name = (raw or "").strip().upper()
        grp = (group or "").strip().upper()
        if name == "DELIVERED":
            return SmsStatus.DELIVERED
        if name in _SENT_NAMES:
            return SmsStatus.SENT
        if name in _FAILED_NAMES or name.startswith("FAILED_"):
            return SmsStatus.FAILED
        if name.startswith("REJECTED") or name == "MISSING_TO":
            return SmsStatus.REJECTED
        if name == "UNKNOWN":
            return SmsStatus.UNKNOWN
        # A name this mapping does not know: fall back to the group, but
        # never guess "delivered".
        if grp == "PENDING":
            return SmsStatus.SENT
        if grp == "REJECTED":
            return SmsStatus.REJECTED
        if grp == "FAILED":
            return SmsStatus.FAILED
        return SmsStatus.UNKNOWN

    # --- calls ------------------------------------------------------------

    async def verify_configuration(
        self, credentials: SmsCredentials, *, environment: str
    ) -> VerifyResult:
        # The balance call authenticates with the same token and sends nothing.
        health = await self.health_check(credentials)
        return VerifyResult(ok=health.ok, error_code=health.error_code)

    async def send_sms(
        self,
        credentials: SmsCredentials,
        *,
        to: str,
        body: str,
        sender_id: str,
        reference: str,
        environment: str,
    ) -> SendOutcome:
        path = _SEND_TEST if environment == "test" else _SEND_LIVE
        payload = {"from": sender_id, "to": to, "text": body, "reference": reference[:50]}
        try:
            async with self._client(credentials) as client:
                response = await client.post(path, json=payload)
        except httpx.ConnectError:
            # Never reached the provider: no message can exist. Safe to retry.
            return SendOutcome(SmsStatus.FAILED, error_code="network_error", transient=True)
        except httpx.TimeoutException:
            # May or may not have been accepted: retrying could send twice.
            return SendOutcome(SmsStatus.UNKNOWN, error_code="timeout")
        except httpx.HTTPError:
            return SendOutcome(SmsStatus.UNKNOWN, error_code="network_error")

        if response.status_code == 401:
            return SendOutcome(SmsStatus.FAILED, error_code="auth_failed")
        if response.status_code == 422:
            return SendOutcome(SmsStatus.REJECTED, error_code="invalid_request")
        if response.status_code == 429:
            return SendOutcome(SmsStatus.FAILED, error_code="auth_locked")
        if response.status_code >= 500:
            return SendOutcome(SmsStatus.FAILED, error_code="provider_unavailable", transient=True)
        if response.status_code >= 400:
            return SendOutcome(SmsStatus.FAILED, error_code=f"http_{response.status_code}")

        message = _first(_json(response), "messages")
        if message is None:
            return SendOutcome(SmsStatus.UNKNOWN, error_code="unreadable_response")
        status: dict[str, Any] = (
            message["status"] if isinstance(message.get("status"), dict) else {}
        )
        name = _text(status.get("name"))
        group = _text(status.get("groupName"))
        message_id = _text(message.get("messageId"))
        normalized = self.normalize_status(name, group)
        if normalized in (SmsStatus.SENT, SmsStatus.DELIVERED) and not message_id:
            # Accepted with no id to track: report honestly.
            normalized = SmsStatus.UNKNOWN
        return SendOutcome(
            normalized,
            provider_reference=message_id,
            provider_status=name or group,
            error_code=None if normalized in (SmsStatus.SENT, SmsStatus.DELIVERED) else _code(name),
        )

    async def get_delivery_status(
        self, credentials: SmsCredentials, *, provider_reference: str
    ) -> DeliveryStatus | None:
        try:
            async with self._client(credentials) as client:
                response = await client.get(_REPORTS, params={"messageId": provider_reference})
        except httpx.HTTPError:
            return None
        if response.status_code != 200:
            return None
        result = _first(_json(response), "results")
        if result is None:
            return None
        status: dict[str, Any] = (
            result["status"] if isinstance(result.get("status"), dict) else {}
        )
        name = _text(status.get("name")) or _text(result.get("delivery"))
        return DeliveryStatus(
            status=self.normalize_status(name, _text(status.get("groupName"))),
            provider_status=name,
            done_at=_parse_eat(_text(result.get("doneAt"))),
        )

    async def get_balance(self, credentials: SmsCredentials) -> BalanceResult:
        try:
            async with self._client(credentials) as client:
                response = await client.get(_BALANCE)
        except httpx.HTTPError:
            return BalanceResult(available=False, error_code="network_error")
        if response.status_code == 401:
            return BalanceResult(available=False, error_code="auth_failed")
        if response.status_code != 200:
            return BalanceResult(available=False, error_code=f"http_{response.status_code}")
        data = _json(response)
        display = _text(data.get("display")) if isinstance(data, dict) else None
        return BalanceResult(available=display is not None, display=display)

    async def health_check(self, credentials: SmsCredentials) -> HealthResult:
        balance = await self.get_balance(credentials)
        if balance.error_code is None:
            return HealthResult(ok=True)
        return HealthResult(ok=False, error_code=balance.error_code)


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _first(data: Any, key: str) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    items = data.get(key)
    if not isinstance(items, list) or not items or not isinstance(items[0], dict):
        return None
    return items[0]


def _text(value: Any) -> str | None:
    if value is None or value == "":
        return None
    return str(value)


def _code(name: str | None) -> str:
    return (name or "unknown").lower().replace(" ", "_").replace("(", "").replace(")", "")[:60]


def _parse_eat(value: str | None) -> datetime | None:
    """Reports give "YYYY-MM-DD HH:MM:SS" in East Africa Time (UTC+3)."""
    if not value:
        return None
    from zoneinfo import ZoneInfo

    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=ZoneInfo("Africa/Dar_es_Salaam")
        )
    except ValueError:
        return None
