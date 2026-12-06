"""Snippe — tenant-owned merchant account.

Source: https://docs.snippe.sh/docs/2026-01-25 (API version 2026-01-25,
read 2026-12-06):

* Host ``https://api.snippe.sh``; ``Authorization: Bearer <api key>``.
  Keys carry scopes: ``collection:read`` (payment lookups and balance) and
  ``collection:create`` (new payments). There is NO sandbox: every key is
  live.
* Create (mobile money, USSD push): ``POST /v1/payments`` with an
  ``Idempotency-Key`` header (at most 30 characters, valid 24 hours; the
  same key with a different body is refused) and
  ``{payment_type: "mobile", details: {amount (integer), currency: "TZS"},
  phone_number: "255XXXXXXXXX", customer: {firstname, lastname, email},
  webhook_url?, metadata?}``. All three customer fields are REQUIRED.
  Minimum 500 TZS. 201 → ``data.reference`` + ``status: pending``.
* Status: ``GET /v1/payments/{reference}`` → ``data.status`` in
  pending | completed | failed | voided | expired and
  ``data.amount = {value, currency}``.
* Balance: ``GET /v1/payments/balance`` → ``data.available`` and
  ``data.balance``, each ``{currency, value}``. This is the merchant's
  money at Snippe; it is shown, never merged into the Infinity Billing
  wallet.
* Errors: 400 validation, 401 bad key, 403 insufficient scope, 404, 409,
  422 (e.g. idempotency key reused with another body), 429, 500, 503.
* Webhooks: envelope ``{id: "evt_…", type: "payment.<status>", data:
  {reference, status, amount: {value, currency}, …}}`` with headers
  ``X-Webhook-Timestamp`` (unix seconds) and ``X-Webhook-Signature`` =
  hex HMAC-SHA256 of ``"{timestamp}.{raw body}"`` under the account's
  webhook signing key (Dashboard → Settings). Snippe recommends refusing
  deliveries older than 5 minutes. Retries: 5 attempts over ~45 minutes.

Snippe requires the customer's first name, last name and email for every
payment, so the definition sets requires_customer_details: the staff
collection form and the hotspot portal ask for them, and they are stored
on the transaction (never invented). A request without them is refused
here before anything is sent.

Payouts exist in Snippe's API and are deliberately not implemented.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar

import httpx

from app.core.enums import CollectionStatus
from app.payment_gateways.adapters._http import AdapterHttpMixin
from app.payment_gateways.base import (
    CredentialField,
    GatewayCapability,
    GatewayEnvironment,
    PaymentGatewayAdapter,
    ProviderAvailability,
    ProviderBalance,
    ProviderCategory,
    ProviderDefinition,
    ProviderPaymentRequest,
    ProviderPaymentResult,
    VerificationOutcome,
    VerificationResult,
    WebhookSupport,
    WebhookVerification,
)

API_BASE = "https://api.snippe.sh"
SIGNATURE_HEADER = "x-webhook-signature"
TIMESTAMP_HEADER = "x-webhook-timestamp"
# Snippe's recommended replay window for webhook deliveries.
WEBHOOK_TOLERANCE_SECONDS = 300
MAX_IDEMPOTENCY_KEY = 30
MIN_AMOUNT_TZS = Decimal("500")


def _decimal(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) if value is not None else None
    except (InvalidOperation, ValueError):
        return None


def _money(node: Any) -> tuple[Decimal | None, str | None]:
    if not isinstance(node, dict):
        return None, None
    currency = node.get("currency")
    return _decimal(node.get("value")), str(currency) if currency else None


class SnippeAdapter(AdapterHttpMixin, PaymentGatewayAdapter):
    definition: ClassVar[ProviderDefinition] = ProviderDefinition(
        key="SNIPPE",
        name="Snippe",
        category=ProviderCategory.REGIONAL_PROCESSOR,
        description=(
            "Receive mobile money payments into your own Snippe account using a Snippe API key."
        ),
        availability=ProviderAvailability.BETA,
        capabilities=frozenset(
            {
                GatewayCapability.COLLECTIONS,
                GatewayCapability.STATUS_CHECK,
                GatewayCapability.WEBHOOKS,
                GatewayCapability.BALANCE,
                GatewayCapability.MOBILE_MONEY,
            }
        ),
        credential_fields=(
            CredentialField(
                key="api_key",
                label="API key",
                help_text=(
                    "Snippe dashboard → API keys. Starts with snp_. Give it the "
                    "collection:read scope so Infinity Billing can verify it."
                ),
                pattern=r"snp_[A-Za-z0-9_\-]{8,200}",
                pattern_message="Use your Snippe API key — it starts with snp_.",
            ),
            CredentialField(
                key="webhook_signing_key",
                label="Webhook signing key",
                required=False,
                help_text=(
                    "Optional. Snippe dashboard → Settings → Webhook secret. Needed for "
                    "Infinity Billing to accept Snippe webhooks."
                ),
            ),
        ),
        # Snippe has no sandbox — every key is live.
        environments=(GatewayEnvironment.PRODUCTION,),
        website="https://snippe.sh",
        documentation_url="https://docs.snippe.sh/docs/2026-01-25",
        webhook_support=WebhookSupport.SIGNED,
        sort_order=70,
        monogram="SN",
        requires_customer_details=True,
        status_note=(
            "Production only — Snippe has no sandbox. Customers are asked for their first "
            "name, last name and email, which Snippe requires for every payment. Payments "
            "settle in your own Snippe account and are never added to your Infinity Billing "
            "wallet. Beta until the first live payment has been confirmed end to end."
        ),
    )

    status_map: ClassVar[Mapping[str, CollectionStatus]] = {
        "PENDING": CollectionStatus.PENDING,
        "COMPLETED": CollectionStatus.COMPLETED,
        "FAILED": CollectionStatus.FAILED,
        # Closed without payment. Deliberately no "expired" failure code:
        # Snippe documents no late success, so anything after this needs
        # a person rather than an automatic flip to COMPLETED.
        "EXPIRED": CollectionStatus.FAILED,
        "VOIDED": CollectionStatus.CANCELLED,
    }

    def _headers(self, credentials: Mapping[str, str]) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {credentials['api_key']}",
            "Accept": "application/json",
        }

    @staticmethod
    def _data(response: httpx.Response) -> dict[str, Any] | None:
        try:
            body: Any = response.json()
        except ValueError:
            return None
        data = body.get("data") if isinstance(body, dict) else None
        return data if isinstance(data, dict) else None

    async def _get_balance_response(self, credentials: Mapping[str, str]) -> httpx.Response:
        async with self._client() as client:
            return await client.get(
                f"{API_BASE}/v1/payments/balance", headers=self._headers(credentials)
            )

    async def verify_credentials(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> VerificationResult:
        """Reads the account balance — no payment is created."""
        if not credentials.get("api_key"):
            return VerificationResult(
                VerificationOutcome.CONFIGURATION_INCOMPLETE, "The API key is missing."
            )
        try:
            response = await self._get_balance_response(credentials)
        except httpx.HTTPError:
            return VerificationResult(
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "Snippe couldn't be reached. Please try again shortly.",
            )
        if response.status_code == 200 and self._data(response) is not None:
            return VerificationResult(
                VerificationOutcome.CONNECTED, "Snippe accepted your API key."
            )
        if response.status_code == 401:
            return VerificationResult(
                VerificationOutcome.INVALID_CREDENTIALS,
                "Snippe rejected this API key. Check it in your Snippe dashboard.",
            )
        if response.status_code == 403:
            return VerificationResult(
                VerificationOutcome.CONFIGURATION_INCOMPLETE,
                "The key is valid but can't read payments. Give it the collection:read "
                "scope in your Snippe dashboard.",
            )
        if response.status_code == 429:
            return VerificationResult(
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "Snippe is limiting requests right now. Try again in a few minutes.",
            )
        return VerificationResult(
            VerificationOutcome.PROVIDER_UNAVAILABLE,
            "Snippe didn't give a usable answer. Please try again shortly.",
        )

    async def get_balance(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> ProviderBalance:
        self._require(GatewayCapability.BALANCE)
        response = await self._get_balance_response(credentials)
        data = self._data(response) if response.status_code == 200 else None
        if data is None:
            raise RuntimeError("Snippe balance unavailable")
        available, currency = _money(data.get("available"))
        total, total_currency = _money(data.get("balance"))
        if available is None or not currency:
            raise RuntimeError("Snippe balance unavailable")
        return ProviderBalance(
            available=available,
            currency=currency,
            total=total if total_currency in (None, currency) else None,
        )

    async def create_payment(
        self,
        *,
        credentials: Mapping[str, str],
        environment: GatewayEnvironment,
        request: ProviderPaymentRequest,
    ) -> ProviderPaymentResult:
        """One USSD push. The body is built only from `request`, so a retry
        of one attempt (same Idempotency-Key) is byte-identical and Snippe
        replays its original answer rather than prompting twice.

        FAILED is returned without calling Snippe whenever the request can't
        be sent as documented — never patched up with invented values."""
        self._require(GatewayCapability.COLLECTIONS)
        refusal = self._refusal(request)
        if refusal:
            return ProviderPaymentResult(None, None, CollectionStatus.FAILED, message=refusal)

        body: dict[str, Any] = {
            "payment_type": "mobile",
            "details": {"amount": int(request.amount), "currency": request.currency},
            "phone_number": (request.payer_phone or "").lstrip("+"),
            "customer": {
                "firstname": request.payer_first_name,
                "lastname": request.payer_last_name,
                "email": request.payer_email,
            },
            "metadata": {"reference": request.internal_reference},
        }
        if request.webhook_url:
            body["webhook_url"] = request.webhook_url
        headers = {
            **self._headers(credentials),
            "Idempotency-Key": request.idempotency_key,
            "Content-Type": "application/json",
        }
        try:
            async with self._client() as client:
                response = await client.post(f"{API_BASE}/v1/payments", json=body, headers=headers)
        except httpx.HTTPError:
            return ProviderPaymentResult(
                None,
                None,
                CollectionStatus.AMBIGUOUS,
                message="Snippe didn't answer. The payment will be checked automatically.",
            )

        code = response.status_code
        if code in (200, 201):
            data = self._data(response)
            reference = data.get("reference") if data else None
            if not reference:
                return ProviderPaymentResult(
                    None,
                    None,
                    CollectionStatus.AMBIGUOUS,
                    message="Snippe accepted the request without a payment reference.",
                )
            raw = data.get("status") if data else None
            return ProviderPaymentResult(
                str(reference),
                str(raw) if raw is not None else None,
                CollectionStatus.STK_SENT,
                message="Payment prompt sent to the customer's phone.",
            )
        refusals = {
            400: "Snippe rejected the payment details (amount, phone number or customer).",
            401: "Snippe rejected the gateway's API key. Check it under Payment Gateways.",
            403: "This Snippe key isn't allowed to create payments (collection:create scope).",
            429: "Snippe is busy right now. Wait a moment and try again.",
        }
        if code in refusals:
            return ProviderPaymentResult(
                None, None, CollectionStatus.FAILED, message=refusals[code]
            )
        # 409/422 (key reuse), 5xx (Snippe documents PAY_001 as a 500) and
        # anything else: we can't rule out that a prompt went out.
        return ProviderPaymentResult(
            None,
            None,
            CollectionStatus.AMBIGUOUS,
            message="Snippe's answer was unclear. The payment will be checked automatically.",
        )

    @staticmethod
    def _refusal(request: ProviderPaymentRequest) -> str | None:
        if len(request.idempotency_key) > MAX_IDEMPOTENCY_KEY:
            return "The payment reference is too long for Snippe."
        if request.currency != "TZS":
            return "Snippe only accepts payments in TZS."
        if request.amount != request.amount.to_integral_value():
            return "Snippe only accepts whole-shilling amounts."
        if request.amount < MIN_AMOUNT_TZS:
            return "Snippe's minimum payment is 500 TZS."
        if not request.payer_phone:
            return "A customer phone number is needed."
        if not (request.payer_first_name and request.payer_last_name and request.payer_email):
            return "Snippe needs the customer's first name, last name and email."
        return None

    async def check_payment_status(
        self,
        *,
        credentials: Mapping[str, str],
        environment: GatewayEnvironment,
        internal_reference: str,
        provider_reference: str | None,
    ) -> ProviderPaymentResult:
        self._require(GatewayCapability.STATUS_CHECK)
        if not provider_reference:
            return ProviderPaymentResult(None, None, CollectionStatus.AMBIGUOUS)
        async with self._client() as client:
            response = await client.get(
                f"{API_BASE}/v1/payments/{provider_reference}",
                headers=self._headers(credentials),
            )
        data = self._data(response) if response.status_code == 200 else None
        if data is None:
            return ProviderPaymentResult(provider_reference, None, CollectionStatus.AMBIGUOUS)
        raw = data.get("status")
        raw_status = str(raw) if raw is not None else None
        amount, currency = _money(data.get("amount"))
        return ProviderPaymentResult(
            provider_reference,
            raw_status,
            self.normalize_status(raw_status),
            amount=amount,
            currency=currency,
        )

    def verify_webhook(
        self, *, credentials: Mapping[str, str], headers: Mapping[str, str], body: bytes
    ) -> WebhookVerification:
        self._require(GatewayCapability.WEBHOOKS)
        key = credentials.get("webhook_signing_key")
        lowered = {k.lower(): v for k, v in headers.items()}
        signature = lowered.get(SIGNATURE_HEADER)
        timestamp = lowered.get(TIMESTAMP_HEADER)
        if not key or not signature or not timestamp:
            return WebhookVerification(valid=False)
        try:
            sent_at = int(timestamp.strip())
        except ValueError:
            return WebhookVerification(valid=False)
        if abs(time.time() - sent_at) > WEBHOOK_TOLERANCE_SECONDS:
            return WebhookVerification(valid=False)
        signed = timestamp.strip().encode("utf-8") + b"." + body
        expected = hmac.new(key.encode("utf-8"), signed, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature.strip().lower()):
            return WebhookVerification(valid=False)
        try:
            payload: Any = json.loads(body)
        except ValueError:
            return WebhookVerification(valid=False)
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            return WebhookVerification(valid=False)
        extra = {}
        if data.get("reference"):
            # Snippe's payment reference = our transactions.provider_reference.
            extra["collection_id"] = str(data["reference"])
        event_id = payload.get("id")
        return WebhookVerification(
            valid=True,
            event_id=str(event_id) if event_id else None,
            internal_reference=None,
            raw_status=str(data["status"]) if data.get("status") is not None else None,
            extra=extra,
        )
