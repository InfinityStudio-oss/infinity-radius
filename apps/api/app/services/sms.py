"""Tenant SMS: preferences, templates, manual notices, event notifications
and the delivery log.

Each tenant sends through ITS OWN provider account (tenant_sms_gateways,
app/services/sms_gateways.py) — never another tenant's and never a
platform account. Nothing is sent unless ALL of these hold: the platform
kill switch SMS_ENABLED is on, the tenant has a default gateway that
passed an explicit test SMS (status active), the tenant has SMS enabled,
and — for automatic messages — the tenant switched that specific event
on. Every event starts OFF.

Retries: only failures that certainly produced no message (connection
refused, provider 5xx) are retried, at most _MAX_ATTEMPTS times in total.
A timeout is recorded as UNKNOWN and never retried, because the provider
may already have accepted it. Automatic events carry an idempotency key,
so the same event for the same source is never sent twice.

Privacy: the log stores a masked number and a keyed hash (for support
look-ups), never the full number or the message body.
"""

import asyncio
import hashlib
import hmac
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ConflictError, DomainValidationError, NotFoundError, RateLimitedError
from app.core.phone import normalize_tz_phone
from app.integrations.sms.base import NOT_SENT, SmsProviderAdapter, SmsStatus
from app.integrations.sms.registry import adapter_for, provider_info
from app.models.experience import SmsMessage, SmsSettings, SmsTemplate, TenantSmsGateway
from app.models.tenancy import Tenant
from app.schemas.sms import (
    SmsEventRead,
    SmsOverview,
    SmsProviderRead,
    SmsSendRequest,
    SmsSendResult,
    SmsSettingsRead,
    SmsSettingsUpdate,
    SmsTemplatePreview,
    SmsTemplateRead,
    SmsUsage,
)
from app.services.audit import write_audit_log
from app.services.sms_gateways import SmsGatewayService, apply_status, open_gateway_credentials
from app.services.sms_templates import (
    EAT,
    EVENTS,
    LANGUAGES,
    SAMPLE_VALUES,
    TemplateError,
    default_template,
    render,
    segments,
    validate_template,
)

logger = structlog.get_logger("services.sms")
_SENDER_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .\-]{1,10}$")
_MANUAL_EVENTS = ("network_notice", "support_update")
_MAX_ATTEMPTS = 3
_RETRY_DELAYS = (0.5, 1.5)
# Monkeypatched to a no-op in tests.
_sleep = asyncio.sleep


def mask_phone(phone: str) -> str:
    return f"{phone[:5]}****{phone[-3:]}" if len(phone) >= 9 else "****"


def hash_phone(phone: str) -> str:
    key = get_settings().secrets_encryption_key.encode("utf-8")
    return hmac.new(key, f"sms-recipient:{phone}".encode(), hashlib.sha256).hexdigest()


