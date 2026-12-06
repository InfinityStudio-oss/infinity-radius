"""SwalaSMS (Tanzania): adapter built from the provider's official API
reference, https://docs.swalasms.com (OpenAPI 3.1 document served at
https://docs.swalasms.com/openapi.json, plain text at /llms-full.txt),
reviewed 2026-12-06.

What the reference specifies, and this adapter relies on:

  Base URL          https://api.swalasms.com  (https://swalasms.com/api is
                    the older address and answers identically)
  Auth              Authorization: Bearer <key>; live keys start
                    "swl_live_", sandbox keys "swl_test_" (sandbox sends
                    nothing, costs nothing, answers "delivered" at once).
                    A key without the permission an endpoint needs gets
                    401, the same as a bad key.
  Send              POST /v1/sms/messages  (permission sms:send)
                    {"recipient": "+255712345678" (E.164), "sender_id",
                     "body" (max 1600; also accepted as "message")}
                    Idempotency-Key header: repeating it returns the first
                    message with "idempotent_replay": true, sends nothing.
                    202 -> {"success": true, "data": {"uid", "recipient",
                    "sender_id", "units", "status": "queued", ...}}
  Errors            {"success": false, "error_code", "acceptance_state",
                    "message"}; 400 bad JSON, 401 key/permission, 409
                    Idempotency-Key reused for other content, 422 refused
                    (INVALID_RECIPIENT, INVALID_SENDER, POLICY_BLOCKED,
                    DAILY_LIMIT_REACHED, INSUFFICIENT_BALANCE), 429
                    RATE_LIMITED (per key per minute), 503
                    TEMPORARY_UNAVAILABLE with acceptance_state UNKNOWN:
                    "retry with the same Idempotency-Key, never a new one".
  Status            GET /v1/sms/messages/{uid}  (permission sms:read)
                    data.status: queued -> sent -> delivered | failed,
                    with sent_at / delivered_at / failure_reason.
                    Documented statuses: queued, processing, sent,
                    delivered, failed, scheduled.
  Balance           GET /v1/balance  (permission sms:read)
                    {"data": {"balance": 1250, "currency": "SMS", ...}}
  Sender IDs        GET /v1/sender-ids  (permission sender-ids:read)
                    [{"sender_id", "status": pending|approved|rejected|
                    suspended, "is_usable", "is_trial", ...}]
  Webhooks          Attached to an API key in the SwalaSMS dashboard (SMS
                    Webhooks). Each endpoint gets a signing secret once.
                    "SwalaSMS signs the exact JSON body with HMAC SHA-256
                    and sends the digest in X-SwalaSMS-Signature" (hex, as
                    the reference's hash_hmac example shows). Events
                    sms.delivered / sms.failed carry {"event",
                    "message_id", "to", "status", "sender_id", "error",
                    "delivered_at", "timestamp"}; wallet.topup.* events
                    concern the provider account and are ignored here.
                    Failed deliveries are retried up to four times; no
                    replay window is documented, so none is enforced:
                    status updates are idempotent instead.

Every send carries the Infinity Billing message id as its Idempotency-Key,
so a retry after a timeout, a 429 or a 503 can never send twice. That is
why those outcomes are marked transient here, unlike for providers
without idempotency.
"""

import hashlib
import hmac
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

logger = structlog.get_logger("integrations.sms.swalasms")

BASE_URL = "https://api.swalasms.com"
_SEND = "/v1/sms/messages"
_MESSAGE = "/v1/sms/messages/{uid}"
_BALANCE = "/v1/balance"
_SENDER_IDS = "/v1/sender-ids"
_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
SIGNATURE_HEADER = "X-SwalaSMS-Signature"
LIVE_PREFIX = "swl_live_"
SANDBOX_PREFIX = "swl_test_"

# Accepted by SwalaSMS, not yet confirmed by the carrier.
_SENT = {"queued", "processing", "scheduled", "sent"}

# Provider error_code -> our short, user-mappable code.
_ERROR_CODES = {
    "AUTHENTICATION_FAILED": "auth_failed",
    "INVALID_SENDER": "invalid_sender",
    "INVALID_RECIPIENT": "invalid_recipient",
    "INSUFFICIENT_BALANCE": "insufficient_balance",
    "POLICY_BLOCKED": "policy_blocked",
    "DAILY_LIMIT_REACHED": "daily_limit_reached",
    "RATE_LIMITED": "rate_limited",
    "IDEMPOTENCY_CONFLICT": "idempotency_conflict",
    "TEMPORARY_UNAVAILABLE": "provider_unavailable",
}


