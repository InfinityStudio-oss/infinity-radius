"""InfinityPay — tenant-owned merchant account.

Source: InfinityPay's merchant API documentation (docs/api.md and the
webhook integration guide of the InfinityPay platform, 2026-12):

* Auth: the SECRET key (``sk_test_…`` sandbox / ``sk_live_…`` live) as
  ``Authorization: Bearer <key>``. The public key (``pk_…``) never
  authenticates. The key implies the merchant and the environment.
* Host: ``https://api.infinitypay.me``.
* Status: ``GET /v1/collections/{collection_id}`` → ``data.status`` in
  created | processing | pending_clearance | successful | failed |
  cancelled | reversed. ``collection_id`` is InfinityPay's id, not ours.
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
            "Connect and verify your key now. Collecting payments through InfinityPay "
            "isn't live in Infinity Billing yet, so it can't be your default gateway."
        ),
    )

    status_map: ClassVar[Mapping[str, CollectionStatus]] = {
        "CREATED": CollectionStatus.PENDING,
        "PROCESSING": CollectionStatus.PENDING,
        # Held for review on InfinityPay's side; not credited yet.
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
        if response.status_code != 200:
            return ProviderPaymentResult(provider_reference, None, CollectionStatus.AMBIGUOUS)
        try:
            body: Any = response.json()
            raw = body["data"]["status"]
        except (ValueError, KeyError, TypeError):
            return ProviderPaymentResult(provider_reference, None, CollectionStatus.AMBIGUOUS)
        raw_status = str(raw) if raw is not None else None
        return ProviderPaymentResult(
            provider_reference, raw_status, self.normalize_status(raw_status)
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
