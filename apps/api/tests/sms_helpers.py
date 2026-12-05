"""Shared SMS test fixtures: an in-memory provider adapter (never sends
anything) and `fake_sms`, which registers it, turns the platform switch
on and provides a throwaway credential-sealing key. Registered for every
test module through conftest.pytest_plugins."""

from collections.abc import Iterator

import pytest
from cryptography.fernet import Fernet

from app.core.config import get_settings
from app.integrations.sms.base import (
    BalanceResult,
    DeliveryStatus,
    HealthResult,
    SendOutcome,
    SmsCredentialField,
    SmsCredentials,
    SmsStatus,
    VerifyResult,
)
from app.integrations.sms.registry import register_adapter, unregister_adapter


class FakeSms:
    code = "fakesms"
    name = "Fake SMS"
    credential_fields = (SmsCredentialField("api_token", secret=True, required=True),)
    supports_test_environment = True
    supports_delivery_webhook = False

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []
        self.tokens: list[str] = []

    async def verify_configuration(
        self, credentials: SmsCredentials, *, environment: str
    ) -> VerifyResult:
        return VerifyResult(ok=credentials["api_token"] != "bad-token", error_code="auth_failed")

    async def send_sms(
        self,
        credentials: SmsCredentials,
        *,
        to: str,
        body: str,
        sender_id: str,
        reference: str,
        environment: str,
    ) -> SendOutcome:
        self.tokens.append(credentials["api_token"])
        self.sent.append({"to": to, "body": body, "sender_id": sender_id})
        return SendOutcome(SmsStatus.SENT, provider_reference=f"ref-{len(self.sent)}")

    async def get_delivery_status(
        self, credentials: SmsCredentials, *, provider_reference: str
    ) -> DeliveryStatus | None:
        return DeliveryStatus(SmsStatus.DELIVERED, "DELIVERED")

    async def get_balance(self, credentials: SmsCredentials) -> BalanceResult:
        return BalanceResult(available=True, display="1,000 TZS")

    def normalize_status(self, raw: str | None, group: str | None = None) -> SmsStatus:
        return SmsStatus.DELIVERED if raw == "DELIVERED" else SmsStatus.UNKNOWN

    async def health_check(self, credentials: SmsCredentials) -> HealthResult:
        return HealthResult(ok=True)


@pytest.fixture
def fake_sms(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeSms]:
    fake = FakeSms()
    register_adapter(fake)
    monkeypatch.setenv("SMS_ENABLED", "true")
    monkeypatch.setenv("PAYMENT_CREDENTIALS_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    yield fake
    unregister_adapter("fakesms")
    get_settings.cache_clear()