def to_e164(phone: str) -> str:
    """Our canonical 255XXXXXXXXX -> the E.164 form SwalaSMS asks for."""
    digits = phone.lstrip("+")
    return f"+{digits}"


def key_environment(api_key: str) -> str | None:
    if api_key.startswith(LIVE_PREFIX):
        return "live"
    if api_key.startswith(SANDBOX_PREFIX):
        return "test"
    return None


class SwalaSmsAdapter:
    code = "swalasms"
    name = "SwalaSMS"
    credential_fields: tuple[SmsCredentialField, ...] = (
        SmsCredentialField("api_key", secret=True, required=True),
        # Optional: the signing secret SwalaSMS shows once when a webhook
        # endpoint is created; only needed for delivery webhooks.
        SmsCredentialField("webhook_secret", secret=True, required=False),
    )
    # A swl_test_ sandbox key: accepted, never delivered or charged.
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
                "Authorization": f"Bearer {credentials['api_key']}",
                "Accept": "application/json",
            },
        )

    # --- status -----------------------------------------------------------

    def normalize_status(self, raw: str | None, group: str | None = None) -> SmsStatus:
        name = (raw or "").strip().lower()
        if name == "delivered":
            return SmsStatus.DELIVERED
        if name in _SENT:
            return SmsStatus.SENT
        if name == "failed":
            return SmsStatus.FAILED
        # Never guess "delivered" for a status the reference does not list.
        return SmsStatus.UNKNOWN

    # --- calls ------------------------------------------------------------

    async def verify_configuration(
        self, credentials: SmsCredentials, *, environment: str
    ) -> VerifyResult:
        # A sandbox key in live mode would "succeed" and deliver nothing; a
        # live key in test mode would send real, charged SMS.
        if key_environment(credentials["api_key"]) != environment:
            return VerifyResult(ok=False, error_code="key_environment_mismatch")
        health = await self.health_check(credentials)
        return VerifyResult(ok=health.ok, error_code=health.error_code)

    async def verify_sender_id(self, credentials: SmsCredentials, sender_id: str) -> str | None:
        """None when the sender ID is approved on the account, or when the
        key may not read sender IDs (then the tenant's own word stands and
        the test SMS proves it). Otherwise a short error code."""
        try:
            async with self._client(credentials) as client:
                response = await client.get(_SENDER_IDS)
        except httpx.HTTPError:
            return None
        if response.status_code != 200:
            return None
        data = _json(response)
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return None
        wanted = sender_id.strip()
        entries = [i for i in items if isinstance(i, dict)]
        match = next((i for i in entries if i.get("sender_id") == wanted), None) or next(
            (i for i in entries if str(i.get("sender_id", "")).lower() == wanted.lower()), None
        )
        if match is None:
            return "sender_id_not_on_account"
        if match.get("is_usable") is True:
            return None
        status = str(match.get("status") or "").lower()
        if status == "pending":
            return "sender_id_pending"
        if status in ("rejected", "suspended"):
            return f"sender_id_{status}"
        return "sender_id_not_approved"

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
        # Sandbox vs live is decided by the key itself; refuse a mismatch
        # rather than send real SMS from a "test" gateway.
        if key_environment(credentials["api_key"]) != environment:
            return SendOutcome(SmsStatus.REJECTED, error_code="key_environment_mismatch")
        payload = {"recipient": to_e164(to), "sender_id": sender_id, "body": body}
        try:
            async with self._client(credentials) as client:
                response = await client.post(
                    _SEND, json=payload, headers={"Idempotency-Key": reference}
                )
        except httpx.ConnectError:
            return SendOutcome(SmsStatus.FAILED, error_code="network_error", transient=True)
        except httpx.TimeoutException:
            # May have been queued, but the Idempotency-Key makes a retry safe.
            return SendOutcome(SmsStatus.UNKNOWN, error_code="timeout", transient=True)
        except httpx.HTTPError:
            return SendOutcome(SmsStatus.UNKNOWN, error_code="network_error", transient=True)

        data = _json(response)
        body_json: dict[str, Any] = data if isinstance(data, dict) else {}
        provider_code = _text(body_json.get("error_code"))
        mapped = _ERROR_CODES.get(provider_code or "")

        if response.status_code == 202 or (
            response.status_code < 300 and body_json.get("success") is True
        ):
            inner = body_json.get("data")
            message: dict[str, Any] = inner if isinstance(inner, dict) else {}
            uid = _text(message.get("uid"))
            raw = _text(message.get("status"))
            normalized = self.normalize_status(raw)
            if not uid:
                # Accepted with no id to track: report honestly.
                return SendOutcome(
                    SmsStatus.UNKNOWN, provider_status=raw, error_code="unreadable_response"
                )
            return SendOutcome(
                normalized if normalized is not SmsStatus.UNKNOWN else SmsStatus.SENT,
                provider_reference=uid,
                provider_status=raw,
            )
        if response.status_code == 401:
            return SendOutcome(SmsStatus.FAILED, error_code="auth_failed")
        if response.status_code == 400:
            return SendOutcome(SmsStatus.REJECTED, error_code="invalid_request")
        if response.status_code == 409:
            return SendOutcome(SmsStatus.FAILED, error_code="idempotency_conflict")
        if response.status_code == 422:
            return SendOutcome(
                SmsStatus.REJECTED,
                provider_status=provider_code,
                error_code=mapped or "rejected",
            )
        if response.status_code == 429:
            return SendOutcome(
                SmsStatus.FAILED,
                provider_status=provider_code,
                error_code="rate_limited",
                transient=True,
            )
        if response.status_code == 503 or response.status_code >= 500:
            # 503 = "outcome could not be confirmed": the same
            # Idempotency-Key on retry cannot send twice.
            unknown = body_json.get("acceptance_state") == "UNKNOWN" or response.status_code == 503
            return SendOutcome(
                SmsStatus.UNKNOWN if unknown else SmsStatus.FAILED,
                provider_status=provider_code,
                error_code="provider_unavailable",
                transient=True,
            )
        return SendOutcome(SmsStatus.FAILED, error_code=f"http_{response.status_code}")

    async def get_delivery_status(
        self, credentials: SmsCredentials, *, provider_reference: str
    ) -> DeliveryStatus | None:
        try:
            async with self._client(credentials) as client:
                response = await client.get(_MESSAGE.format(uid=provider_reference))
        except httpx.HTTPError:
            return None
        if response.status_code != 200:
            return None
        data = _json(response)
        message = data.get("data") if isinstance(data, dict) else None
        if not isinstance(message, dict):
            return None
        raw = _text(message.get("status"))
        status = self.normalize_status(raw)
        done = (
            _parse_iso(_text(message.get("delivered_at")))
            if status is SmsStatus.DELIVERED
            else None
        )
        return DeliveryStatus(status=status, provider_status=raw, done_at=done)

    async def get_balance(self, credentials: SmsCredentials) -> BalanceResult:
        try:
            async with self._client(credentials) as client:
                response = await client.get(_BALANCE)
        except httpx.HTTPError:
            return BalanceResult(available=False, error_code="network_error")
        if response.status_code == 401:
            return BalanceResult(available=False, error_code="auth_failed")
        if response.status_code == 429:
            return BalanceResult(available=False, error_code="rate_limited")
        if response.status_code != 200:
            return BalanceResult(available=False, error_code=f"http_{response.status_code}")
        data = _json(response)
        inner = data.get("data") if isinstance(data, dict) else None
        balance = inner.get("balance") if isinstance(inner, dict) else None
        if not isinstance(balance, (int, float)) or isinstance(balance, bool):
            return BalanceResult(available=False, error_code="unreadable_response")
        return BalanceResult(available=True, display=f"{balance:,.0f} SMS")

    async def health_check(self, credentials: SmsCredentials) -> HealthResult:
        balance = await self.get_balance(credentials)
        if balance.error_code is None:
            return HealthResult(ok=True)
        return HealthResult(ok=False, error_code=balance.error_code)

    # --- webhooks ---------------------------------------------------------

    @staticmethod
    def verify_signature(credentials: SmsCredentials, body: bytes, signature: str | None) -> bool:
        secret = credentials.get("webhook_secret")
        if not secret or not signature:
            return False
        expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature.strip().lower())


def parse_webhook(payload: Any) -> tuple[str, str, datetime | None] | None:
    """(message_id, raw status, delivered_at) for an sms.* event; None for
    anything else (top-up events, malformed bodies)."""
    if not isinstance(payload, dict):
        return None
    event = payload.get("event")
    if event not in ("sms.delivered", "sms.failed"):
        return None
    message_id = _text(payload.get("message_id"))
    raw = _text(payload.get("status")) or ("delivered" if event == "sms.delivered" else "failed")
    if not message_id:
        return None
    return message_id, raw, _parse_iso(_text(payload.get("delivered_at")))


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _text(value: Any) -> str | None:
    if value is None or value == "":
        return None
    return str(value)


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None
