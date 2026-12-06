"""The SMS provider catalog: which providers a tenant may connect, and
the adapter behind each.

Same rule as the payment gateway catalog: an adapter is built only from
the provider's official API documentation. A provider whose docs could
not be reviewed stays COMING SOON, has no adapter, and nothing can ever be
sent through it.

Review (2026-12-05):
  nextsms        BETA. Full official reference at nextsms.co.tz/api-docs
                 (send, test mode, statuses, reports, callbacks, balance,
                 errors). Adapter built; not yet proven against a live
                 tenant account, hence beta rather than available.
  africastalking COMING SOON. developers.africastalking.com refused
                 automated access (HTTP 403); the official SDK source
                 confirms the request format but not the response schema
                 or status codes, so statuses cannot be normalized from
                 docs.
  swalasms       BETA (2026-12-06). The reference at docs.swalasms.com is
                 client-rendered, but the OpenAPI document it renders
                 (docs.swalasms.com/openapi.json) and its plain-text copy
                 (/llms-full.txt) are public: send, idempotency, status,
                 balance, sender IDs, errors and HMAC-signed webhooks are
                 all specified. Adapter built; beta until a real tenant
                 test SMS and its delivery report are confirmed.
  blessedtexts   COMING SOON. No public API documentation found.
  kilakona       COMING SOON. Website unreachable (404); no documentation.
"""

from dataclasses import dataclass

from app.integrations.sms.base import SmsCredentialField, SmsProviderAdapter
from app.integrations.sms.nextsms import NextSmsAdapter
from app.integrations.sms.swalasms import SwalaSmsAdapter

AVAILABLE = "available"
BETA = "beta"
COMING_SOON = "coming_soon"


@dataclass(frozen=True)
class SmsProviderInfo:
    code: str
    name: str
    availability: str  # available | beta | coming_soon
    website: str | None
    docs_url: str | None
    # Always the reason, for coming-soon providers.
    note: str
    country: str | None = None
    # What Infinity Billing actually uses from this provider, from its docs:
    # send, delivery_status, webhooks (shared token), signed_webhooks,
    # sender_id_check, balance, test_mode.
    capabilities: tuple[str, ...] = ()


KNOWN_PROVIDERS: dict[str, SmsProviderInfo] = {
    p.code: p
    for p in (
        SmsProviderInfo(
            "nextsms",
            "NextSMS",
            BETA,
            "https://nextsms.co.tz",
            "https://nextsms.co.tz/api-docs",
            "Built from NextSMS's official API v2 reference.",
            "TZ",
            ("send", "delivery_status", "webhooks", "balance", "test_mode"),
        ),
        SmsProviderInfo(
            "africastalking",
            "Africa's Talking",
            COMING_SOON,
            "https://africastalking.com",
            "https://developers.africastalking.com",
            "Awaiting a review of the official response and status documentation.",
        ),
        SmsProviderInfo(
            "swalasms",
            "SwalaSMS",
            BETA,
            "https://swalasms.com",
            "https://swalasms.com/developers",
            "Built from SwalaSMS's official API reference (docs.swalasms.com).",
            "TZ",
            (
                "send",
                "delivery_status",
                "signed_webhooks",
                "sender_id_check",
                "balance",
                "test_mode",
            ),
        ),
        SmsProviderInfo(
            "blessedtexts",
            "BlessedTexts",
            COMING_SOON,
            "https://blessedtexts.com",
            None,
            "No public API documentation found yet.",
        ),
        SmsProviderInfo(
            "kilakona",
            "Kilakona",
            COMING_SOON,
            None,
            None,
            "No public API documentation found yet.",
        ),
    )
}

# code -> adapter. Only providers whose official docs were reviewed.
# Tests register an in-memory fake through register_adapter().
def _builtin() -> dict[str, SmsProviderAdapter]:
    return {"nextsms": NextSmsAdapter(), "swalasms": SwalaSmsAdapter()}


_ADAPTERS: dict[str, SmsProviderAdapter] = _builtin()
_TEST_PROVIDERS: dict[str, SmsProviderInfo] = {}


def register_adapter(adapter: SmsProviderAdapter, *, availability: str = AVAILABLE) -> None:
    _ADAPTERS[adapter.code] = adapter
    if adapter.code not in KNOWN_PROVIDERS:
        _TEST_PROVIDERS[adapter.code] = SmsProviderInfo(
            adapter.code, adapter.name, availability, None, None, ""
        )


def unregister_adapter(code: str) -> None:
    _ADAPTERS.pop(code, None)
    _TEST_PROVIDERS.pop(code, None)
    builtin = _builtin()
    if code in builtin:
        _ADAPTERS[code] = builtin[code]


def all_providers() -> list[SmsProviderInfo]:
    return [*KNOWN_PROVIDERS.values(), *_TEST_PROVIDERS.values()]


def provider_info(code: str) -> SmsProviderInfo | None:
    return KNOWN_PROVIDERS.get(code) or _TEST_PROVIDERS.get(code)


def adapter_for(code: str) -> SmsProviderAdapter | None:
    """The adapter for a connectable provider, or None. Never a fallback:
    a coming-soon provider has no adapter even if one were registered."""
    info = provider_info(code)
    if info is None or info.availability == COMING_SOON:
        return None
    return _ADAPTERS.get(code)


def credential_fields(code: str) -> tuple[SmsCredentialField, ...]:
    adapter = adapter_for(code)
    return adapter.credential_fields if adapter is not None else ()
