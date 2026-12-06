"""SonicPesa — tenant-owned merchant account (Beta: connect and verify).

Source: SonicPesa API documentation, https://sonicpesa.com/docs
(read 2026-12-06):

* Host ``https://api.sonicpesa.com/api/v1``; every call carries
  ``X-API-KEY`` and ``X-API-SECRET``. No sandbox is documented.
* ``POST /payment/order_status`` with ``{order_id}`` →
  ``data.payment_status`` in SUCCESS | PENDING | CANCELLED | REJECTED.
  Documented errors include 401 and 404 "Not Found - Resource does not
  exist". Observed 2026-12-06: no key → 403, unknown key → 401
  "Unauthorized. Invalid or inactive API key."
* Webhooks carry ``X-SonicPesa-Signature`` = HMAC-SHA256 of the raw body
  under the API secret.

Verification looks up an order id that can't exist: valid keys get 404,
nothing is read or moved. Collections stay off until a first payment has
been proven end to end.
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

API_BASE = "https://api.sonicpesa.com/api/v1"


class SonicPesaAdapter(AdapterHttpMixin, PaymentGatewayAdapter):
    definition: ClassVar[ProviderDefinition] = ProviderDefinition(
        key="SONICPESA",
        name="SonicPesa",
        category=ProviderCategory.MOBILE_MONEY,
        description="Connect your own SonicPesa account with its API key and API secret.",
        availability=ProviderAvailability.BETA,
        capabilities=frozenset({GatewayCapability.MOBILE_MONEY}),
        credential_fields=(
            CredentialField(
                key="api_key",
                label="API key",
                help_text="SonicPesa dashboard → API keys. Shown masked after saving.",
            ),
            CredentialField(
                key="api_secret",
                label="API secret",
                help_text="Issued with the API key. Shown masked after saving.",
            ),
        ),
        # SonicPesa documents no sandbox — every key is live.
        environments=(GatewayEnvironment.PRODUCTION,),
        website="https://sonicpesa.com",
        documentation_url="https://sonicpesa.com/docs",
        webhook_support=WebhookSupport.NONE,
        sort_order=50,
        monogram="SP",
        status_note=(
            "Production only — SonicPesa documents no sandbox. Connect and verify your API "
            "key; collecting through SonicPesa isn't live in Infinity Billing yet."
        ),
    )

    async def verify_credentials(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> VerificationResult:
        if not credentials.get("api_key") or not credentials.get("api_secret"):
            return VerificationResult(
                VerificationOutcome.CONFIGURATION_INCOMPLETE,
                "Both the API key and the API secret are needed.",
            )
        probe = f"ib-verify-{uuid.uuid4().hex}"  # never an existing order
        try:
            async with self._client() as client:
                response = await client.post(
                    f"{API_BASE}/payment/order_status",
                    json={"order_id": probe},
                    headers={
                        "X-API-KEY": credentials["api_key"],
                        "X-API-SECRET": credentials["api_secret"],
                        "Accept": "application/json",
                    },
                )
        except httpx.HTTPError:
            return VerificationResult(
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "SonicPesa couldn't be reached. Please try again shortly.",
            )
        if response.status_code == 404:
            return VerificationResult(
                VerificationOutcome.CONNECTED, "SonicPesa accepted your API key and secret."
            )
        if response.status_code in (401, 403):
            return VerificationResult(
                VerificationOutcome.INVALID_CREDENTIALS,
                "SonicPesa rejected these credentials, or the API key is inactive.",
            )
        return VerificationResult(
            VerificationOutcome.PROVIDER_UNAVAILABLE,
            "SonicPesa didn't give a usable answer. Please try again shortly.",
        )
