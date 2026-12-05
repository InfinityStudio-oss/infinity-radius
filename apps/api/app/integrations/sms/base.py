"""The contract every SMS provider adapter implements.

Adapters are stateless. A tenant's own provider credentials are opened by
app/services/sms_gateways.py only for the length of one call and passed in
as `SmsCredentials`, whose repr never shows a value, so an accidental log
line or traceback prints only the field names. Results carry a normalized
status, the provider's own status name, its message reference and a short
machine error code. They never carry the raw response body, which can echo
the recipient number or account details.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol


class SmsStatus(StrEnum):
    QUEUED = "queued"  # recorded here, not yet accepted by the provider
    SENT = "sent"  # accepted by the provider; delivery not yet confirmed
    DELIVERED = "delivered"  # the provider confirmed delivery to the handset
    FAILED = "failed"  # accepted or attempted, but not delivered
    REJECTED = "rejected"  # the provider refused it; it was never sent
    UNKNOWN = "unknown"  # the outcome cannot be known (e.g. timed out mid-request)


# Recorded locally when nothing was handed to any provider: SMS off, no
# connected gateway, or the gateway not yet tested.
NOT_SENT = "not_sent"


class SmsCredentials(Mapping[str, str]):
    """A read-only credential map that never reveals its values when
    printed, logged or included in an exception message."""

    __slots__ = ("_values",)

    def __init__(self, values: Mapping[str, str]) -> None:
        self._values = dict(values)

    def __getitem__(self, key: str) -> str:
        return self._values[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __repr__(self) -> str:
        return f"SmsCredentials(fields={sorted(self._values)})"

    __str__ = __repr__


@dataclass(frozen=True)
class SmsCredentialField:
    key: str
    secret: bool
    required: bool
    # Help text is translated in the web app by provider + key.


@dataclass(frozen=True)
class SendOutcome:
    status: SmsStatus
    provider_reference: str | None = None
    provider_status: str | None = None
    error_code: str | None = None
    # True only when the request certainly did NOT produce a message
    # (connection refused, provider 5xx before acceptance): safe to retry.
    transient: bool = False


@dataclass(frozen=True)
class DeliveryStatus:
    status: SmsStatus
    provider_status: str | None
    done_at: datetime | None = None


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    error_code: str | None = None


@dataclass(frozen=True)
class BalanceResult:
    available: bool
    display: str | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class HealthResult:
    ok: bool
    error_code: str | None = None


class SmsProviderAdapter(Protocol):
    code: str
    name: str
    credential_fields: tuple[SmsCredentialField, ...]
    # Whether the provider offers a mode that accepts a request without
    # delivering or charging it ("test" environment).
    supports_test_environment: bool
    # Whether the provider pushes delivery reports to a callback URL.
    supports_delivery_webhook: bool

    async def verify_configuration(
        self, credentials: SmsCredentials, *, environment: str
    ) -> VerifyResult:
        """Proves the credentials work WITHOUT sending a message."""
        ...

    async def send_sms(
        self,
        credentials: SmsCredentials,
        *,
        to: str,
        body: str,
        sender_id: str,
        reference: str,
        environment: str,
    ) -> SendOutcome: ...

    async def get_delivery_status(
        self, credentials: SmsCredentials, *, provider_reference: str
    ) -> DeliveryStatus | None: ...

    async def get_balance(self, credentials: SmsCredentials) -> BalanceResult: ...

    def normalize_status(self, raw: str | None, group: str | None = None) -> SmsStatus: ...

    async def health_check(self, credentials: SmsCredentials) -> HealthResult: ...