class SmsService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # --- settings ------------------------------------------------------

    async def _settings(self, tenant_id: UUID) -> SmsSettings | None:
        return (
            await self.db.execute(select(SmsSettings).where(SmsSettings.tenant_id == tenant_id))
        ).scalar_one_or_none()

    async def overview(self, *, tenant_id: UUID, can_manage: bool) -> SmsOverview:
        row = await self._settings(tenant_id)
        prefs: dict[str, Any] = dict(row.events) if row is not None else {}
        state, gateway = await self.sending_state(tenant_id)
        info = provider_info(gateway.provider) if gateway is not None else None
        return SmsOverview(
            provider=SmsProviderRead(
                state=state,
                provider_code=gateway.provider if gateway is not None else None,
                provider_name=info.name if info is not None else None,
                sender_id=gateway.sender_id if gateway is not None else None,
            ),
            settings=SmsSettingsRead(
                enabled=row.enabled if row is not None else False,
                requested_sender_id=row.requested_sender_id if row is not None else None,
                default_language=(row.default_language if row is not None else "sw"),
            ),
            events=[
                SmsEventRead(
                    code=e.code,
                    trigger=e.trigger,
                    recipient=e.recipient,
                    placeholders=list(e.placeholders),
                    enabled=bool(prefs.get(e.code, False)),
                )
                for e in EVENTS.values()
            ],
            usage=await self._usage(tenant_id),
            can_manage=can_manage,
        )

    async def _usage(self, tenant_id: UUID) -> SmsUsage:
        now = datetime.now(EAT)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        rows = (
            await self.db.execute(
                select(
                    SmsMessage.status,
                    func.count(),
                    func.coalesce(func.sum(SmsMessage.segments), 0),
                )
                .where(SmsMessage.tenant_id == tenant_id, SmsMessage.created_at >= month_start)
                .group_by(SmsMessage.status)
            )
        ).all()
        counts = {status: (int(n), int(s)) for status, n, s in rows}
        return SmsUsage(
            month_start=month_start,
            sent=counts.get("sent", (0, 0))[0],
            delivered=counts.get("delivered", (0, 0))[0],
            failed=counts.get("failed", (0, 0))[0] + counts.get("rejected", (0, 0))[0],
            not_sent=counts.get("not_sent", (0, 0))[0],
            segments=sum(
                s for status, (_, s) in counts.items() if status in ("sent", "delivered")
            ),
        )

    async def update_settings(
        self, *, tenant_id: UUID, actor_id: UUID, payload: SmsSettingsUpdate
    ) -> None:
        unknown = set(payload.events) - set(EVENTS)
        if unknown:
            raise DomainValidationError(f"Unknown message types: {', '.join(sorted(unknown))}")
        sender = (payload.requested_sender_id or "").strip() or None
        if sender is not None and not _SENDER_ID.match(sender):
            raise DomainValidationError(
                "Sender IDs are 3–11 letters, numbers, spaces, dots or dashes"
            )
        row = await self._settings(tenant_id)
        if row is None:
            row = SmsSettings(tenant_id=tenant_id)
            self.db.add(row)
        row.enabled = payload.enabled
        row.requested_sender_id = sender
        row.default_language = payload.default_language
        row.events = {code: bool(on) for code, on in payload.events.items()}
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="sms.settings_updated",
            target_type="sms_settings",
            target_id=row.id,
            metadata={
                "enabled": payload.enabled,
                "events_on": sorted(k for k, v in payload.events.items() if v),
            },
        )

    # --- templates -------------------------------------------------------

    async def _override(self, tenant_id: UUID, event: str, language: str) -> SmsTemplate | None:
        return (
            await self.db.execute(
                select(SmsTemplate).where(
                    SmsTemplate.tenant_id == tenant_id,
                    SmsTemplate.event == event,
                    SmsTemplate.language == language,
                )
            )
        ).scalar_one_or_none()

    async def templates(self, *, tenant_id: UUID) -> list[SmsTemplateRead]:
        overrides = {
            (t.event, t.language): t.body
            for t in (
                await self.db.execute(select(SmsTemplate).where(SmsTemplate.tenant_id == tenant_id))
            ).scalars()
        }
        out: list[SmsTemplateRead] = []
        for event in EVENTS.values():
            for language in LANGUAGES:
                body = overrides.get((event.code, language))
                text = body if body is not None else default_template(event.code, language)
                preview = render(text, SAMPLE_VALUES)
                out.append(
                    SmsTemplateRead(
                        event=event.code,
                        language=language,
                        body=text,
                        is_default=body is None,
                        placeholders=list(event.placeholders),
                        preview=preview,
                        segments=segments(preview),
                    )
                )
        return out

    async def save_template(
        self, *, tenant_id: UUID, actor_id: UUID, event: str, language: str, body: str
    ) -> None:
        if language not in LANGUAGES:
            raise DomainValidationError("Language must be en or sw")
        try:
            cleaned = validate_template(event, body)
        except TemplateError as exc:
            raise DomainValidationError(str(exc)) from exc
        row = await self._override(tenant_id, event, language)
        if row is None:
            self.db.add(
                SmsTemplate(tenant_id=tenant_id, event=event, language=language, body=cleaned)
            )
        else:
            row.body = cleaned
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="sms.template_saved",
            target_type="sms_template",
            metadata={"event": event, "language": language},
        )

    async def reset_template(
        self, *, tenant_id: UUID, actor_id: UUID, event: str, language: str
    ) -> None:
        row = await self._override(tenant_id, event, language)
        if row is not None:
            await self.db.delete(row)
            await self.db.flush()
            await write_audit_log(
                self.db,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="sms.template_reset",
                target_type="sms_template",
                metadata={"event": event, "language": language},
            )

    @staticmethod
    def preview(*, event: str, body: str) -> SmsTemplatePreview:
        try:
            cleaned = validate_template(event, body)
        except TemplateError as exc:
            raise DomainValidationError(str(exc)) from exc
        text = render(cleaned, SAMPLE_VALUES)
        return SmsTemplatePreview(preview=text, segments=segments(text))

    async def _template_for(self, tenant_id: UUID, event: str, language: str) -> str:
        row = await self._override(tenant_id, event, language)
        return row.body if row is not None else default_template(event, language)

    # --- sending ---------------------------------------------------------

    async def sending_state(self, tenant_id: UUID) -> tuple[str, TenantSmsGateway | None]:
        """disabled | not_configured | pending_test | ready, and the
        tenant's default gateway (if any)."""
        gateway = await SmsGatewayService(self.db).default_gateway(tenant_id=tenant_id)
        if not get_settings().sms_enabled:
            return "disabled", gateway
        if gateway is None:
            return "not_configured", None
        if gateway.status != "active" or adapter_for(gateway.provider) is None:
            return "pending_test", gateway
        return "ready", gateway

    async def send_through(
        self,
        gateway: TenantSmsGateway,
        adapter: SmsProviderAdapter,
        message: SmsMessage,
        *,
        to: str,
        body: str,
    ) -> None:
        """Sends one already-logged message through one gateway, retrying
        only certainly-unsent failures. Never raises for a provider
        problem — the outcome is recorded on the message instead."""
        if not get_settings().sms_enabled:
            message.status = NOT_SENT
            message.error_code = "sms_disabled"
            await self.db.flush()
            return
        try:
            credentials = open_gateway_credentials(gateway)
        except Exception:  # noqa: BLE001 — integrity/storage problems are recorded
            message.status = SmsStatus.FAILED.value
            message.error_code = "credentials_unreadable"
            await self.db.flush()
            return
        message.sender_id = gateway.sender_id
        attempt = 0
        while True:
            attempt += 1
            try:
                outcome = await adapter.send_sms(
                    credentials,
                    to=to,
                    body=body,
                    sender_id=gateway.sender_id,
                    reference=message.id.hex,
                    environment=gateway.environment,
                )
            except Exception as exc:  # noqa: BLE001 — an adapter bug must not break the caller
                logger.warning(
                    "sms.send_error", provider=gateway.provider, error=type(exc).__name__
                )
                message.status = SmsStatus.UNKNOWN.value
                message.error_code = "provider_error"
                break
            message.status = outcome.status.value
            message.provider_reference = outcome.provider_reference
            message.provider_status = (outcome.provider_status or "")[:80] or None
            message.error_code = outcome.error_code
            if not outcome.transient or attempt >= _MAX_ATTEMPTS:
                break
            await _sleep(_RETRY_DELAYS[min(attempt - 1, len(_RETRY_DELAYS) - 1)])
        message.attempts = attempt
        message.last_status_at = datetime.now(UTC)
        if message.status in (SmsStatus.SENT.value, SmsStatus.DELIVERED.value):
            message.sent_at = datetime.now(UTC)
        await self.db.flush()

    async def _deliver(
        self,
        *,
        tenant_id: UUID,
        event: str,
        language: str,
        phone: str,
        body: str,
        actor_id: UUID | None,
        idempotency_key: str | None = None,
    ) -> SmsMessage | None:
        """Logs, then sends through the tenant's default gateway (if it is
        ready). Returns None only when the idempotency key was already
        used — that message exists and is not sent again."""
        state, gateway = await self.sending_state(tenant_id)
        message = SmsMessage(
            tenant_id=tenant_id,
            event=event,
            language=language,
            recipient_masked=mask_phone(phone),
            recipient_hash=hash_phone(phone),
            provider=gateway.provider if gateway is not None else "none",
            gateway_id=gateway.id if gateway is not None else None,
            status=SmsStatus.QUEUED.value,
            segments=segments(body),
            created_by=actor_id,
            idempotency_key=idempotency_key,
        )
        try:
            async with self.db.begin_nested():
                self.db.add(message)
                await self.db.flush()
        except IntegrityError:
            return None
        adapter = adapter_for(gateway.provider) if gateway is not None else None
        if state != "ready" or gateway is None or adapter is None:
            message.status = NOT_SENT
            message.error_code = f"gateway_{state}"
            await self.db.flush()
            return message
        await self.send_through(gateway, adapter, message, to=phone, body=body)
        return message

    async def refresh_status(self, *, tenant_id: UUID, message_id: UUID) -> SmsMessage:
        message = (
            await self.db.execute(
                select(SmsMessage).where(
                    SmsMessage.id == message_id, SmsMessage.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if message is None:
            raise NotFoundError("Message not found")
        if message.gateway_id is None or not message.provider_reference:
            return message
        gateway = (
            await self.db.execute(
                select(TenantSmsGateway).where(
                    TenantSmsGateway.id == message.gateway_id,
                    TenantSmsGateway.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        adapter = adapter_for(gateway.provider) if gateway is not None else None
        if gateway is None or adapter is None:
            return message
        try:
            report = await adapter.get_delivery_status(
                open_gateway_credentials(gateway), provider_reference=message.provider_reference
            )
        except Exception:  # noqa: BLE001
            report = None
        if report is not None:
            apply_status(message, report.status, report.provider_status, report.done_at)
            await self.db.flush()
        return message

    async def send_manual(
        self, *, tenant_id: UUID, actor_id: UUID, payload: SmsSendRequest
    ) -> SmsSendResult:
        row = await self._settings(tenant_id)
        if row is None or not row.enabled:
            raise ConflictError("Turn on SMS for your account first")
        state, _ = await self.sending_state(tenant_id)
        if state != "ready":
            raise ConflictError(
                "SMS sending is not available yet: connect an SMS provider and send a "
                "successful test message first"
            )
        if not payload.consent_confirmed:
            raise DomainValidationError(
                "Confirm that these recipients agreed to receive SMS from your business"
            )
        try:
            message_text = validate_template("network_notice", payload.message)
        except TemplateError as exc:
            raise DomainValidationError(str(exc)) from exc
        if "{" in message_text or "}" in message_text:
            raise DomainValidationError("Messages cannot contain curly braces")

        phones: list[str] = []
        for raw in payload.recipients:
            try:
                phone = normalize_tz_phone(raw)
            except ValueError as exc:
                raise DomainValidationError(f"Invalid phone number: {raw}") from exc
            if phone not in phones:
                phones.append(phone)

        start_of_day = datetime.now(EAT).replace(hour=0, minute=0, second=0, microsecond=0)
        sent_today = (
            await self.db.execute(
                select(func.count())
                .select_from(SmsMessage)
                .where(
                    SmsMessage.tenant_id == tenant_id,
                    SmsMessage.event.in_(_MANUAL_EVENTS),
                    SmsMessage.created_at >= start_of_day,
                )
            )
        ).scalar_one()
        if sent_today + len(phones) > get_settings().sms_manual_daily_limit:
            midnight = start_of_day + timedelta(days=1)
            raise RateLimitedError(
                "Daily SMS limit reached. Try again tomorrow.",
                retry_after_seconds=int((midnight - datetime.now(EAT)).total_seconds()),
            )

        tenant = (await self.db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        template = await self._template_for(tenant_id, payload.event, payload.language)
        body = render(template, {"message": message_text, "business": tenant.name})

        results = [
            await self._deliver(
                tenant_id=tenant_id,
                event=payload.event,
                language=payload.language,
                phone=phone,
                body=body,
                actor_id=actor_id,
            )
            for phone in phones
        ]
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="sms.manual_sent",
            target_type="sms_message",
            metadata={"event": payload.event, "recipients": len(phones)},
        )
        delivered = [m for m in results if m is not None]
        return SmsSendResult(
            queued=len(delivered),
            sent=sum(1 for m in delivered if m.status in ("sent", "delivered")),
            failed=sum(1 for m in delivered if m.status in ("failed", "rejected", "unknown")),
        )

    async def notify(
        self,
        *,
        tenant_id: UUID,
        event: str,
        phone: str,
        values: dict[str, object],
        language: str | None = None,
        idempotency_key: str | None = None,
        explicit: bool = False,
    ) -> SmsMessage | None:
        """Event notification. Returns None (and logs nothing) when the
        tenant has SMS off or this event off — the default — or when this
        idempotency key was already used. `explicit` = staff ticked "send
        SMS" for this one action, so the per-event automatic switch is not
        required (SMS must still be on for the tenant)."""
        if event not in EVENTS or not get_settings().sms_enabled:
            return None
        row = await self._settings(tenant_id)
        if row is None or not row.enabled:
            return None
        if not explicit and not bool(row.events.get(event, False)):
            return None
        lang = language if language in LANGUAGES else row.default_language
        tenant = (await self.db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        template = await self._template_for(tenant_id, event, lang)
        body = render(template, {"business": tenant.name, **values})
        return await self._deliver(
            tenant_id=tenant_id,
            event=event,
            language=lang,
            phone=phone,
            body=body,
            actor_id=None,
            idempotency_key=f"{event}:{idempotency_key}" if idempotency_key else None,
        )

    async def messages(
        self, *, tenant_id: UUID, page: int, page_size: int, status: str | None, event: str | None
    ) -> tuple[list[SmsMessage], int]:
        stmt = select(SmsMessage).where(SmsMessage.tenant_id == tenant_id)
        if status:
            stmt = stmt.where(SmsMessage.status == status)
        if event:
            stmt = stmt.where(SmsMessage.event == event)
        total = (
            await self.db.execute(select(func.count()).select_from(stmt.subquery()))
        ).scalar_one()
        rows = (
            await self.db.execute(
                stmt.order_by(SmsMessage.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars()
        return list(rows), int(total)
