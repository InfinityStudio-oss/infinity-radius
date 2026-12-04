"""Which SMS providers Infinity Billing knows about, and which can send.

Same rule as the payment gateway catalog: an adapter is built only from
the provider's official API documentation, and until it is, the provider
is listed as COMING SOON and nothing is ever sent through it.

SwalaSMS: selected as the intended provider, but no official API
documentation could be found (endpoints, authentication, sender-ID
parameter and delivery-report format are all unverified). No adapter is
registered for it, so with SMS_PROVIDER=swalasms the platform reports
"not configured" and sends nothing. Add `SwalaSmsProvider` here once the
provider supplies its API reference.
"""

from dataclasses import dataclass

from app.core.config import get_settings
from app.integrations.sms.base import SmsProvider


@dataclass(frozen=True)
class SmsProviderInfo:
    code: str
    name: str
    # "available" only when an adapter is registered below.
    availability: str
    note: str


KNOWN_PROVIDERS: dict[str, SmsProviderInfo] = {
    "swalasms": SmsProviderInfo(
        code="swalasms",
        name="SwalaSMS",
        availability="coming_soon",
        note="Awaiting the provider's official API documentation.",
    ),
}

# code -> adapter instance. Empty in production until an adapter is built
# from official documentation. Tests register a fake here.
_ADAPTERS: dict[str, SmsProvider] = {}


def register_adapter(adapter: SmsProvider) -> None:
    _ADAPTERS[adapter.code] = adapter


def unregister_adapter(code: str) -> None:
    _ADAPTERS.pop(code, None)


@dataclass(frozen=True)
class ProviderStatus:
    # disabled | not_configured | coming_soon | ready
    state: str
    provider_code: str | None
    provider_name: str | None
    sender_id: str | None


def provider_status() -> ProviderStatus:
    settings = get_settings()
    code = (settings.sms_provider or "").strip().lower() or None
    info = KNOWN_PROVIDERS.get(code) if code else None
    adapter = _ADAPTERS.get(code) if code else None
    name = adapter.name if adapter else (info.name if info else None)
    sender = settings.sms_default_sender_id
    if not settings.sms_enabled:
        return ProviderStatus("disabled", code, name, sender)
    if code is None or (adapter is None and info is None):
        return ProviderStatus("not_configured", code, name, sender)
    if adapter is None:
        return ProviderStatus("coming_soon", code, name, sender)
    if not sender:
        return ProviderStatus("not_configured", code, name, sender)
    return ProviderStatus("ready", code, name, sender)


def active_provider() -> SmsProvider | None:
    """The adapter to send through, or None. Never a fallback provider."""
    status = provider_status()
    if status.state != "ready" or status.provider_code is None:
        return None
    return _ADAPTERS.get(status.provider_code)
