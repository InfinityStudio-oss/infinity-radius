"""Platform SMS notifications: Infinity Billing's own SMS account alerting
Platform Admins (new sign-up, withdrawal awaiting approval) and telling a
tenant about its own account and withdrawals.

Flow (transactional outbox):

  business workflow (sign-up / approval / withdrawal transition)
    -> emit_*() writes one platform_sms_notifications row per recipient
       INSIDE the business transaction, in a savepoint, with a UNIQUE
       dedupe_key. Any problem here is swallowed: a notification can never
       fail or roll back the business change.
    -> after COMMIT the row id is handed to Celery (deliver_platform_sms);
       a beat sweep picks up anything whose hand-off was lost.
    -> deliver() sends through the platform's SwalaSMS account and records
       the outcome. Only transient failures are retried, with bounded
       exponential backoff, and every retry reuses the same provider
       Idempotency-Key, so a worker retry can never send twice.

Nothing is sent unless ALL hold: SMS_ENABLED (platform kill switch), the
Platform SMS Alerts master switch, the event's own switch, and a platform
sender that passed an explicit test SMS. Admin alerts go only to
SUPER_ADMIN profiles a Super Admin chose as recipients, re-checked at send
time. Phone numbers are read from the recipient's profile at send time
and never stored in full here; message bodies are never stored.
"""

import json
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import structlog
from sqlalchemy import event as sa_event
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, DomainValidationError, NotFoundError
from app.core.phone import normalize_tz_phone
from app.core.roles import Role
from app.integrations.sms.base import NOT_SENT, SmsCredentials, SmsStatus
from app.integrations.sms.registry import adapter_for, provider_info
from app.models.platform_sms import PlatformSmsNotification, PlatformSmsSettings
from app.models.tenancy import Profile, ProfileRole, Tenant
from app.models.tenancy import Role as RoleModel
from app.payment_gateways.credentials import (
    CredentialIntegrityError,
    CredentialStorageNotConfiguredError,
    credential_storage_available,
    mask_value,
    open_credentials,
    seal_credentials,
)
from app.services.audit import write_audit_log
from app.services.platform_sms_templates import (
    ADMIN,
    ADMIN_EVENTS,
    EVENT_DEFAULTS,
    PLATFORM_EVENTS,
    SAMPLE_VALUES,
    SUBSCRIPTION_TRIAL_STARTED,
    TENANT,
    TENANT_APPROVED_WELCOME,
    TENANT_SIGNUP_ADMIN_ALERT,
    WITHDRAWAL_APPROVAL_ADMIN_ALERT,
    WITHDRAWAL_APPROVED,
    WITHDRAWAL_COMPLETED,
    WITHDRAWAL_FAILED,
    WITHDRAWAL_REJECTED,
    platform_default_template,
)
from app.services.sms_gateways import SENDER_ID_PATTERN, apply_status, build_test_message
from app.services.sms_templates import (
    LANGUAGES,
    TemplateError,
    format_amount,
    render,
    segments,
    validate_template,
)

logger = structlog.get_logger("services.platform_sms")

# The sealed credential blob is bound to this pseudo-tenant, the settings
# row and "sms-platform:<provider>", so neither a tenant SMS ciphertext nor
# a payment one can ever be opened as the platform's, or the other way round.
PLATFORM_BINDING_TENANT = UUID(int=0)
SUPPORTED_PROVIDERS = ("swalasms",)
TEST_EVENT = "platform_test"

QUEUED = SmsStatus.QUEUED.value
_RESENDABLE = {SmsStatus.FAILED.value, SmsStatus.REJECTED.value, NOT_SENT}
# Total automatic attempts per send generation (first try + retries), and
# the wait before each retry: 1, 4, 15 minutes.
MAX_ATTEMPTS = 4
_BACKOFF = (timedelta(minutes=1), timedelta(minutes=4), timedelta(minutes=15))
_CREDENTIAL_MAX = 512
_PENDING_KEY = "platform_sms_pending"


def _binding(provider: str) -> str:
    return f"sms-platform:{provider}"


def mask_admin_phone(phone: str | None) -> str | None:
    """255712345101 -> "+255 7** *** 101"."""
    if not phone or len(phone) != 12:
        return None
    return f"+{phone[:3]} {phone[3]}** *** {phone[-3:]}"


def withdrawal_reference(withdrawal_id: UUID) -> str:
    return f"WD-{withdrawal_id.hex[:8].upper()}"


def _login_host() -> str:
    url = get_settings().app_url
    return url.split("://", 1)[-1].rstrip("/")


