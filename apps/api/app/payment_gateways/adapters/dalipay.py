"""DaliPay — tenant-owned merchant account (Beta: connect and verify).

Source: the DaliPay Handbook, https://dalipay.co.tz/documentation
(read 2026-12-06):

* Every call carries ``X-Public-Key`` and ``X-Secret-Key``. The key pair
  alone decides the environment — there is no separate flag:
  ``gw_pk_test_… / gw_sk_test_…`` are simulated (no USSD, no money),
  ``gw_pk_production_… / gw_sk_production_…`` are real money.
* ``GET /api/v1/collections/{uuid}/status``; documented errors: 401 bad or
  missing keys, 403 IP not on the merchant's whitelist or KYC needed,
  404 "Unknown collection/disbursement UUID for this merchant".
* Callbacks carry ``X-Signature`` = HMAC-SHA256 of the raw body under the
  merchant's callback secret.

The handbook writes the host as ``your-gateway-domain``. The host used here
is the one DaliPay's own dashboard runs on, where that endpoint answers an
unauthenticated request with the documented 401 "Missing X-Public-Key or
X-Secret-Key header" (checked 2026-12-06) — observed, not published, which
is one reason this stays Beta and verify-only.

Verification looks up a random UUID: valid keys get 404, nothing is read
or moved.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import ClassVar

import httpx

from app.payment_gateways.adapters._http import AdapterHttpMixin
from app.payment_gateways.base import (
    CredentialField,
    GatewayCapability,
    GatewayEnvironment,
    PaymentGatewayAdapter,
    ProviderAvailability,
    ProviderCategory,
    ProviderDefinition,
    VerificationOutcome,
    VerificationResult,
    WebhookSupport,
)

API_BASE = "https://app.dalipay.co.tz"

_ENV_WORD = {GatewayEnvironment.SANDBOX: "test", GatewayEnvironment.PRODUCTION: "production"}


class DaliPayAdapter(AdapterHttpMixin, PaymentGatewayAdapter):
    definition: ClassVar[ProviderDefinition] = ProviderDefinition(
        key="DALIPAY",
        name="DaliPay",
        category=ProviderCategory.MOBILE_MONEY,
        description="Connect your own DaliPay merchant account with its public and secret keys.",
        availability=ProviderAvailability.BETA,
        capabilities=frozenset({GatewayCapability.MOBILE_MONEY}),
        credential_fields=(
            CredentialField(
                key="public_key",
                label="Public key",
                secret=False,
                help_text=(
                    "DaliPay dashboard → API keys. Starts with gw_pk_test_ (test) or "
                    "gw_pk_production_ (live)."
                ),
                max_length=200,
                pattern=r"gw_pk_(test|production)_[A-Za-z0-9]{8,160}",
                pattern_message=(
                    "Use your DaliPay public key — it starts with gw_pk_test_ or gw_pk_production_."
                ),
            ),
            CredentialField(
                key="secret_key",
                label="Secret key",
                help_text="From the same key pair. Shown masked after saving.",
                pattern=r"gw_sk_(test|production)_[A-Za-z0-9]{8,200}",
                pattern_message=(
                    "Use your DaliPay secret key — it starts with gw_sk_test_ or gw_sk_production_."
                ),
            ),
        ),
        environments=(GatewayEnvironment.SANDBOX, GatewayEnvironment.PRODUCTION),
        website="https://dalipay.co.tz",
        documentation_url="https://dalipay.co.tz/documentation",
        webhook_support=WebhookSupport.NONE,
        sort_order=40,
        monogram="DP",
        status_note=(
            "Connect and verify your DaliPay keys; test keys verify against DaliPay's "
            "simulated environment. Collecting through DaliPay isn't live in Infinity "
            "Billing yet — DaliPay's documentation doesn't publish its API address."
        ),
    )

    def check_values(
        self, *, values: Mapping[str, str], environment: GatewayEnvironment
    ) -> str | None:
        word = _ENV_WORD[environment]
        for field, prefix in (("public_key", "gw_pk_"), ("secret_key", "gw_sk_")):
            value = values.get(field, "")
            if value and not value.startswith(f"{prefix}{word}_"):
                return (
                    f"These keys don't match {environment.value}. Use the key pair starting "
                    f"with gw_pk_{word}_ and gw_sk_{word}_."
                )
        return None

    async def verify_credentials(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> VerificationResult:
        if not credentials.get("public_key") or not credentials.get("secret_key"):
            return VerificationResult(
                VerificationOutcome.CONFIGURATION_INCOMPLETE,
                "Both the public key and the secret key are needed.",
            )
        mismatch = self.check_values(values=credentials, environment=environment)
        if mismatch:
            return VerificationResult(VerificationOutcome.CONFIGURATION_INCOMPLETE, mismatch)
        probe = uuid.uuid4()  # never an existing payment
        try:
            async with self._client() as client:
                response = await client.get(
                    f"{API_BASE}/api/v1/collections/{probe}/status",
                    headers={
                        "X-Public-Key": credentials["public_key"],
                        "X-Secret-Key": credentials["secret_key"],
                        "Accept": "application/json",
                    },
                )
        except httpx.HTTPError:
            return VerificationResult(
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "DaliPay couldn't be reached. Please try again shortly.",
            )
        if response.status_code == 404:
            return VerificationResult(VerificationOutcome.CONNECTED, "DaliPay accepted your keys.")
        if response.status_code == 401:
            return VerificationResult(
                VerificationOutcome.INVALID_CREDENTIALS,
                "DaliPay rejected these keys. Check the public and secret key pair.",
            )
        if response.status_code == 403:
            return VerificationResult(
                VerificationOutcome.CONFIGURATION_INCOMPLETE,
                "DaliPay accepted the keys but refused the request: allow Infinity Billing's "
                "server address on your DaliPay IP whitelist, or complete KYC for live keys.",
            )
        return VerificationResult(
            VerificationOutcome.PROVIDER_UNAVAILABLE,
            "DaliPay didn't give a usable answer. Please try again shortly.",
        )
