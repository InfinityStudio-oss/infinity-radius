"""Tenant-owned SMS provider connections.

Flow: connect (validate fields, seal credentials, verify them WITHOUT
sending anything) -> status pending_test -> the tenant explicitly sends
one test SMS to a number they choose -> on acceptance the gateway becomes
active (and the default, if the tenant has none). Nothing is ever sent
automatically while connecting.

Credentials are sealed with the same audited Fernet scheme as BYO payment
gateways (app/payment_gateways/credentials.py), bound to this tenant,
this gateway and "sms:<provider>", so a payment ciphertext can never be
opened as an SMS credential or the other way round. They are write-only:
no response, log line, audit entry or Super Admin view carries them; only
masked hints ("••••1a2b") are returned.
"""

import hmac
import json
import re
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, DomainValidationError, NotFoundError
from app.core.phone import normalize_tz_phone
from app.integrations.sms.base import SmsCredentials, SmsProviderAdapter, SmsStatus
from app.integrations.sms.registry import (
    COMING_SOON,
    adapter_for,
    all_providers,
    provider_info,
)
from app.models.experience import SmsMessage, TenantSmsGateway
from app.payment_gateways.credentials import (
    CredentialIntegrityError,
    CredentialStorageNotConfiguredError,
    credential_storage_available,
    mask_value,
    open_credentials,
    seal_credentials,
)
from app.services.audit import write_audit_log

logger = structlog.get_logger("services.sms_gateways")

SENDER_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .\-]{2,10}$")
_MAX_GATEWAYS_PER_TENANT = 5
_CREDENTIAL_MAX = 512


def _binding(provider: str) -> str:
    return f"sms:{provider}"


def open_gateway_credentials(gateway: TenantSmsGateway) -> SmsCredentials:
    """Plaintext credentials for ONE provider call. Raises
    CredentialIntegrityError / CredentialStorageNotConfiguredError."""
    values = open_credentials(
        token=gateway.credentials_encrypted,
        tenant_id=gateway.tenant_id,
        gateway_id=gateway.id,
        provider=_binding(gateway.provider),
    )
    return SmsCredentials(values)


def _clean_credentials(adapter: SmsProviderAdapter, raw: dict[str, str]) -> dict[str, str]:
    allowed = {f.key: f for f in adapter.credential_fields}
    unknown = set(raw) - set(allowed)
    if unknown:
        raise DomainValidationError(f"Unknown credential fields: {', '.join(sorted(unknown))}")
    values: dict[str, str] = {}
    for key, field in allowed.items():
        value = (raw.get(key) or "").strip()
        if not value:
            if field.required:
                raise DomainValidationError(f"{key} is required")
            continue
        if len(value) > _CREDENTIAL_MAX or any(ch in value for ch in "\r\n\x00"):
            raise DomainValidationError(f"{key} is not valid")
        values[key] = value
    return values


def _hints(adapter: SmsProviderAdapter, values: dict[str, str]) -> dict[str, Any]:
    return {
        f.key: (mask_value(values[f.key]) if f.key in values else None)
        for f in adapter.credential_fields
    }


def _sender(raw: str) -> str:
    sender = raw.strip()
    if not SENDER_ID_PATTERN.match(sender):
        raise DomainValidationError(
            "Sender IDs are 3–11 letters, numbers, spaces, dots or dashes, "
            "registered with your SMS provider"
        )
    return sender


