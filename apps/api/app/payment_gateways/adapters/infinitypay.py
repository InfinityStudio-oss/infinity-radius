"""InfinityPay — tenant-owned merchant account.

Source: InfinityPay's merchant API documentation (docs/api.md and the
webhook integration guide of the InfinityPay platform, 2026-12):

* Auth: the SECRET key (``sk_test_…`` sandbox / ``sk_live_…`` live) as
  ``Authorization: Bearer <key>``. The public key (``pk_…``) never
  authenticates. The key implies the merchant and the environment.
* Host: ``https://api.infinitypay.me``.
* Collect (Direct Wallet Push — the integration InfinityPay documents for
  "a billing platform collecting payments on behalf of InfinityPay
  merchants"): ``POST /v1/collections/wallet-push`` with a REQUIRED
  ``Idempotency-Key`` header and ``{amount, currency, phone, reference}``.
  202 → ``data.collection_id`` + ``status: processing``. 202 means the
  prompt was sent, never that the customer paid. Retrying with the same
  key and body returns the original result: no second prompt.
* Status: ``GET /v1/collections/{collection_id}`` → ``data.status`` in
  created | processing | pending_review | pending_clearance | successful |
  failed | cancelled | reversed, with amount, currency and, on failure,
  ``failure_reason_code`` / ``failure_reason_message`` (the message is
  documented as safe to show a user). ``collection_id`` is InfinityPay's
  id, not ours. An unacted push fails with ``expired`` after ~30 minutes,
  and for 24 hours after that a late ``successful`` is still possible.
* Webhooks: optional signing secret; when set, every delivery carries
  ``X-Infinity-Signature`` = hex HMAC-SHA256 of the exact raw body, plus
  ``X-Infinity-Delivery`` (dedupe key).
* Verification without moving money: look up a random collection id. A
  valid key gets 404; an invalid one 401; a key missing the
  ``collections:read`` scope, or an IP not on the key's allow-list, 403.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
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
    ProviderCategory,
    ProviderDefinition,
    ProviderPaymentRequest,
    ProviderPaymentResult,
    VerificationOutcome,
    VerificationResult,
    WebhookSupport,
    WebhookVerification,
)

API_BASE = "https://api.infinitypay.me"
SIGNATURE_HEADER = "x-infinity-signature"
DELIVERY_HEADER = "x-infinity-delivery"

_KEY_PREFIX = {
    GatewayEnvironment.SANDBOX: "sk_test_",
    GatewayEnvironment.PRODUCTION: "sk_live_",
}


class InfinityPayAdapter(AdapterHttpMixin, PaymentGatewayAdapter):
    definition: ClassVar[ProviderDefinition] = ProviderDefinition(
        key="INFINITYPAY",
        name="InfinityPay",
        category=ProviderCategory.REGIONAL_PROCESSOR,
        description=(
            "Receive customer payments into your own InfinityPay merchant account "
            "with your InfinityPay API key."
        ),
        availability=ProviderAvailability.BETA,
        capabilities=frozenset(
            {
                GatewayCapability.COLLECTIONS,
                GatewayCapability.STATUS_CHECK,
                GatewayCapability.WEBHOOKS,
                GatewayCapability.MOBILE_MONEY,
            }
        ),
        credential_fields=(
            CredentialField(
                key="secret_key",
                label="Secret key",
                help_text=(
                    "InfinityPay Merchant Portal → API Credentials. Starts with sk_test_ "
                    "(sandbox) or sk_live_ (live). The public key (pk_…) can't be used."
                ),
                pattern=r"sk_(test|live)_[A-Za-z0-9_\-]{8,200}",
                pattern_message=(
                    "Use your InfinityPay secret key — it starts with sk_test_ or sk_live_."
                ),
            ),
            CredentialField(
                key="webhook_signing_secret",
                label="Webhook signing secret",
                required=False,
                help_text=(
                    "Optional. Generate it in the Merchant Portal's webhook settings so "
                    "Infinity Billing can accept InfinityPay webhooks."
                ),
            ),
        ),
        environments=(GatewayEnvironment.SANDBOX, GatewayEnvironment.PRODUCTION),
        website="https://infinitypay.me",
        webhook_support=WebhookSupport.SIGNED,
        sort_order=30,
        monogram="IP",
        status_note=(
            "Customer payments are pushed to the customer's phone and settle in your own "
            "InfinityPay account — not in your Infinity Billing wallet. Beta until the "
            "first live payment has been confirmed end to end."
        ),
    )

    status_map: ClassVar[Mapping[str, CollectionStatus]] = {
        "CREATED": CollectionStatus.PENDING,
        "PROCESSING": CollectionStatus.PENDING,
        # Held for review on InfinityPay's side; not credited yet. The
        # partner guide spells it pending_review, the API pending_clearance.
        "PENDING_REVIEW": CollectionStatus.PENDING,
        "PENDING_CLEARANCE": CollectionStatus.PENDING,
        "SUCCESSFUL": CollectionStatus.COMPLETED,
        "FAILED": CollectionStatus.FAILED,
        "CANCELLED": CollectionStatus.CANCELLED,
        # Money that arrived and was taken back needs a person.
        "REVERSED": CollectionStatus.REQUIRES_REVIEW,
    }

    def check_values(
        self, *, values: Mapping[str, str], environment: GatewayEnvironment
    ) -> str | None:
        key = values.get("secret_key", "")
        expected = _KEY_PREFIX[environment]
        if key and not key.startswith(expected):
            other = "sandbox" if environment is GatewayEnvironment.PRODUCTION else "live"
            return (
                f"That is a {other} key. Use a key starting with {expected} for "
                f"{environment.value}."
            )
        return None

    def _headers(self, credentials: Mapping[str, str]) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {credentials['secret_key']}",
            "Accept": "application/json",
        }

    async def verify_credentials(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> VerificationResult:
        if not credentials.get("secret_key"):
            return VerificationResult(
                VerificationOutcome.CONFIGURATION_INCOMPLETE, "The secret key is missing."
            )
        mismatch = self.check_values(values=credentials, environment=environment)
        if mismatch:
            return VerificationResult(VerificationOutcome.CONFIGURATION_INCOMPLETE, mismatch)
        probe = uuid.uuid4()  # never an existing payment: nothing is read or moved
        try:
            async with self._client() as client:
                response = await client.get(
                    f"{API_BASE}/v1/collections/{probe}", headers=self._headers(credentials)
                )
        except httpx.HTTPError:
            return VerificationResult(
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "InfinityPay couldn't be reached. Please try again shortly.",
            )
        if response.status_code in (200, 404):
            return VerificationResult(
                VerificationOutcome.CONNECTED, "InfinityPay accepted your secret key."
            )
        if response.status_code == 401:
            return VerificationResult(
                VerificationOutcome.INVALID_CREDENTIALS,
                "InfinityPay rejected this secret key. Check it, or rotate it in the "
                "Merchant Portal.",
            )
        if response.status_code == 403:
            return VerificationResult(
                VerificationOutcome.CONFIGURATION_INCOMPLETE,
                "The key is valid but not allowed to read payments. Give it the "
                "collections:read scope, or allow Infinity Billing's server address on "
                "the key's IP allow-list.",
            )
        return VerificationResult(
            VerificationOutcome.PROVIDER_UNAVAILABLE,
            "InfinityPay didn't give a usable answer. Please try again shortly.",
        )

    async def create_payment(
        self,
        *,
        credentials: Mapping[str, str],
        environment: GatewayEnvironment,
        request: ProviderPaymentRequest,
    ) -> ProviderPaymentResult:
        """One Direct Wallet Push. The body is built only from `request`, so
        a retry of the same attempt (same idempotency key) is byte-identical
        and InfinityPay replays its original answer instead of prompting the
        customer again. Outcomes:

        STK_SENT   202 with a collection_id — prompt sent, not paid
        FAILED     InfinityPay definitively refused (nothing was sent)
        AMBIGUOUS  we can't tell whether a prompt went out (timeout, 5xx,
                   409) — resolved later by replaying the same key
        """
        self._require(GatewayCapability.COLLECTIONS)
        body: dict[str, str] = {
            "amount": f"{request.amount:.2f}",
            "currency": request.currency,
            "phone": request.payer_phone or "",
            "reference": request.internal_reference,
        }
        headers = {
            **self._headers(credentials),
            "Idempotency-Key": request.idempotency_key,
            "Content-Type": "application/json",
        }
        try:
            async with self._client() as client:
                response = await client.post(
                    f"{API_BASE}/v1/collections/wallet-push", json=body, headers=headers
                )
        except httpx.HTTPError:
            return ProviderPaymentResult(
                None,
                None,
                CollectionStatus.AMBIGUOUS,
                message="InfinityPay didn't answer. The payment will be checked automatically.",
            )

        code = response.status_code
        if code in (200, 201, 202):
            data = self._data(response)
            collection_id = data.get("collection_id") if data else None
            if not collection_id:
                return ProviderPaymentResult(
                    None,
                    None,
                    CollectionStatus.AMBIGUOUS,
                    message="InfinityPay accepted the request without a payment id.",
                )
            raw = data.get("status") if data else None
            return ProviderPaymentResult(
                str(collection_id),
                str(raw) if raw is not None else None,
                CollectionStatus.STK_SENT,
                message="Payment prompt sent to the customer's phone.",
            )
        refusals = {
            401: "InfinityPay rejected the gateway's secret key. Check it under Payment Gateways.",
            403: (
                "InfinityPay refused this key for payments (account not approved, missing "
                "scope, or IP allow-list)."
            ),
            429: "InfinityPay is busy right now. Wait a moment and try again.",
        }
        if code in refusals:
            return ProviderPaymentResult(
                None, None, CollectionStatus.FAILED, message=refusals[code]
            )
        if code in (400, 422):
            return ProviderPaymentResult(
                None,
                None,
                CollectionStatus.FAILED,
                message="InfinityPay rejected the payment details (amount or phone number).",
            )
        # 409 (same key, different body), any other 4xx and every 5xx: we
        # can't rule out that a prompt went out.
        return ProviderPaymentResult(
            None,
            None,
            CollectionStatus.AMBIGUOUS,
            message="InfinityPay's answer was unclear. The payment will be checked automatically.",
        )

    @staticmethod
    def _data(response: httpx.Response) -> dict[str, Any] | None:
        try:
            body: Any = response.json()
        except ValueError:
            return None
        data = body.get("data") if isinstance(body, dict) else None
        return data if isinstance(data, dict) else None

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
            # The lookup is by InfinityPay's collection_id; without it the
            # outcome is unknown — never guessed.
            return ProviderPaymentResult(None, None, CollectionStatus.AMBIGUOUS)
        async with self._client() as client:
            response = await client.get(
                f"{API_BASE}/v1/collections/{provider_reference}",
                headers=self._headers(credentials),
            )
        data = self._data(response) if response.status_code == 200 else None
        if data is None:
            return ProviderPaymentResult(provider_reference, None, CollectionStatus.AMBIGUOUS)
        raw = data.get("status")
        raw_status = str(raw) if raw is not None else None
        try:
            amount = Decimal(str(data["amount"])) if data.get("amount") is not None else None
        except (InvalidOperation, ValueError):
            amount = None
        failure_code = data.get("failure_reason_code")
        failure_message = data.get("failure_reason_message")
        return ProviderPaymentResult(
            provider_reference,
            raw_status,
            self.normalize_status(raw_status),
            amount=amount,
            currency=str(data["currency"]) if data.get("currency") else None,
            failure_code=str(failure_code) if failure_code else None,
            message=str(failure_message)[:300] if failure_message else None,
        )

    def verify_webhook(
        self, *, credentials: Mapping[str, str], headers: Mapping[str, str], body: bytes
    ) -> WebhookVerification:
        self._require(GatewayCapability.WEBHOOKS)
        secret = credentials.get("webhook_signing_secret")
        lowered = {k.lower(): v for k, v in headers.items()}
        signature = lowered.get(SIGNATURE_HEADER)
        if not secret or not signature:
            # Unsigned deliveries are never trusted.
            return WebhookVerification(valid=False)
        expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature.strip().lower()):
            return WebhookVerification(valid=False)
        try:
            payload: Any = json.loads(body)
        except ValueError:
            return WebhookVerification(valid=False)
        if not isinstance(payload, dict):
            return WebhookVerification(valid=False)
        extra = {}
        if payload.get("collection_id"):
            extra["collection_id"] = str(payload["collection_id"])
        return WebhookVerification(
            valid=True,
            event_id=lowered.get(DELIVERY_HEADER),
            internal_reference=(
                str(payload["merchant_reference"]) if payload.get("merchant_reference") else None
            ),
            raw_status=str(payload["status"]) if payload.get("status") is not None else None,
            extra=extra,
        )
