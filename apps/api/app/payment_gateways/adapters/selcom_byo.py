"""Selcom — the TENANT'S OWN Selcom merchant account.

Completely separate from the Infinity Billing Gateway's Selcom
integration (app/integrations/selcom_collection): nothing here reads the
platform's Selcom settings, and the platform's credentials are never
used or exposed. Only the request-signing function is shared, because it
implements Selcom's documented algorithm and is already tested.

Source: https://developers.selcommobile.com (read 2026-12-03):

* Credentials: API key, API secret, and ``vendor`` ("Vendor/Merchant ID
  allocated by Selcom"); signatures HS256 (HMAC-SHA256 with the secret).
* Base URL: NOT published — Selcom issues it with the credentials, so the
  tenant enters it; only https hosts under selcommobile.com are accepted.
* Read-only call used for verification:
  ``GET /v1/checkout/list-orders?fromdate=&todate=``. The docs don't
  describe the response to bad credentials, so anything other than a
  clean resultcode 000 is reported as not verified — never as connected.
* Status: ``GET /v1/checkout/order-status?order_id=`` → payment_status.
* Checkout webhooks are per-order and their verification steps aren't
  documented: not accepted; status always comes from order-status.
"""

from __future__ import annotations

import datetime as dt
from collections import OrderedDict
from collections.abc import Mapping
from typing import Any, ClassVar
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from app.core.enums import CollectionStatus
from app.integrations.selcom_collection import constants as selcom
from app.integrations.selcom_collection.client import build_url
from app.integrations.selcom_collection.signing import sign_request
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

LIST_ORDERS_PATH = "/v1/checkout/list-orders"
_ALLOWED_HOST_SUFFIX = ".selcommobile.com"


def selcom_base_url_allowed(value: str) -> bool:
    """https only, on a selcommobile.com host — the backend must never be
    pointed at an arbitrary address with a tenant's signed request."""
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    return (
        parts.scheme == "https"
        and not parts.username
        and not parts.password
        and parts.port in (None, 443)
        and (host == "selcommobile.com" or host.endswith(_ALLOWED_HOST_SUFFIX))
    )


