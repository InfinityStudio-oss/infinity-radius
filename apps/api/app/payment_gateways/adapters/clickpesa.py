"""ClickPesa — tenant-owned merchant account.

Source: https://docs.clickpesa.com (read 2026-12-03):

* Auth: ``POST https://api.clickpesa.com/third-parties/generate-token``
  with headers ``client-id`` and ``api-key``. 200 → ``{success, token}``;
  the token already includes "Bearer " and is valid for 1 hour.
  403 messages: "Invalid client details", "Invalid or Expired API-Key",
  "Unauthorized API-Key". 429 when rate-limited (1 successful token per
  Client ID per IP every 3 minutes).
* No sandbox: every call is live production. API access (including
  token generation) needs approved KYC.
* Status: ``GET /third-parties/payments/{orderReference}`` → array with
  ``status`` in SUCCESS | SETTLED | PROCESSING | PENDING | FAILED.
* Webhooks may carry a ``checksum``, but the docs don't say where the
  checksum key comes from, so deliveries can't be authenticated: they are
  not accepted, and status always comes from the API above.
"""

from __future__ import annotations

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
)

API_BASE = "https://api.clickpesa.com/third-parties"


class ClickPesaAdapter(AdapterHttpMixin, PaymentGatewayAdapter):
    definition: ClassVar[ProviderDefinition] = ProviderDefinition(
        key="CLICKPESA",
        name="ClickPesa",
        category=ProviderCategory.REGIONAL_PROCESSOR,
        description=(
            "Receive mobile money payments into your own ClickPesa account using a "
            "ClickPesa application's Client ID and API key."
        ),
        availability=ProviderAvailability.BETA,
        capabilities=frozenset({GatewayCapability.STATUS_CHECK, GatewayCapability.MOBILE_MONEY}),
        credential_fields=(
            CredentialField(
                key="client_id",
                label="Client ID",
                secret=False,
                help_text="ClickPesa dashboard → Settings → Developers → your application.",
                max_length=200,
            ),
            CredentialField(
                key="api_key",
                label="API key",
                help_text="From the same ClickPesa application. Shown masked after saving.",
            ),
        ),
        # ClickPesa has no sandbox — every request is live.
        environments=(GatewayEnvironment.PRODUCTION,),
        website="https://clickpesa.com",
        documentation_url="https://docs.clickpesa.com",
        webhook_support=WebhookSupport.UNVERIFIABLE,
        sort_order=60,
        monogram="CP",
        status_note=(
            "Production only — ClickPesa has no sandbox. Connect and verify now; "
            "collecting through ClickPesa isn't live in Infinity Billing yet. ClickPesa "
            "webhooks can't be authenticated from its documentation, so payment status "
            "is always confirmed through ClickPesa's API."
        ),
    )

    status_map: ClassVar[Mapping[str, CollectionStatus]] = {
        "SUCCESS": CollectionStatus.COMPLETED,
        "SETTLED": CollectionStatus.COMPLETED,
        "PROCESSING": CollectionStatus.PENDING,
        "PENDING": CollectionStatus.PENDING,
        "FAILED": CollectionStatus.FAILED,
    }

    async def _token(
        self, client: httpx.AsyncClient, credentials: Mapping[str, str]
    ) -> httpx.Response:
        return await client.post(
            f"{API_BASE}/generate-token",
            headers={
                "client-id": credentials["client_id"],
                "api-key": credentials["api_key"],
                "Accept": "application/json",
            },
        )

    async def verify_credentials(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> VerificationResult:
        if not credentials.get("client_id") or not credentials.get("api_key"):
            return VerificationResult(
                VerificationOutcome.CONFIGURATION_INCOMPLETE,
                "Both the Client ID and the API key are needed.",
            )
        try:
            async with self._client() as client:
                response = await self._token(client, credentials)
        except httpx.HTTPError:
            return VerificationResult(
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "ClickPesa couldn't be reached. Please try again shortly.",
            )
        if response.status_code == 200:
            try:
                body: Any = response.json()
            except ValueError:
                body = None
            if isinstance(body, dict) and body.get("success") is True and body.get("token"):
                return VerificationResult(
                    VerificationOutcome.CONNECTED, "ClickPesa accepted your Client ID and API key."
                )
            return VerificationResult(
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "ClickPesa didn't give a usable answer. Please try again shortly.",
            )
        if response.status_code in (401, 403):
            return VerificationResult(
                VerificationOutcome.INVALID_CREDENTIALS,
                "ClickPesa rejected these credentials. Check the Client ID and API key — "
                "API access also needs your ClickPesa KYC to be approved.",
            )
        if response.status_code == 429:
            return VerificationResult(
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "ClickPesa limits how often credentials can be checked. Try again in a few "
                "minutes.",
            )
        return VerificationResult(
            VerificationOutcome.PROVIDER_UNAVAILABLE,
            "ClickPesa couldn't be reached. Please try again shortly.",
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
        async with self._client() as client:
            token_response = await self._token(client, credentials)
            token = None
            if token_response.status_code == 200:
                try:
                    token = token_response.json().get("token")
                except (ValueError, AttributeError):
                    token = None
            if not token:
                return ProviderPaymentResult(provider_reference, None, CollectionStatus.AMBIGUOUS)
            # Looked up by OUR order reference, which is what ClickPesa indexes.
            response = await client.get(
                f"{API_BASE}/payments/{internal_reference}",
                headers={"Authorization": str(token), "Accept": "application/json"},
            )
        if response.status_code != 200:
            return ProviderPaymentResult(provider_reference, None, CollectionStatus.AMBIGUOUS)
        try:
            body: Any = response.json()
            rows = body if isinstance(body, list) else body.get("data", [])
            row = rows[0]
            raw = row.get("status")
            reference = row.get("id") or provider_reference
        except (ValueError, AttributeError, IndexError, KeyError, TypeError):
            return ProviderPaymentResult(provider_reference, None, CollectionStatus.AMBIGUOUS)
        if len(rows) != 1:
            # More than one payment for one order reference needs a person.
            return ProviderPaymentResult(provider_reference, None, CollectionStatus.REQUIRES_REVIEW)
        raw_status = str(raw) if raw is not None else None
        return ProviderPaymentResult(
            str(reference) if reference else None, raw_status, self.normalize_status(raw_status)
        )
