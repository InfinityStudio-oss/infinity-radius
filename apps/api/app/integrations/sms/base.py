"""The contract every SMS provider adapter implements.

Credentials are read server-side from the environment by the adapter
itself and never pass through, or come back out of, the service layer.
A send result carries only a status, the provider's message reference
and a short machine error code — never the raw response body, which can
echo the recipient number or account details.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class SmsSendStatus(StrEnum):
    SENT = "sent"  # accepted by the provider; delivery not yet confirmed
    FAILED = "failed"


@dataclass(frozen=True)
class SmsSendResult:
    status: SmsSendStatus
    provider_reference: str | None = None
    error_code: str | None = None


class SmsProvider(Protocol):
    code: str
    name: str

    async def send(self, *, to: str, body: str, sender_id: str) -> SmsSendResult: ...
