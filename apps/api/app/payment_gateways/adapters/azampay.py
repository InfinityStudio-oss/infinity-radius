"""AzamPay — tenant-owned merchant account (Beta: connect and verify).

Source: AzamPay's official OpenAPI schema,
https://developerdocs.azampay.co.tz/tanzania/v1/schema.json (read 2026-12-06):

* Token: ``POST https://authenticator-sandbox.azampay.co.tz/AppRegistration/GenerateToken``
  with ``{appName, clientId, clientSecret}`` (all required, from the app
  registered in AzamPay's developer portal). 200 → ``{data: {accessToken,
  expire}, success: true}``; 423 → "Provided detail is not valid for this
  app or secret key has been expired".
* Only SANDBOX hosts are published. Production hosts are issued by AzamPay
  after merchant onboarding and aren't documented, so production can't be
  offered without guessing an address.
* The schema documents mobile checkout (``/azampay/mno/checkout``) but no
  collection status lookup (the only transaction-status call is for
  disbursements), so collections stay off until a status source exists.

Verification only generates a token: nothing is charged.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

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

AUTH_BASE = {GatewayEnvironment.SANDBOX: "https://authenticator-sandbox.azampay.co.tz"}


class AzamPayAdapter(AdapterHttpMixin, PaymentGatewayAdapter):
    definition: ClassVar[ProviderDefinition] = ProviderDefinition(
        key="AZAMPAY",
        name="AzamPay",
        category=ProviderCategory.MOBILE_MONEY,
        description=(
            "Connect your own AzamPay app with its app name, Client ID and Client Secret."
        ),
        availability=ProviderAvailability.BETA,
        capabilities=frozenset({GatewayCapability.MOBILE_MONEY}),
        credential_fields=(
            CredentialField(
                key="app_name",
                label="App name",
                secret=False,
                help_text="The name of the app you registered in AzamPay's developer portal.",
                max_length=200,
            ),
            CredentialField(
                key="client_id",
                label="Client ID",
                secret=False,
                help_text="Issued when you registered the app.",
                max_length=200,
            ),
            CredentialField(
                key="client_secret",
                label="Client secret",
                help_text="Issued with the Client ID. Shown masked after saving.",
                max_length=4096,
            ),
        ),
        environments=(GatewayEnvironment.SANDBOX,),
        website="https://azampay.co.tz",
        documentation_url="https://developerdocs.azampay.co.tz",
        webhook_support=WebhookSupport.NONE,
        sort_order=20,
        monogram="AZ",
        status_note=(
            "Sandbox only for now — AzamPay issues production addresses privately after "
            "onboarding. Connect and verify your sandbox app; collecting through AzamPay "
            "isn't live in Infinity Billing yet because AzamPay doesn't document a payment "
            "status lookup."
        ),
    )

    async def verify_credentials(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> VerificationResult:
        if not all(credentials.get(k) for k in ("app_name", "client_id", "client_secret")):
            return VerificationResult(
                VerificationOutcome.CONFIGURATION_INCOMPLETE,
                "The app name, Client ID and Client secret are all needed.",
            )
        base = AUTH_BASE.get(environment)
        if base is None:
            return VerificationResult(
                VerificationOutcome.CONFIGURATION_INCOMPLETE,
                "AzamPay's production address isn't published, so only sandbox can be verified.",
            )
        try:
            async with self._client() as client:
                response = await client.post(
                    f"{base}/AppRegistration/GenerateToken",
                    json={
                        "appName": credentials["app_name"],
                        "clientId": credentials["client_id"],
                        "clientSecret": credentials["client_secret"],
                    },
                    headers={"Accept": "application/json"},
                )
        except httpx.HTTPError:
            return VerificationResult(
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "AzamPay couldn't be reached. Please try again shortly.",
            )
        if response.status_code == 200:
            try:
                body: Any = response.json()
            except ValueError:
                body = None
            data = body.get("data") if isinstance(body, dict) else None
            if (
                isinstance(body, dict)
                and body.get("success") is True
                and isinstance(data, dict)
                and data.get("accessToken")
            ):
                return VerificationResult(
                    VerificationOutcome.CONNECTED, "AzamPay accepted your app credentials."
                )
            return VerificationResult(
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "AzamPay didn't give a usable answer. Please try again shortly.",
            )
        if response.status_code in (401, 403, 423):
            return VerificationResult(
                VerificationOutcome.INVALID_CREDENTIALS,
                "AzamPay rejected these details. Check the app name, Client ID and Client "
                "secret — the secret may also have expired.",
            )
        return VerificationResult(
            VerificationOutcome.PROVIDER_UNAVAILABLE,
            "AzamPay couldn't be reached. Please try again shortly.",
        )