class SelcomByoAdapter(AdapterHttpMixin, PaymentGatewayAdapter):
    definition: ClassVar[ProviderDefinition] = ProviderDefinition(
        key="SELCOM_BYO",
        name="Selcom",
        category=ProviderCategory.REGIONAL_PROCESSOR,
        description=(
            "Use your own Selcom merchant account (API key, API secret and Vendor ID "
            "issued to you by Selcom). Separate from the Infinity Billing Gateway."
        ),
        availability=ProviderAvailability.BETA,
        capabilities=frozenset({GatewayCapability.STATUS_CHECK, GatewayCapability.MOBILE_MONEY}),
        credential_fields=(
            CredentialField(
                key="api_base_url",
                label="API base URL",
                secret=False,
                input_type="url",
                help_text="The Selcom API address Selcom gave you with your credentials.",
                max_length=200,
                pattern=r"https://[A-Za-z0-9.\-]+(:443)?(/[A-Za-z0-9._~\-/]*)?",
                pattern_message=(
                    "Enter the https address Selcom gave you (a selcommobile.com host)."
                ),
            ),
            CredentialField(key="api_key", label="API key"),
            CredentialField(key="api_secret", label="API secret"),
            CredentialField(
                key="vendor",
                label="Vendor ID",
                secret=False,
                help_text="Your Vendor/Merchant ID allocated by Selcom.",
                max_length=100,
            ),
        ),
        # Selcom doesn't publish a separate sandbox.
        environments=(GatewayEnvironment.PRODUCTION,),
        website="https://www.selcom.net",
        documentation_url="https://developers.selcommobile.com",
        webhook_support=WebhookSupport.UNVERIFIABLE,
        sort_order=10,
        monogram="SE",
        status_note=(
            "Connect and verify your own Selcom account. Collecting through it isn't "
            "live in Infinity Billing yet. Payment status is confirmed through Selcom's "
            "order-status API."
        ),
    )

    status_map: ClassVar[Mapping[str, CollectionStatus]] = {
        selcom.PAYMENT_STATUS_COMPLETED: CollectionStatus.COMPLETED,
        selcom.PAYMENT_STATUS_PENDING: CollectionStatus.PENDING,
        selcom.PAYMENT_STATUS_INPROGRESS: CollectionStatus.INPROGRESS,
        selcom.PAYMENT_STATUS_CANCELLED: CollectionStatus.CANCELLED,
        selcom.PAYMENT_STATUS_USERCANCELLED: CollectionStatus.USERCANCELLED,
        selcom.PAYMENT_STATUS_USERCANCELED_WEBHOOK_SPELLING: CollectionStatus.USERCANCELLED,
        selcom.PAYMENT_STATUS_REJECTED: CollectionStatus.REJECTED,
    }

    def check_values(
        self, *, values: Mapping[str, str], environment: GatewayEnvironment
    ) -> str | None:
        url = values.get("api_base_url")
        if url and not selcom_base_url_allowed(url):
            return "The API base URL must be an https address on a selcommobile.com host."
        return None

    async def _get(
        self, credentials: Mapping[str, str], path: str, fields: OrderedDict[str, str]
    ) -> httpx.Response:
        base = credentials["api_base_url"]
        if not selcom_base_url_allowed(base):
            raise ValueError("Selcom base URL not allowed")
        signed = sign_request(
            api_key=credentials["api_key"],
            digest_method="HS256",
            api_secret=credentials["api_secret"],
            private_key_pem=None,
            fields=fields,
        )
        headers = signed.as_dict()
        headers["Accept"] = "application/json"
        async with self._client() as client:
            return await client.get(build_url(base, path), params=dict(fields), headers=headers)

    async def verify_credentials(
        self, *, credentials: Mapping[str, str], environment: GatewayEnvironment
    ) -> VerificationResult:
        required = ("api_base_url", "api_key", "api_secret", "vendor")
        if not all(credentials.get(k) for k in required):
            return VerificationResult(
                VerificationOutcome.CONFIGURATION_INCOMPLETE,
                "The API base URL, API key, API secret and Vendor ID are all needed.",
            )
        if not selcom_base_url_allowed(credentials["api_base_url"]):
            return VerificationResult(
                VerificationOutcome.CONFIGURATION_INCOMPLETE,
                "The API base URL must be an https address on a selcommobile.com host.",
            )
        today = dt.datetime.now(ZoneInfo("Africa/Dar_es_Salaam")).date().isoformat()
        try:
            response = await self._get(
                credentials,
                LIST_ORDERS_PATH,
                OrderedDict([("fromdate", today), ("todate", today)]),
            )
        except httpx.HTTPError:
            return VerificationResult(
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "Selcom couldn't be reached. Please try again shortly.",
            )
        if response.status_code >= 500:
            return VerificationResult(
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "Selcom is having trouble right now. Please try again shortly.",
            )
        if response.status_code >= 400:
            return VerificationResult(
                VerificationOutcome.INVALID_CREDENTIALS,
                "Selcom refused the request. Check the API key, API secret and base URL.",
            )
        try:
            body: Any = response.json()
        except ValueError:
            body = None
        code = str(body.get("resultcode")) if isinstance(body, dict) else None
        if code == "000":
            return VerificationResult(
                VerificationOutcome.CONNECTED, "Selcom accepted your credentials."
            )
        return VerificationResult(
            VerificationOutcome.INVALID_CREDENTIALS,
            "Selcom didn't confirm these credentials. Check the API key, API secret and "
            "Vendor ID with Selcom.",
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
        response = await self._get(
            credentials,
            selcom.ORDER_STATUS_PATH,
            OrderedDict([("order_id", internal_reference)]),
        )
        if response.status_code != 200:
            return ProviderPaymentResult(provider_reference, None, CollectionStatus.AMBIGUOUS)
        try:
            body: Any = response.json()
            data = body.get("data") or []
            row = data[0] if isinstance(data, list) else data
            raw = row.get("payment_status")
            reference = row.get("transid") or provider_reference
        except (ValueError, AttributeError, IndexError, TypeError):
            return ProviderPaymentResult(provider_reference, None, CollectionStatus.AMBIGUOUS)
        raw_status = str(raw) if raw is not None else None
        return ProviderPaymentResult(
            str(reference) if reference else None, raw_status, self.normalize_status(raw_status)
        )