class SmsGatewayService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # --- catalog ------------------------------------------------------------

    @staticmethod
    def catalog() -> list[dict[str, Any]]:
        out = []
        for info in all_providers():
            adapter = adapter_for(info.code)
            out.append(
                {
                    "code": info.code,
                    "name": info.name,
                    "availability": info.availability,
                    "website": info.website,
                    "docs_url": info.docs_url,
                    "note": info.note,
                    "country": info.country,
                    "capabilities": list(info.capabilities),
                    "connectable": adapter is not None,
                    "supports_test_environment": bool(
                        adapter and adapter.supports_test_environment
                    ),
                    "supports_delivery_webhook": bool(
                        adapter and adapter.supports_delivery_webhook
                    ),
                    "credential_fields": [
                        {"key": f.key, "secret": f.secret, "required": f.required}
                        for f in (adapter.credential_fields if adapter else ())
                    ],
                }
            )
        return out

    # --- reads ----------------------------------------------------------------

    async def list(self, *, tenant_id: UUID) -> list[TenantSmsGateway]:
        rows = await self.db.execute(
            select(TenantSmsGateway)
            .where(TenantSmsGateway.tenant_id == tenant_id)
            .order_by(TenantSmsGateway.is_default.desc(), TenantSmsGateway.created_at)
        )
        return list(rows.scalars())

    async def get(self, *, tenant_id: UUID, gateway_id: UUID) -> TenantSmsGateway:
        row = (
            await self.db.execute(
                select(TenantSmsGateway).where(
                    TenantSmsGateway.id == gateway_id, TenantSmsGateway.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if row is None:
            # Same answer for "not yours" and "does not exist".
            raise NotFoundError("SMS gateway not found")
        return row

    async def default_gateway(self, *, tenant_id: UUID) -> TenantSmsGateway | None:
        return (
            await self.db.execute(
                select(TenantSmsGateway).where(
                    TenantSmsGateway.tenant_id == tenant_id,
                    TenantSmsGateway.is_default.is_(True),
                )
            )
        ).scalar_one_or_none()

    # --- connect / replace ----------------------------------------------------

    async def connect(
        self,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        provider: str,
        display_name: str | None,
        sender_id: str,
        environment: str,
        credentials: dict[str, str],
    ) -> TenantSmsGateway:
        info = provider_info(provider)
        if info is None:
            raise DomainValidationError("Unknown SMS provider")
        adapter = adapter_for(provider)
        if adapter is None or info.availability == COMING_SOON:
            raise ConflictError(f"{info.name} is coming soon and cannot be connected yet")
        if environment not in ("live", "test"):
            raise DomainValidationError("Environment must be live or test")
        if environment == "test" and not adapter.supports_test_environment:
            raise DomainValidationError(f"{info.name} has no test mode")
        if not credential_storage_available():
            raise ConflictError(
                "Secure credential storage is not configured on this deployment yet"
            )
        count = (
            await self.db.execute(
                select(func.count())
                .select_from(TenantSmsGateway)
                .where(TenantSmsGateway.tenant_id == tenant_id)
            )
        ).scalar_one()
        if count >= _MAX_GATEWAYS_PER_TENANT:
            raise ConflictError("Too many SMS gateways: disconnect one first")

        values = _clean_credentials(adapter, credentials)
        sender = _sender(sender_id)
        gateway_id = uuid4()
        row = TenantSmsGateway(
            id=gateway_id,
            tenant_id=tenant_id,
            provider=provider,
            display_name=(display_name or "").strip()[:60] or info.name,
            sender_id=sender,
            environment=environment,
            status="pending_test",
            is_default=False,
            credentials_encrypted=seal_credentials(
                tenant_id=tenant_id,
                gateway_id=gateway_id,
                provider=_binding(provider),
                values=values,
            ),
            credential_hints=_hints(adapter, values),
            credentials_updated_at=datetime.now(UTC),
            created_by=actor_id,
        )
        self.db.add(row)
        await self.db.flush()
        await self._verify(row, adapter)
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="sms.gateway_connected",
            target_type="tenant_sms_gateway",
            target_id=row.id,
            metadata={
                "provider": provider,
                "environment": environment,
                "verified": row.last_verified_at is not None,
            },
        )
        return row

    async def replace_credentials(
        self,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        gateway_id: UUID,
        credentials: dict[str, str],
        sender_id: str | None,
    ) -> TenantSmsGateway:
        row = await self.get(tenant_id=tenant_id, gateway_id=gateway_id)
        adapter = adapter_for(row.provider)
        if adapter is None:
            raise ConflictError("This provider is no longer connectable")
        if not credential_storage_available():
            raise ConflictError(
                "Secure credential storage is not configured on this deployment yet"
            )
        # Fields left blank keep their stored value, so a tenant can add a
        # webhook secret without re-typing the API key.
        try:
            current = dict(open_gateway_credentials(row))
        except (CredentialIntegrityError, CredentialStorageNotConfiguredError):
            current = {}
        provided = {k: v for k, v in credentials.items() if (v or "").strip()}
        merged = {
            k: v for k, v in current.items() if k in {f.key for f in adapter.credential_fields}
        }
        merged.update(provided)
        values = _clean_credentials(adapter, merged)
        required = {f.key for f in adapter.credential_fields if f.required}
        new_sender = _sender(sender_id) if sender_id is not None else row.sender_id
        changed = sorted(k for k in values if values.get(k) != current.get(k))
        # A new sending credential or sender must be proven again before
        # anything is sent; an added webhook secret changes neither.
        must_retest = bool(required & set(changed)) or new_sender != row.sender_id
        row.credentials_encrypted = seal_credentials(
            tenant_id=tenant_id, gateway_id=row.id, provider=_binding(row.provider), values=values
        )
        row.credential_hints = _hints(adapter, values)
        row.credentials_updated_at = datetime.now(UTC)
        sender_changed = new_sender != row.sender_id
        row.sender_id = new_sender
        if must_retest:
            row.status = "pending_test"
            row.last_verified_at = None
            row.last_error = None
            await self.db.flush()
            await self._verify(row, adapter)
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="sms.gateway_credentials_replaced",
            target_type="tenant_sms_gateway",
            target_id=row.id,
            # Field names only, never values.
            metadata={"provider": row.provider, "fields": changed},
        )
        if sender_changed:
            await self._audit_sender(row, actor_id)
        return row

    async def change_sender(
        self, *, tenant_id: UUID, actor_id: UUID, gateway_id: UUID, sender_id: str
    ) -> TenantSmsGateway:
        row = await self.get(tenant_id=tenant_id, gateway_id=gateway_id)
        adapter = adapter_for(row.provider)
        if adapter is None:
            raise ConflictError("This provider is no longer connectable")
        sender = _sender(sender_id)
        if sender == row.sender_id:
            return row
        row.sender_id = sender
        # A different sender must be proven by a new test SMS.
        row.status = "pending_test"
        row.last_verified_at = None
        row.last_error = None
        await self.db.flush()
        await self._verify(row, adapter)
        await self._audit_sender(row, actor_id)
        return row

    async def _audit_sender(self, row: TenantSmsGateway, actor_id: UUID) -> None:
        await write_audit_log(
            self.db,
            tenant_id=row.tenant_id,
            actor_id=actor_id,
            action="sms.gateway_sender_changed",
            target_type="tenant_sms_gateway",
            target_id=row.id,
            metadata={"provider": row.provider, "sender_id": row.sender_id},
        )

    async def reverify(
        self, *, tenant_id: UUID, actor_id: UUID, gateway_id: UUID
    ) -> TenantSmsGateway:
        """Checks the stored credentials again WITHOUT sending anything. A
        gateway that already passed its test SMS stays active when the
        check passes; one that fails is marked failed."""
        row = await self.get(tenant_id=tenant_id, gateway_id=gateway_id)
        adapter = adapter_for(row.provider)
        if adapter is None:
            raise ConflictError("This provider is no longer connectable")
        previous = row.status
        await self._verify(row, adapter)
        if row.last_error is None and previous == "failed":
            row.status = "pending_test" if row.last_test_at is None else "active"
            await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="sms.gateway_verified",
            target_type="tenant_sms_gateway",
            target_id=row.id,
            metadata={"provider": row.provider, "ok": row.last_error is None},
        )
        return row

    async def _verify(self, row: TenantSmsGateway, adapter: SmsProviderAdapter) -> None:
        try:
            credentials = open_gateway_credentials(row)
            result = await adapter.verify_configuration(credentials, environment=row.environment)
            sender_error: str | None = None
            check_sender = getattr(adapter, "verify_sender_id", None)
            if result.ok and check_sender is not None:
                sender_error = await check_sender(credentials, row.sender_id)
        except Exception as exc:  # noqa: BLE001 — recorded, never raised to the tenant raw
            logger.warning(
                "sms_gateways.verify_error", provider=row.provider, error=type(exc).__name__
            )
            row.status = "failed"
            row.last_error = "verification_error"
        else:
            if result.ok and sender_error is None:
                row.last_verified_at = datetime.now(UTC)
                row.last_error = None
            else:
                row.status = "failed"
                row.last_error = sender_error or result.error_code or "verification_failed"
        await self.db.flush()

    # --- explicit test SMS ----------------------------------------------------

    async def send_test(
        self,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        gateway_id: UUID,
        phone: str,
        language: str = "en",
    ) -> SmsMessage:
        # Late import: SmsService depends on this module.
        from app.services.sms import SmsService, hash_phone, mask_phone

        row = await self.get(tenant_id=tenant_id, gateway_id=gateway_id)
        adapter = adapter_for(row.provider)
        if adapter is None:
            raise ConflictError("This provider is no longer connectable")
        try:
            to = normalize_tz_phone(phone)
        except ValueError as exc:
            raise DomainValidationError("Enter a valid Tanzanian phone number") from exc
        lang = language if language in ("en", "sw") else "en"
        body = build_test_message(adapter.name, lang)

        message = SmsMessage(
            tenant_id=tenant_id,
            event="test_message",
            language=lang,
            recipient_masked=mask_phone(to),
            recipient_hash=hash_phone(to),
            provider=row.provider,
            gateway_id=row.id,
            status=SmsStatus.QUEUED.value,
            segments=1,
            created_by=actor_id,
        )
        self.db.add(message)
        await self.db.flush()
        await SmsService(self.db).send_through(row, adapter, message, to=to, body=body)

        row.last_test_at = datetime.now(UTC)
        accepted = message.status in (SmsStatus.SENT.value, SmsStatus.DELIVERED.value)
        if accepted:
            row.status = "active"
            row.last_error = None
            row.last_verified_at = row.last_verified_at or datetime.now(UTC)
            if await self.default_gateway(tenant_id=tenant_id) is None:
                row.is_default = True
        else:
            if row.status != "disabled":
                row.status = "failed"
            row.last_error = message.error_code or message.status
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="sms.gateway_test_sent",
            target_type="tenant_sms_gateway",
            target_id=row.id,
            metadata={
                "provider": row.provider,
                "result": message.status,
                "recipient": message.recipient_masked,
            },
        )
        return message

    # --- default / disable / disconnect ---------------------------------------

    async def set_default(
        self, *, tenant_id: UUID, actor_id: UUID, gateway_id: UUID
    ) -> TenantSmsGateway:
        row = await self.get(tenant_id=tenant_id, gateway_id=gateway_id)
        if row.status != "active":
            raise ConflictError("Send a successful test SMS before making this the default")
        await self.db.execute(
            update(TenantSmsGateway)
            .where(TenantSmsGateway.tenant_id == tenant_id, TenantSmsGateway.id != row.id)
            .values(is_default=False)
        )
        await self.db.flush()
        row.is_default = True
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="sms.gateway_default_set",
            target_type="tenant_sms_gateway",
            target_id=row.id,
            metadata={"provider": row.provider},
        )
        return row

    async def disable(
        self, *, tenant_id: UUID, actor_id: UUID, gateway_id: UUID
    ) -> TenantSmsGateway:
        row = await self.get(tenant_id=tenant_id, gateway_id=gateway_id)
        row.status = "disabled"
        row.is_default = False
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="sms.gateway_disabled",
            target_type="tenant_sms_gateway",
            target_id=row.id,
            metadata={"provider": row.provider},
        )
        return row

    async def disconnect(self, *, tenant_id: UUID, actor_id: UUID, gateway_id: UUID) -> None:
        row = await self.get(tenant_id=tenant_id, gateway_id=gateway_id)
        provider = row.provider
        await self.db.delete(row)
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="sms.gateway_disconnected",
            target_type="tenant_sms_gateway",
            target_id=gateway_id,
            metadata={"provider": provider},
        )

    async def balance(self, *, tenant_id: UUID, gateway_id: UUID) -> dict[str, Any]:
        row = await self.get(tenant_id=tenant_id, gateway_id=gateway_id)
        adapter = adapter_for(row.provider)
        if adapter is None:
            return {"available": False, "display": None, "error_code": "not_connectable"}
        try:
            result = await adapter.get_balance(open_gateway_credentials(row))
        except (CredentialIntegrityError, CredentialStorageNotConfiguredError):
            return {"available": False, "display": None, "error_code": "credentials_unreadable"}
        return {
            "available": result.available,
            "display": result.display,
            "error_code": result.error_code,
        }

    # --- delivery callbacks -----------------------------------------------------

    async def apply_callback(
        self, *, gateway_id: UUID, token: str | None, provider_reference: str, raw_status: str
    ) -> bool:
        """Applies a provider delivery callback. Returns False (caller
        answers 401) unless the gateway has a callback token and the
        callback carries exactly it."""
        row = (
            await self.db.execute(select(TenantSmsGateway).where(TenantSmsGateway.id == gateway_id))
        ).scalar_one_or_none()
        if row is None or not token:
            return False
        adapter = adapter_for(row.provider)
        if adapter is None or not adapter.supports_delivery_webhook:
            return False
        try:
            expected = open_gateway_credentials(row).get("callback_token")
        except (CredentialIntegrityError, CredentialStorageNotConfiguredError):
            return False
        if not expected or not hmac.compare_digest(expected.encode(), token.encode()):
            return False
        message = (
            await self.db.execute(
                select(SmsMessage).where(
                    SmsMessage.tenant_id == row.tenant_id,
                    SmsMessage.gateway_id == row.id,
                    SmsMessage.provider_reference == provider_reference,
                )
            )
        ).scalar_one_or_none()
        if message is not None:
            apply_status(message, adapter.normalize_status(raw_status), raw_status)
            await self.db.flush()
        return True


    async def apply_signed_callback(
        self, *, provider: str, gateway_id: UUID, body: bytes, signature: str | None
    ) -> bool:
        """Applies a delivery webhook signed with the gateway's own webhook
        secret (SwalaSMS: HMAC-SHA256 of the exact body). Returns False
        (caller answers 401) unless the signature is valid. Idempotent: a
        repeated event leaves the message exactly as the first one did."""
        from app.integrations.sms.swalasms import parse_webhook

        row = (
            await self.db.execute(
                select(TenantSmsGateway).where(
                    TenantSmsGateway.id == gateway_id, TenantSmsGateway.provider == provider
                )
            )
        ).scalar_one_or_none()
        if row is None or not signature:
            return False
        adapter = adapter_for(row.provider)
        verify = getattr(adapter, "verify_signature", None)
        if adapter is None or verify is None:
            return False
        try:
            credentials = open_gateway_credentials(row)
        except (CredentialIntegrityError, CredentialStorageNotConfiguredError):
            return False
        if not verify(credentials, body, signature):
            return False
        try:
            payload = json.loads(body)
        except ValueError:
            return True  # authentic but unreadable: acknowledge, change nothing
        parsed = parse_webhook(payload)
        if parsed is None:
            return True  # e.g. wallet.topup.* events: not ours to act on
        provider_reference, raw_status, done_at = parsed
        message = (
            await self.db.execute(
                select(SmsMessage).where(
                    SmsMessage.tenant_id == row.tenant_id,
                    SmsMessage.gateway_id == row.id,
                    SmsMessage.provider_reference == provider_reference,
                )
            )
        ).scalar_one_or_none()
        if message is not None:
            apply_status(message, adapter.normalize_status(raw_status), raw_status, done_at)
            await self.db.flush()
        return True