def valid_phone(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        return normalize_tz_phone(raw)
    except ValueError:
        return None


def _lang(value: str | None, fallback: str = "en") -> str:
    return value if value in LANGUAGES else (fallback if fallback in LANGUAGES else "en")


# --- after-commit hand-off ------------------------------------------------------


def _celery_enqueue(notification_id: UUID) -> None:
    from app.tasks.platform_sms import deliver_platform_sms

    deliver_platform_sms.apply_async(args=[str(notification_id)], retry=False)


# Replaced in tests. A failure here only delays delivery to the next sweep.
enqueue = _celery_enqueue


def _remember(db: AsyncSession, notification_id: UUID) -> None:
    # An insertion-ordered set (dict keys): SMS queued in one transaction are
    # handed off in the order they were written, so an "approved" notice is
    # never dispatched after the "could not be completed" that followed it.
    db.sync_session.info.setdefault(_PENDING_KEY, {})[notification_id] = None


@sa_event.listens_for(Session, "after_commit")
def _dispatch_after_commit(session: Session) -> None:
    # SQLAlchemy also fires after_commit when a SAVEPOINT is released; hand
    # off only when the outermost transaction (the business change) commits.
    if session.get_nested_transaction() is not None:
        return
    ids = session.info.pop(_PENDING_KEY, None)
    for notification_id in ids or ():
        try:
            enqueue(notification_id)
        except Exception:  # noqa: BLE001 — the beat sweep delivers it instead
            logger.warning("platform_sms.enqueue_failed", notification_id=str(notification_id))


@sa_event.listens_for(Session, "after_rollback")
def _forget_after_rollback(session: Session) -> None:
    # A rolled-back savepoint is not the business transaction rolling back.
    if session.get_nested_transaction() is not None:
        return
    session.info.pop(_PENDING_KEY, None)


# --- service -------------------------------------------------------------------


@dataclass(frozen=True)
class Recipient:
    profile_id: UUID
    language: str


class PlatformSmsService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # --- settings --------------------------------------------------------

    async def settings_row(self, *, create: bool = False) -> PlatformSmsSettings | None:
        row = (await self.db.execute(select(PlatformSmsSettings).limit(1))).scalar_one_or_none()
        if row is None and create:
            row = PlatformSmsSettings(
                provider="swalasms", events={}, recipients={}, templates={}, credential_hints={}
            )
            self.db.add(row)
            await self.db.flush()
        return row

    @staticmethod
    def event_enabled(row: PlatformSmsSettings | None, event: str) -> bool:
        if row is None:
            return EVENT_DEFAULTS.get(event, False)
        value = (row.events or {}).get(event)
        return EVENT_DEFAULTS.get(event, False) if value is None else bool(value)

    async def super_admins(self) -> list[Profile]:
        rows = (
            await self.db.execute(
                select(Profile)
                .join(ProfileRole, ProfileRole.profile_id == Profile.id)
                .join(RoleModel, RoleModel.id == ProfileRole.role_id)
                # Only a disabled profile is excluded: Super Admins created by
                # scripts.assign_super_admin keep status "invited" for life,
                # and authentication does not use this field either.
                .where(RoleModel.code == Role.SUPER_ADMIN.value, Profile.status != "disabled")
                .order_by(Profile.created_at.asc())
            )
        ).scalars()
        unique: dict[UUID, Profile] = {}
        for p in rows:
            unique.setdefault(p.id, p)
        return list(unique.values())

    async def _is_super_admin(self, profile_id: UUID) -> bool:
        found = (
            await self.db.execute(
                select(ProfileRole.profile_id)
                .join(RoleModel, RoleModel.id == ProfileRole.role_id)
                .join(Profile, Profile.id == ProfileRole.profile_id)
                .where(
                    ProfileRole.profile_id == profile_id,
                    RoleModel.code == Role.SUPER_ADMIN.value,
                    Profile.status != "disabled",
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        return found is not None

    async def update_settings(
        self,
        *,
        actor_id: UUID,
        enabled: bool,
        default_language: str,
        events: dict[str, bool],
        recipients: dict[str, list[UUID]],
    ) -> PlatformSmsSettings:
        unknown = (set(events) | set(recipients)) - set(PLATFORM_EVENTS)
        if unknown:
            raise DomainValidationError(f"Unknown notification types: {', '.join(sorted(unknown))}")
        if set(recipients) - set(ADMIN_EVENTS):
            raise DomainValidationError("Recipients can only be chosen for Platform Admin alerts")
        if default_language not in LANGUAGES:
            raise DomainValidationError("Language must be en or sw")
        eligible = {p.id for p in await self.super_admins() if valid_phone(p.phone) is not None}
        cleaned: dict[str, list[str]] = {}
        for event, ids in recipients.items():
            chosen: list[str] = []
            for pid in ids:
                if pid not in eligible:
                    raise DomainValidationError(
                        "Recipients must be Platform Admins with a valid Tanzanian mobile number"
                    )
                if str(pid) not in chosen:
                    chosen.append(str(pid))
            if len(chosen) > 10:
                raise DomainValidationError("At most 10 recipients per alert")
            cleaned[event] = chosen
        row = await self.settings_row(create=True)
        assert row is not None
        row.enabled = enabled
        row.default_language = default_language
        row.events = {code: bool(on) for code, on in events.items()}
        row.recipients = cleaned
        row.updated_by = actor_id
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=None,
            actor_id=actor_id,
            action="platform_sms.settings_updated",
            target_type="platform_sms_settings",
            target_id=row.id,
            metadata={
                "enabled": enabled,
                "events_on": sorted(c for c in PLATFORM_EVENTS if self.event_enabled(row, c)),
                "recipient_counts": {e: len(v) for e, v in cleaned.items()},
            },
        )
        return row

    async def set_own_phone(self, *, actor_id: UUID, phone: str) -> str:
        try:
            normalized = normalize_tz_phone(phone)
        except ValueError as exc:
            raise DomainValidationError("Enter a valid Tanzanian mobile number") from exc
        profile = await self.db.get(Profile, actor_id)
        if profile is None:
            raise NotFoundError("Profile not found")
        profile.phone = normalized
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=None,
            actor_id=actor_id,
            action="platform_sms.admin_phone_updated",
            target_type="profile",
            target_id=actor_id,
            metadata={"phone": mask_admin_phone(normalized)},
        )
        return normalized

    # --- sender (provider account) -------------------------------------------

    def _open(self, row: PlatformSmsSettings) -> SmsCredentials:
        if not row.credentials_encrypted:
            raise CredentialIntegrityError("No platform SMS credentials stored")
        return SmsCredentials(
            open_credentials(
                token=row.credentials_encrypted,
                tenant_id=PLATFORM_BINDING_TENANT,
                gateway_id=row.id,
                provider=_binding(row.provider),
            )
        )

    async def connect(
        self,
        *,
        actor_id: UUID,
        provider: str,
        sender_id: str,
        environment: str,
        api_key: str | None,
        webhook_secret: str | None,
    ) -> PlatformSmsSettings:
        """Stores (or replaces) the platform sender. Blank secret fields
        keep their stored value. Verifies the key and the sender ID WITHOUT
        sending anything; the sender becomes active only after an explicit
        test SMS."""
        if provider not in SUPPORTED_PROVIDERS:
            raise DomainValidationError("Only SwalaSMS is supported for platform notifications")
        adapter = adapter_for(provider)
        if adapter is None:
            raise ConflictError("This SMS provider is not available")
        if environment not in ("live", "test"):
            raise DomainValidationError("Environment must be live or test")
        sender = sender_id.strip()
        if not SENDER_ID_PATTERN.match(sender):
            raise DomainValidationError(
                "Sender IDs are 3–11 letters, numbers, spaces, dots or dashes, "
                "approved on the SwalaSMS account"
            )
        if not credential_storage_available():
            raise ConflictError("Secure credential storage is not configured on this deployment")
        row = await self.settings_row(create=True)
        assert row is not None
        current: dict[str, str] = {}
        if row.credentials_encrypted and row.provider == provider:
            try:
                current = dict(self._open(row))
            except (CredentialIntegrityError, CredentialStorageNotConfiguredError):
                current = {}
        values = dict(current)
        for key, raw in (("api_key", api_key), ("webhook_secret", webhook_secret)):
            value = (raw or "").strip()
            if value:
                if len(value) > _CREDENTIAL_MAX or any(ch in value for ch in "\r\n\x00"):
                    raise DomainValidationError(f"{key} is not valid")
                values[key] = value
        if not values.get("api_key"):
            raise DomainValidationError("api_key is required")
        changed = sorted(k for k in values if values.get(k) != current.get(k))
        must_retest = (
            "api_key" in changed
            or sender != row.sender_id
            or environment != row.environment
            or provider != row.provider
            or row.gateway_status in ("not_configured", "failed")
        )
        row.provider = provider
        row.environment = environment
        row.sender_id = sender
        row.credentials_encrypted = seal_credentials(
            tenant_id=PLATFORM_BINDING_TENANT,
            gateway_id=row.id,
            provider=_binding(provider),
            values=values,
        )
        row.credential_hints = {
            f.key: (mask_value(values[f.key]) if f.key in values else None)
            for f in adapter.credential_fields
        }
        row.credentials_updated_at = datetime.now(UTC)
        row.updated_by = actor_id
        if must_retest:
            row.gateway_status = "pending_test"
            row.last_verified_at = None
            row.last_error = None
            await self._verify(row)
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=None,
            actor_id=actor_id,
            action="platform_sms.sender_configured",
            target_type="platform_sms_settings",
            target_id=row.id,
            # Field names only, never values.
            metadata={
                "provider": provider,
                "sender_id": sender,
                "environment": environment,
                "fields": changed,
                "status": row.gateway_status,
            },
        )
        return row

    async def _verify(self, row: PlatformSmsSettings) -> None:
        adapter = adapter_for(row.provider)
        if adapter is None or not row.sender_id:
            row.gateway_status = "failed"
            row.last_error = "not_connectable"
            return
        try:
            credentials = self._open(row)
            result = await adapter.verify_configuration(credentials, environment=row.environment)
            sender_error: str | None = None
            check_sender = getattr(adapter, "verify_sender_id", None)
            if result.ok and check_sender is not None:
                sender_error = await check_sender(credentials, row.sender_id)
        except Exception as exc:  # noqa: BLE001 — recorded as a code, never raised raw
            logger.warning("platform_sms.verify_error", error=type(exc).__name__)
            row.gateway_status = "failed"
            row.last_error = "verification_error"
            return
        if result.ok and sender_error is None:
            row.last_verified_at = datetime.now(UTC)
            row.last_error = None
        else:
            row.gateway_status = "failed"
            row.last_error = sender_error or result.error_code or "verification_failed"

    async def send_test(
        self, *, actor_id: UUID, phone: str | None, language: str = "en"
    ) -> PlatformSmsNotification:
        """One explicit test SMS through the platform sender, by default to
        the acting Super Admin's own number. Success activates the sender."""
        row = await self.settings_row()
        if row is None or not row.credentials_encrypted or not row.sender_id:
            raise ConflictError("Connect the platform SMS sender first")
        if not get_settings().sms_enabled:
            raise ConflictError("SMS is switched off on this deployment (SMS_ENABLED)")
        adapter = adapter_for(row.provider)
        if adapter is None:
            raise ConflictError("This SMS provider is not available")
        target = phone
        if not target:
            me = await self.db.get(Profile, actor_id)
            target = me.phone if me is not None else None
        to = valid_phone(target)
        if to is None:
            raise DomainValidationError("Enter a valid Tanzanian mobile number")
        lang = _lang(language)
        body = build_test_message(adapter.name, lang)
        note = PlatformSmsNotification(
            event=TEST_EVENT,
            dedupe_key=f"{TEST_EVENT}:{uuid4().hex}",
            audience=ADMIN,
            recipient_profile_id=actor_id,
            tenant_id=None,
            subject_type="platform_sms_settings",
            subject_id=row.id,
            language=lang,
            values={},
            status=QUEUED,
            segments=segments(body),
        )
        self.db.add(note)
        await self.db.flush()
        await self._send(row, note, to=to, body=body, allow_retry=False)
        row.last_test_at = datetime.now(UTC)
        if note.status in (SmsStatus.SENT.value, SmsStatus.DELIVERED.value):
            row.gateway_status = "active"
            row.last_error = None
            row.last_verified_at = row.last_verified_at or datetime.now(UTC)
        else:
            row.gateway_status = "failed"
            row.last_error = note.error_code or note.status
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=None,
            actor_id=actor_id,
            action="platform_sms.test_sent",
            target_type="platform_sms_notification",
            target_id=note.id,
            metadata={"result": note.status, "recipient": note.recipient_masked},
        )
        return note

    async def balance(self) -> dict[str, Any]:
        row = await self.settings_row()
        adapter = adapter_for(row.provider) if row is not None else None
        if row is None or adapter is None or not row.credentials_encrypted:
            return {"available": False, "display": None, "error_code": "not_configured"}
        try:
            result = await adapter.get_balance(self._open(row))
        except (CredentialIntegrityError, CredentialStorageNotConfiguredError):
            return {"available": False, "display": None, "error_code": "credentials_unreadable"}
        return {
            "available": result.available,
            "display": result.display,
            "error_code": result.error_code,
        }

    # --- templates -------------------------------------------------------

    def template_for(self, row: PlatformSmsSettings | None, event: str, language: str) -> str:
        overrides = (row.templates or {}) if row is not None else {}
        body = (overrides.get(event) or {}).get(language)
        return (
            body if isinstance(body, str) and body else platform_default_template(event, language)
        )

    def templates(self, row: PlatformSmsSettings | None) -> list[dict[str, Any]]:
        out = []
        overrides = (row.templates or {}) if row is not None else {}
        for spec in PLATFORM_EVENTS.values():
            for language in LANGUAGES:
                custom = (overrides.get(spec.code) or {}).get(language)
                body = self.template_for(row, spec.code, language)
                preview = render(body, SAMPLE_VALUES)
                out.append(
                    {
                        "event": spec.code,
                        "audience": spec.recipient,
                        "language": language,
                        "body": body,
                        "is_default": not custom,
                        "placeholders": list(spec.placeholders),
                        "preview": preview,
                        "characters": len(preview),
                        "segments": segments(preview),
                    }
                )
        return out

    @staticmethod
    def preview(*, event: str, body: str) -> dict[str, Any]:
        try:
            cleaned = validate_template(event, body, PLATFORM_EVENTS)
        except TemplateError as exc:
            raise DomainValidationError(str(exc)) from exc
        text = render(cleaned, SAMPLE_VALUES)
        return {"preview": text, "characters": len(text), "segments": segments(text)}

    async def save_template(
        self, *, actor_id: UUID, event: str, language: str, body: str | None
    ) -> None:
        """body=None resets to the built-in template."""
        if language not in LANGUAGES:
            raise DomainValidationError("Language must be en or sw")
        if event not in PLATFORM_EVENTS:
            raise DomainValidationError("Unknown notification type")
        cleaned: str | None = None
        if body is not None:
            try:
                cleaned = validate_template(event, body, PLATFORM_EVENTS)
            except TemplateError as exc:
                raise DomainValidationError(str(exc)) from exc
        row = await self.settings_row(create=True)
        assert row is not None
        templates = {k: dict(v) for k, v in (row.templates or {}).items()}
        entry = templates.get(event, {})
        if cleaned is None:
            entry.pop(language, None)
        else:
            entry[language] = cleaned
        if entry:
            templates[event] = entry
        else:
            templates.pop(event, None)
        row.templates = templates
        row.updated_by = actor_id
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=None,
            actor_id=actor_id,
            action="platform_sms.template_reset"
            if cleaned is None
            else "platform_sms.template_saved",
            target_type="platform_sms_settings",
            target_id=row.id,
            metadata={"event": event, "language": language},
        )

    # --- outbox ----------------------------------------------------------

    async def _recent_count(self, *, event: str | None = None) -> int:
        since = datetime.now(UTC) - timedelta(hours=1)
        stmt = (
            select(func.count())
            .select_from(PlatformSmsNotification)
            .where(
                PlatformSmsNotification.created_at >= since,
                PlatformSmsNotification.event != TEST_EVENT,
            )
        )
        if event is not None:
            stmt = stmt.where(PlatformSmsNotification.event == event)
        return int((await self.db.execute(stmt)).scalar_one())

    async def queue(
        self,
        *,
        event: str,
        dedupe_base: str,
        recipients: Iterable[Recipient],
        tenant_id: UUID | None,
        subject_type: str,
        subject_id: UUID,
        values: dict[str, str],
    ) -> list[PlatformSmsNotification]:
        """One outbox row per recipient, each in its own savepoint. A
        dedupe_key already used means that recipient was already notified
        of this event: nothing new is created. Returns the new rows."""
        settings = get_settings()
        recipients = list(recipients)
        if not recipients:
            return []
        limit_hit = (
            await self._recent_count() + len(recipients) > settings.platform_sms_hourly_limit
        )
        if event == TENANT_SIGNUP_ADMIN_ALERT:
            limit_hit = limit_hit or (
                await self._recent_count(event=event) + len(recipients)
                > settings.platform_sms_signup_alerts_per_hour
            )
        created: list[PlatformSmsNotification] = []
        for recipient in recipients:
            note = PlatformSmsNotification(
                event=event,
                dedupe_key=f"{dedupe_base}:{recipient.profile_id}",
                audience=PLATFORM_EVENTS[event].recipient,
                recipient_profile_id=recipient.profile_id,
                tenant_id=tenant_id,
                subject_type=subject_type,
                subject_id=subject_id,
                language=recipient.language,
                values=values,
                status=NOT_SENT if limit_hit else QUEUED,
                error_code="platform_rate_limited" if limit_hit else None,
                attempts=0,
                resend_count=0,
            )
            try:
                async with self.db.begin_nested():
                    self.db.add(note)
                    await self.db.flush()
            except IntegrityError:
                continue  # already queued for this event + recipient
            created.append(note)
            if not limit_hit:
                _remember(self.db, note.id)
        if created:
            await write_audit_log(
                self.db,
                tenant_id=None,
                actor_id=None,
                action="platform_sms.queued",
                target_type=subject_type,
                target_id=subject_id,
                metadata={
                    "event": event,
                    "recipients": len(created),
                    "rate_limited": limit_hit,
                },
            )
        return created

    # --- delivery --------------------------------------------------------

    async def _resolve_phone(self, note: PlatformSmsNotification) -> tuple[str | None, str | None]:
        """(phone, error_code). Re-checks authorization at send time."""
        if note.recipient_profile_id is None:
            return None, "recipient_missing"
        profile = await self.db.get(Profile, note.recipient_profile_id)
        if profile is None:
            return None, "recipient_missing"
        if note.audience == ADMIN:
            if not await self._is_super_admin(profile.id):
                return None, "recipient_not_authorized"
        elif note.tenant_id is None or profile.tenant_id != note.tenant_id:
            # A tenant notice only ever goes to a profile of that tenant.
            return None, "recipient_not_authorized"
        phone = valid_phone(profile.phone)
        if phone is None:
            return None, "recipient_phone_invalid"
        return phone, None

    def _not_sent(self, note: PlatformSmsNotification, code: str) -> None:
        note.status = NOT_SENT
        note.error_code = code
        note.next_attempt_at = None
        note.last_status_at = datetime.now(UTC)

    async def deliver(self, notification_id: UUID) -> str:
        """Sends one queued notification. Safe to call any number of times
        and from several workers: the row is locked (SKIP LOCKED), and
        anything already past QUEUED, or not yet due, is left alone."""
        note = (
            await self.db.execute(
                select(PlatformSmsNotification)
                .where(PlatformSmsNotification.id == notification_id)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if note is None:
            return "missing_or_locked"
        if note.status != QUEUED or note.provider_reference:
            return note.status
        now = datetime.now(UTC)
        if note.next_attempt_at is not None and note.next_attempt_at > now:
            return QUEUED
        status = await self._deliver_locked(note)
        await self._audit_outcome(note)
        return status

    async def _deliver_locked(self, note: PlatformSmsNotification) -> str:
        if not get_settings().sms_enabled:
            self._not_sent(note, "sms_disabled")
            return note.status
        row = await self.settings_row()
        if row is None or not row.enabled:
            self._not_sent(note, "platform_sms_disabled")
            return note.status
        if not self.event_enabled(row, note.event):
            self._not_sent(note, "event_disabled")
            return note.status
        if not row.sender_id:
            self._not_sent(note, "sender_id_missing")
            return note.status
        if row.gateway_status != "active":
            # Never sent under another identity: the configured sender is
            # not (or no longer) proven.
            self._not_sent(note, "sender_not_ready")
            return note.status
        phone, error = await self._resolve_phone(note)
        if phone is None:
            self._not_sent(note, error or "recipient_missing")
            return note.status
        body = render(self.template_for(row, note.event, note.language), note.values or {})
        note.segments = segments(body)
        await self._send(row, note, to=phone, body=body, allow_retry=True)
        return note.status

    async def _send(
        self,
        row: PlatformSmsSettings,
        note: PlatformSmsNotification,
        *,
        to: str,
        body: str,
        allow_retry: bool,
    ) -> None:
        from app.services.sms import mask_phone

        adapter = adapter_for(row.provider)
        note.provider = row.provider
        note.sender_id = row.sender_id
        note.recipient_masked = mask_phone(to)
        if adapter is None or not row.sender_id:
            self._not_sent(note, "sender_not_ready")
            await self.db.flush()
            return
        try:
            credentials = self._open(row)
        except Exception:  # noqa: BLE001 — storage/integrity problem: needs a human
            note.status = SmsStatus.FAILED.value
            note.error_code = "credentials_unreadable"
            note.next_attempt_at = None
            note.last_status_at = datetime.now(UTC)
            await self.db.flush()
            return
        note.attempts += 1
        try:
            outcome = await adapter.send_sms(
                credentials,
                to=to,
                body=body,
                sender_id=row.sender_id,
                # Same key for every automatic retry of this generation;
                # a deliberate manual resend starts a new generation.
                reference=f"ibp-{note.id.hex}-{note.resend_count}",
                environment=row.environment,
            )
            status, transient = outcome.status.value, outcome.transient
            reference, provider_status, error_code = (
                outcome.provider_reference,
                outcome.provider_status,
                outcome.error_code,
            )
        except Exception as exc:  # noqa: BLE001 — an adapter bug must not escape
            logger.warning("platform_sms.send_error", error=type(exc).__name__)
            status, transient = SmsStatus.UNKNOWN.value, False
            reference, provider_status, error_code = None, None, "provider_error"
        now = datetime.now(UTC)
        note.last_status_at = now
        note.error_code = error_code
        note.provider_status = (provider_status or "")[:80] or None
        if transient and allow_retry and note.attempts < MAX_ATTEMPTS:
            note.status = QUEUED
            note.next_attempt_at = now + _BACKOFF[min(note.attempts - 1, len(_BACKOFF) - 1)]
        else:
            note.status = status
            note.next_attempt_at = None
            note.provider_reference = reference
            if status in (SmsStatus.SENT.value, SmsStatus.DELIVERED.value):
                note.sent_at = now
        await self.db.flush()

    async def _audit_outcome(self, note: PlatformSmsNotification) -> None:
        if note.status == QUEUED:
            action = "platform_sms.retry_scheduled"
        elif note.status in (SmsStatus.SENT.value, SmsStatus.DELIVERED.value):
            action = "platform_sms.sent"
        else:
            action = "platform_sms.failed"
        await write_audit_log(
            self.db,
            tenant_id=None,
            actor_id=None,
            action=action,
            target_type="platform_sms_notification",
            target_id=note.id,
            metadata={
                "event": note.event,
                "status": note.status,
                "error_code": note.error_code,
                "attempts": note.attempts,
            },
        )

    async def due_ids(self, *, limit: int = 50, min_age_seconds: int = 60) -> list[UUID]:
        """Queued rows the immediate hand-off should already have sent:
        due retries, and anything whose hand-off was lost."""
        now = datetime.now(UTC)
        rows = (
            await self.db.execute(
                select(PlatformSmsNotification.id)
                .where(
                    PlatformSmsNotification.status == QUEUED,
                    (PlatformSmsNotification.next_attempt_at.is_(None))
                    | (PlatformSmsNotification.next_attempt_at <= now),
                    PlatformSmsNotification.updated_at <= now - timedelta(seconds=min_age_seconds),
                )
                .order_by(PlatformSmsNotification.created_at.asc())
                .limit(limit)
            )
        ).scalars()
        return list(rows)

    async def resend(self, *, actor_id: UUID, notification_id: UUID) -> PlatformSmsNotification:
        note = (
            await self.db.execute(
                select(PlatformSmsNotification)
                .where(PlatformSmsNotification.id == notification_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if note is None or note.event == TEST_EVENT:
            raise NotFoundError("Notification not found")
        if note.status not in _RESENDABLE:
            raise ConflictError("Only failed or unsent notifications can be retried")
        if note.resend_count >= get_settings().platform_sms_max_resends:
            raise ConflictError("This notification has already been retried the maximum times")
        note.resend_count += 1
        note.status = QUEUED
        note.attempts = 0
        note.error_code = None
        note.provider_status = None
        note.provider_reference = None
        note.next_attempt_at = None
        await self.db.flush()
        _remember(self.db, note.id)
        await write_audit_log(
            self.db,
            tenant_id=None,
            actor_id=actor_id,
            action="platform_sms.manual_resend",
            target_type="platform_sms_notification",
            target_id=note.id,
            metadata={"event": note.event, "resend_count": note.resend_count},
        )
        return note

    # --- delivery reports --------------------------------------------------

    async def apply_signed_webhook(self, *, body: bytes, signature: str | None) -> bool:
        """SwalaSMS delivery webhook for the PLATFORM account. False (caller
        answers 401) unless signed with the platform's webhook secret.
        Idempotent: a repeated report leaves the row as the first one did,
        and a status never moves backwards."""
        from app.integrations.sms.swalasms import SwalaSmsAdapter, parse_webhook

        row = await self.settings_row()
        if row is None or row.provider != "swalasms" or not signature:
            return False
        try:
            credentials = self._open(row)
        except Exception:  # noqa: BLE001
            return False
        if not SwalaSmsAdapter.verify_signature(credentials, body, signature):
            return False
        try:
            payload = json.loads(body)
        except ValueError:
            return True  # authentic but unreadable: nothing to apply
        parsed = parse_webhook(payload)
        if parsed is None:
            return True  # e.g. wallet.topup.*: not ours to act on
        reference, raw_status, done_at = parsed
        note = (
            await self.db.execute(
                select(PlatformSmsNotification).where(
                    PlatformSmsNotification.provider_reference == reference,
                    PlatformSmsNotification.provider == "swalasms",
                )
            )
        ).scalar_one_or_none()
        adapter = adapter_for("swalasms")
        if note is not None and adapter is not None:
            apply_status(note, adapter.normalize_status(raw_status), raw_status, done_at)
            await self.db.flush()
        return True

    async def refresh_status(self, notification_id: UUID) -> PlatformSmsNotification:
        note = await self.db.get(PlatformSmsNotification, notification_id)
        if note is None:
            raise NotFoundError("Notification not found")
        row = await self.settings_row()
        adapter = adapter_for(note.provider) if note.provider else None
        if row is None or adapter is None or not note.provider_reference:
            return note
        try:
            report = await adapter.get_delivery_status(
                self._open(row), provider_reference=note.provider_reference
            )
        except Exception:  # noqa: BLE001
            report = None
        if report is not None:
            apply_status(note, report.status, report.provider_status, report.done_at)
            await self.db.flush()
        return note

    # --- log ---------------------------------------------------------------

    async def notifications(
        self, *, page: int, page_size: int, status: str | None, event: str | None
    ) -> tuple[list[tuple[PlatformSmsNotification, str | None]], int]:
        stmt = select(PlatformSmsNotification, Tenant.name).outerjoin(
            Tenant, Tenant.id == PlatformSmsNotification.tenant_id
        )
        count_stmt = select(func.count()).select_from(PlatformSmsNotification)
        if status:
            stmt = stmt.where(PlatformSmsNotification.status == status)
            count_stmt = count_stmt.where(PlatformSmsNotification.status == status)
        if event:
            stmt = stmt.where(PlatformSmsNotification.event == event)
            count_stmt = count_stmt.where(PlatformSmsNotification.event == event)
        total = int((await self.db.execute(count_stmt)).scalar_one())
        rows = (
            await self.db.execute(
                stmt.order_by(PlatformSmsNotification.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        return [(n, name) for n, name in rows], total

    async def failures_since(self, since: datetime) -> int:
        return int(
            (
                await self.db.execute(
                    select(func.count())
                    .select_from(PlatformSmsNotification)
                    .where(
                        PlatformSmsNotification.created_at >= since,
                        PlatformSmsNotification.status.in_(
                            (
                                SmsStatus.FAILED.value,
                                SmsStatus.REJECTED.value,
                                SmsStatus.UNKNOWN.value,
                                NOT_SENT,
                            )
                        ),
                        PlatformSmsNotification.event != TEST_EVENT,
                    )
                )
            ).scalar_one()
        )

    def sender_summary(self, row: PlatformSmsSettings | None) -> dict[str, Any]:
        info = provider_info(row.provider) if row is not None else None
        return {
            "provider": row.provider if row is not None else "swalasms",
            "provider_name": info.name if info is not None else "SwalaSMS",
            "sender_id": row.sender_id if row is not None else None,
            "environment": row.environment if row is not None else "live",
            "status": row.gateway_status if row is not None else "not_configured",
            "credential_hints": dict(row.credential_hints or {}) if row is not None else {},
            "last_verified_at": row.last_verified_at if row is not None else None,
            "last_test_at": row.last_test_at if row is not None else None,
            "last_error": row.last_error if row is not None else None,
        }


# --- domain events ---------------------------------------------------------------
#
# Called from the business workflows, inside their transaction. Each one is
# a no-op unless platform SMS is switched on, and NEVER raises: whatever goes
# wrong here is logged and the business change carries on.


async def _admin_recipients(
    service: PlatformSmsService, row: PlatformSmsSettings, event: str
) -> list[Recipient]:
    chosen = [str(x) for x in (row.recipients or {}).get(event, [])]
    if not chosen:
        return []
    out: list[Recipient] = []
    for admin in await service.super_admins():
        if str(admin.id) in chosen and valid_phone(admin.phone) is not None:
            out.append(Recipient(admin.id, _lang(admin.preferred_language, row.default_language)))
    return out


async def _guarded(db: AsyncSession, event: str, work: Callable[[], Awaitable[None]]) -> None:
    """Runs notification work in its own savepoint: a database error in it
    rolls back to the savepoint (the business transaction stays usable)
    and is logged, never raised."""
    try:
        async with db.begin_nested():
            await work()
    except Exception:  # noqa: BLE001 — never affects the business workflow
        logger.warning("platform_sms.emit_failed", notification_event=event, exc_info=True)


async def _active_settings(db: AsyncSession, event: str) -> PlatformSmsSettings | None:
    if not get_settings().sms_enabled:
        return None
    service = PlatformSmsService(db)
    row = await service.settings_row()
    if row is None or not row.enabled or not service.event_enabled(row, event):
        return None
    return row


async def emit_tenant_signup_submitted(db: AsyncSession, *, tenant: Tenant, owner: Profile) -> None:
    """TENANT_SIGNUP_SUBMITTED: a new sign-up entered the approval queue."""

    async def work() -> None:
        row = await _active_settings(db, TENANT_SIGNUP_ADMIN_ALERT)
        if row is None:
            return
        service = PlatformSmsService(db)
        await service.queue(
            event=TENANT_SIGNUP_ADMIN_ALERT,
            dedupe_base=f"tenant_signup_submitted:{tenant.id}:v1",
            recipients=await _admin_recipients(service, row, TENANT_SIGNUP_ADMIN_ALERT),
            tenant_id=tenant.id,
            subject_type="tenant",
            subject_id=tenant.id,
            values={
                "business_name": tenant.name,
                "contact_name": owner.full_name or owner.first_name or "",
            },
        )

    await _guarded(db, TENANT_SIGNUP_ADMIN_ALERT, work)


async def emit_tenant_approved(
    db: AsyncSession,
    *,
    tenant: Tenant,
    owner: Profile | None,
    previous_status: str,
    trial_end: str | None = None,
) -> None:
    """TENANT_APPROVED: fires only on the transition INTO approved, never
    because a tenant already is approved (an approval retry is a no-op).
    When the approval started a free trial (`trial_end` is its local end
    date), the trial welcome replaces the plain welcome: one SMS, not two."""
    from app.core.enums import TenantVerificationStatus

    if previous_status == TenantVerificationStatus.APPROVED.value or owner is None:
        return
    event = SUBSCRIPTION_TRIAL_STARTED if trial_end else TENANT_APPROVED_WELCOME

    async def work() -> None:
        row = await _active_settings(db, event)
        if row is None or owner.tenant_id != tenant.id:
            return
        values = {
            "name": owner.first_name or owner.full_name or "",
            "business_name": tenant.name,
            "login_url": _login_host(),
            "support_phone": get_settings().platform_support_phone or "",
        }
        if trial_end:
            values["trial_end"] = trial_end
        await PlatformSmsService(db).queue(
            event=event,
            dedupe_base=f"tenant_approved:{tenant.id}",
            recipients=[Recipient(owner.id, _lang(owner.preferred_language))],
            tenant_id=tenant.id,
            subject_type="tenant",
            subject_id=tenant.id,
            values=values,
        )

    await _guarded(db, event, work)


async def emit_tenant_notice(
    db: AsyncSession,
    *,
    event: str,
    tenant: Tenant,
    recipient: Profile | None,
    dedupe_base: str,
    subject_type: str,
    subject_id: UUID,
    values: dict[str, str],
) -> bool:
    """A tenant-audience platform SMS (subscription reminders, payment
    received). Same guarantees as the other emitters: a no-op unless platform
    SMS and this event are on, deduplicated by `dedupe_base`, and it never
    raises. Returns True when a notification was queued."""
    queued = False
    if recipient is None or recipient.tenant_id != tenant.id:
        return False

    async def work() -> None:
        nonlocal queued
        row = await _active_settings(db, event)
        if row is None:
            return
        created = await PlatformSmsService(db).queue(
            event=event,
            dedupe_base=dedupe_base,
            recipients=[Recipient(recipient.id, _lang(recipient.preferred_language))],
            tenant_id=tenant.id,
            subject_type=subject_type,
            subject_id=subject_id,
            values={
                "name": recipient.first_name or recipient.full_name or "",
                "business_name": tenant.name,
                **values,
            },
        )
        queued = bool(created)

    await _guarded(db, event, work)
    return queued


# withdrawal to_status -> (event, audience)
_WITHDRAWAL_EVENTS = {
    "PENDING_APPROVAL": WITHDRAWAL_APPROVAL_ADMIN_ALERT,
    "APPROVED": WITHDRAWAL_APPROVED,
    "SUCCESS": WITHDRAWAL_COMPLETED,
    "REJECTED": WITHDRAWAL_REJECTED,
    "FAILED": WITHDRAWAL_FAILED,
}


async def emit_withdrawal_transition(
    db: AsyncSession, *, withdrawal: Any, from_status: str, to_status: str
) -> None:
    """WITHDRAWAL_REQUESTED / _APPROVED / _COMPLETED / _REJECTED / _FAILED,
    from the withdrawal state machine's single transition point. Each
    withdrawal enters each of these states at most once, so the dedupe key
    (withdrawal id + target state) makes repeats — API retries, worker
    retries, reconciliation polls — no-ops."""
    event = _WITHDRAWAL_EVENTS.get(to_status)
    if event is None or from_status == to_status:
        return

    async def work() -> None:
        row = await _active_settings(db, event)
        if row is None:
            return
        service = PlatformSmsService(db)
        tenant = await db.get(Tenant, withdrawal.tenant_id)
        values = {
            "business_name": tenant.name if tenant is not None else "",
            "amount": format_amount(withdrawal.amount),
            "reference": withdrawal_reference(withdrawal.id),
        }
        if PLATFORM_EVENTS[event].recipient == ADMIN:
            recipients = await _admin_recipients(service, row, event)
        else:
            requester = (
                await db.get(Profile, withdrawal.requested_by)
                if withdrawal.requested_by is not None
                else None
            )
            if requester is None or requester.tenant_id != withdrawal.tenant_id:
                return
            values["name"] = requester.first_name or requester.full_name or ""
            recipients = [Recipient(requester.id, _lang(requester.preferred_language))]
        await service.queue(
            event=event,
            dedupe_base=f"{event}:{withdrawal.id}:{to_status.lower()}",
            recipients=recipients,
            tenant_id=withdrawal.tenant_id,
            subject_type="withdrawal",
            subject_id=withdrawal.id,
            values=values,
        )

    await _guarded(db, event, work)


__all__ = [
    "ADMIN",
    "TENANT",
    "PlatformSmsService",
    "emit_tenant_approved",
    "emit_tenant_notice",
    "emit_tenant_signup_submitted",
    "emit_withdrawal_transition",
    "mask_admin_phone",
    "withdrawal_reference",
]