TEST_MESSAGES = {
    "en": "Infinity Billing SMS test. Your {provider} integration is working.",
    "sw": "Jaribio la SMS la Infinity Billing. Muunganisho wa {provider} unafanya kazi.",
}


def build_test_message(provider_name: str, language: str) -> str:
    return TEST_MESSAGES.get(language, TEST_MESSAGES["en"]).format(provider=provider_name)


# A later report must never move a message backwards (e.g. a late "sent"
# arriving after "delivered").
_FINAL = {SmsStatus.DELIVERED.value, SmsStatus.FAILED.value, SmsStatus.REJECTED.value}


class StatusTarget(Protocol):
    """Anything with a delivery status: a tenant SmsMessage or a platform
    notification (app/models/platform_sms.py)."""

    status: str
    provider_status: str | None
    last_status_at: datetime | None
    delivered_at: datetime | None


def apply_status(
    message: StatusTarget,
    status: SmsStatus,
    provider_status: str | None,
    at: datetime | None = None,
) -> None:
    if message.status in _FINAL and status.value not in _FINAL:
        return
    # Delivered is terminal, and a repeated report changes nothing.
    if message.status == SmsStatus.DELIVERED.value or (
        message.status == status.value and message.provider_status == (provider_status or None)
    ):
        return
    now = at or datetime.now(UTC)
    message.status = status.value
    message.provider_status = (provider_status or "")[:80] or message.provider_status
    message.last_status_at = now
    if status is SmsStatus.DELIVERED and message.delivered_at is None:
        message.delivered_at = now
