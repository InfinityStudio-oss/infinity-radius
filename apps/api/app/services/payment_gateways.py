"""Tenant payment gateway management: connect, verify, rotate, enable,
remove, choose the default collection gateway, and receive gateway
webhooks.

Security rules this service upholds (see docs/architecture.md#payment-gateways):
  * credentials are sealed before they touch the database and opened only
    for a provider call — never returned, logged or put in an audit row;
  * every lookup is tenant-scoped (webhooks: by unguessable public ref);
  * no payment is ever re-routed to another gateway automatically;
  * the Infinity Billing Gateway's fund-custody mode (SettlementMode) is
    only ever READ here — tenants cannot change it.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import structlog
from fastapi import status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.enums import COLLECTION_TERMINAL_STATUSES, SettlementMode
from app.core.errors import ApiError, ConflictError, DomainValidationError, NotFoundError
from app.integrations.selcom_collection.config import selcom_collection_config_from_settings
from app.models.finance import PaymentWebhook, Transaction
from app.models.payment_gateways import TenantPaymentGateway
from app.payment_gateways.base import (
    CredentialField,
    GatewayCapability,
    GatewayEnvironment,
    ProviderDefinition,
    VerificationOutcome,
    WebhookSupport,
)
from app.payment_gateways.credentials import (
    CredentialIntegrityError,
    CredentialStorageNotConfiguredError,
    credential_storage_available,
    mask_value,
    open_credentials,
    seal_credentials,
)
from app.payment_gateways.registry import get_provider_registry
from app.payment_gateways.routing import (
    CollectionRoute,
    GatewayStatus,
    gateway_can_collect,
    resolve_collection_gateway,
)
from app.repositories.payment_gateways import (
    TenantPaymentGatewayRepository,
    TenantPaymentPreferenceRepository,
)
from app.schemas.payment_gateways import (
    CollectionGatewayChoiceRead,
    CredentialFieldRead,
    GatewayBalanceRead,
    GatewayRead,
    GatewayVerificationRead,
    InfinityBillingGatewayRead,
    PaymentGatewaysOverviewRead,
    ProviderRead,
    WebhookAckRead,
)
from app.services.audit import write_audit_log
from app.services.settlement_config import SettlementConfigService
from app.services.tenant_gateway_collections import TenantGatewayCollectionService

logger = structlog.get_logger("services.payment_gateways")

WEBHOOK_PROVIDER_PREFIX = "tenant_gateway:"


class CredentialStorageUnavailableError(ApiError):
    def __init__(self) -> None:
        super().__init__(
            code="gateway_storage_unavailable",
            message=(
                "Saving gateway credentials isn't available yet — the platform's credential "
                "encryption key hasn't been configured. No credentials were stored."
            ),
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


class ProviderBalanceUnavailableError(ApiError):
    def __init__(self) -> None:
        super().__init__(
            code="gateway_balance_unavailable",
            message="The provider didn't return a balance right now. Please try again shortly.",
            status_code=status.HTTP_502_BAD_GATEWAY,
        )


class WebhookRejectedError(ApiError):
    def __init__(self) -> None:
        super().__init__(
            code="webhook_rejected",
            message="Webhook signature could not be verified",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )


def _now() -> datetime:
    return datetime.now(UTC)


def _field_read(field: CredentialField) -> CredentialFieldRead:
    return CredentialFieldRead(
        key=field.key,
        label=field.label,
        secret=field.secret,
        required=field.required,
        help_text=field.help_text,
        input_type=field.resolved_input_type,
        max_length=field.max_length,
        pattern_message=field.pattern_message,
    )


def provider_read(definition: ProviderDefinition) -> ProviderRead:
    return ProviderRead(
        key=definition.key,
        name=definition.name,
        category=definition.category.value,
        description=definition.description,
        availability=definition.availability.value,
        capabilities=sorted(c.value for c in definition.capabilities),
        environments=[e.value for e in definition.environments],
        requires_webhook=definition.requires_webhook,
        credential_fields=[_field_read(f) for f in definition.credential_fields],
        website=definition.website,
        documentation_url=definition.documentation_url,
        countries=list(definition.countries),
        currencies=list(definition.currencies),
        webhook_support=definition.webhook_support.value,
        sort_order=definition.sort_order,
        status_note=definition.status_note,
        monogram=definition.monogram,
    )


def _hints(definition: ProviderDefinition, values: Mapping[str, str]) -> dict[str, str]:
    by_key = {f.key: f for f in definition.credential_fields}
    hints: dict[str, str] = {}
    for key, value in values.items():
        field = by_key.get(key)
        if field is None or not value:
            continue
        hints[key] = mask_value(value) if field.secret else value
    return hints


def _validate_values(
    definition: ProviderDefinition, values: Mapping[str, str], *, partial: bool
) -> dict[str, str]:
    """Rejects unknown keys, over-long values and (unless partial) missing
    required fields. Error messages name fields, never echo values."""
    by_key = {f.key: f for f in definition.credential_fields}
    unknown = sorted(set(values) - set(by_key))
    if unknown:
        raise DomainValidationError(f"Unknown credential field(s): {', '.join(unknown)}")

    cleaned: dict[str, str] = {}
    for key, raw in values.items():
        value = raw.strip()
        field = by_key[key]
        if len(value) > field.max_length:
            raise DomainValidationError(f"{field.label} is too long")
        if value and field.pattern and not re.fullmatch(field.pattern, value):
            raise DomainValidationError(
                field.pattern_message or f"{field.label} isn't in the expected format"
            )
        if partial and not value:
            raise DomainValidationError(f"{field.label} can't be empty")
        if value:
            cleaned[key] = value

    if not partial:
        missing = [
            f.label for f in definition.credential_fields if f.required and f.key not in cleaned
        ]
        if missing:
            raise DomainValidationError(f"Missing required field(s): {', '.join(missing)}")
    return cleaned


class PaymentGatewayService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.gateways = TenantPaymentGatewayRepository(db)
        self.preferences = TenantPaymentPreferenceRepository(db)
        self.registry = get_provider_registry()

    # ----------------------------------------------------------- reading

    def list_providers(self) -> list[ProviderRead]:
        return [provider_read(d) for d in self.registry.list_definitions()]

    def _definition_or_placeholder(self, provider: str) -> ProviderDefinition | None:
        return self.registry.get_definition(provider)

    def _webhook_url(
        self, gateway: TenantPaymentGateway, definition: ProviderDefinition | None
    ) -> str | None:
        settings = get_settings()
        if (
            definition is None
            or not definition.supports(GatewayCapability.WEBHOOKS)
            or definition.webhook_support is not WebhookSupport.SIGNED
        ):
            return None
        if not settings.public_api_domain:
            return None
        # Per integration: the provider slug plus a random public id — never
        # a tenant or gateway UUID.
        return (
            f"https://{settings.public_api_domain}{settings.api_v1_prefix}"
            f"/webhooks/payment-gateways/{gateway.provider.lower()}/{gateway.public_reference}"
        )

    def gateway_read(
        self, gateway: TenantPaymentGateway, *, default_id: UUID | None
    ) -> GatewayRead:
        definition = self.registry.get_definition(gateway.provider)
        return GatewayRead(
            id=gateway.id,
            provider=gateway.provider,
            provider_name=definition.name if definition else gateway.provider,
            display_name=gateway.display_name,
            environment=gateway.environment,
            status=gateway.status,
            is_enabled=gateway.is_enabled,
            is_default=default_id == gateway.id,
            can_collect=gateway_can_collect(gateway),
            capabilities=sorted(c.value for c in definition.capabilities) if definition else [],
            credential_fields=[_field_read(f) for f in definition.credential_fields]
            if definition
            else [],
            credential_hints={str(k): str(v) for k, v in (gateway.credential_hints or {}).items()},
            provider_availability=definition.availability.value if definition else None,
            webhook_support=definition.webhook_support.value if definition else "none",
            webhook_url=self._webhook_url(gateway, definition),
            last_verified_at=gateway.last_verified_at,
            last_webhook_at=gateway.last_webhook_at,
            credentials_rotated_at=gateway.credentials_rotated_at,
            created_at=gateway.created_at,
        )

    async def _infinity_billing_read(
        self, *, tenant_id: UUID, is_default: bool
    ) -> InfinityBillingGatewayRead:
        settings = get_settings()
        collections_enabled = bool(
            settings.selcom_collection_enabled
            and settings.selcom_collection_production_enabled
            and selcom_collection_config_from_settings().is_configured
        )
        mode = await SettlementConfigService(self.db).get_mode(tenant_id=tenant_id)
        if mode is not SettlementMode.PLATFORM_MANAGED_WALLET:
            withdrawals = "not_enabled"
        elif settings.selcom_production_payouts_enabled:
            withdrawals = "available"
        else:
            withdrawals = "paused"
        return InfinityBillingGatewayRead(
            collections_enabled=collections_enabled,
            settlement_mode=mode.value,
            withdrawals=withdrawals,
            is_default=is_default,
        )

    async def overview(self, *, tenant_id: UUID, can_manage: bool) -> PaymentGatewaysOverviewRead:
        preference = await self.preferences.get_for_tenant(tenant_id=tenant_id)
        default_id = preference.default_gateway_id if preference else None
        choice = CollectionGatewayChoiceRead(
            collection_gateway=(
                preference.collection_gateway
                if preference
                else CollectionRoute.INFINITY_BILLING.value
            ),
            gateway_id=default_id,
            explicit=preference is not None,
        )
        gateways = await self.gateways.list_for_tenant(tenant_id=tenant_id)
        return PaymentGatewaysOverviewRead(
            credential_storage_available=credential_storage_available(),
            can_manage=can_manage,
            choice=choice,
            infinity_billing=await self._infinity_billing_read(
                tenant_id=tenant_id,
                is_default=choice.collection_gateway == CollectionRoute.INFINITY_BILLING.value,
            ),
            gateways=[self.gateway_read(g, default_id=default_id) for g in gateways],
        )

    async def _get_owned(
        self, *, tenant_id: UUID, gateway_id: UUID, lock: bool = False
    ) -> TenantPaymentGateway:
        getter = self.gateways.get_by_id_for_update if lock else self.gateways.get_by_id
        gateway = await getter(tenant_id=tenant_id, id=gateway_id)
        if gateway is None:
            raise NotFoundError("Payment gateway not found")
        return gateway

    async def _default_id(self, *, tenant_id: UUID) -> UUID | None:
        preference = await self.preferences.get_for_tenant(tenant_id=tenant_id)
        return preference.default_gateway_id if preference else None

    # ----------------------------------------------------------- writing

    def _connectable_definition(self, provider: str) -> ProviderDefinition:
        definition = self.registry.get_definition(provider)
        if definition is None:
            raise DomainValidationError("Unknown payment provider")
        if not self.registry.is_connectable(provider):
            raise DomainValidationError(f"{definition.name} isn't available to connect yet")
        return definition

    def _check_values(
        self, provider: str, values: Mapping[str, str], environment: GatewayEnvironment
    ) -> None:
        adapter = self.registry.get_adapter(provider)
        problem = adapter.check_values(values=values, environment=environment) if adapter else None
        if problem:
            raise DomainValidationError(problem)

    async def connect(
        self,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        provider: str,
        display_name: str,
        environment: str,
        credentials: Mapping[str, str],
    ) -> GatewayRead:
        definition = self._connectable_definition(provider)
        env = GatewayEnvironment(environment)
        if env not in definition.environments:
            raise DomainValidationError(
                f"{definition.name} doesn't offer a {env.value} environment"
            )
        values = _validate_values(definition, credentials, partial=False)
        self._check_values(provider, values, env)

        existing = await self.db.execute(
            select(TenantPaymentGateway.id).where(
                TenantPaymentGateway.tenant_id == tenant_id,
                TenantPaymentGateway.provider == provider,
                TenantPaymentGateway.environment == env.value,
            )
        )
        if existing.scalar_one_or_none() is not None:
            raise ConflictError(f"{definition.name} ({env.value}) is already connected")

        gateway_id = uuid.uuid4()
        try:
            sealed = seal_credentials(
                tenant_id=tenant_id, gateway_id=gateway_id, provider=provider, values=values
            )
        except CredentialStorageNotConfiguredError as exc:
            raise CredentialStorageUnavailableError() from exc

        try:
            gateway = await self.gateways.create(
                id=gateway_id,
                tenant_id=tenant_id,
                provider=provider,
                display_name=display_name,
                environment=env.value,
                status=GatewayStatus.UNVERIFIED.value,
                is_enabled=True,
                encrypted_credentials=sealed,
                credential_hints=_hints(definition, values),
                public_reference=f"gw_{secrets.token_urlsafe(24)}",
                created_by=actor_id,
                updated_by=actor_id,
            )
        except IntegrityError as exc:
            await self.db.rollback()
            raise ConflictError(f"{definition.name} ({env.value}) is already connected") from exc

        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="payment_gateway.connected",
            target_type="tenant_payment_gateway",
            target_id=gateway.id,
            metadata={
                "provider": provider,
                "environment": env.value,
                "credential_fields": sorted(values),
            },
        )
        return self.gateway_read(gateway, default_id=await self._default_id(tenant_id=tenant_id))

    async def rotate_credentials(
        self, *, tenant_id: UUID, actor_id: UUID, gateway_id: UUID, credentials: Mapping[str, str]
    ) -> GatewayRead:
        gateway = await self._get_owned(tenant_id=tenant_id, gateway_id=gateway_id, lock=True)
        definition = self._connectable_definition(gateway.provider)
        replacements = _validate_values(definition, credentials, partial=True)

        try:
            current = open_credentials(
                token=gateway.encrypted_credentials,
                tenant_id=tenant_id,
                gateway_id=gateway.id,
                provider=gateway.provider,
            )
        except CredentialStorageNotConfiguredError as exc:
            raise CredentialStorageUnavailableError() from exc
        except CredentialIntegrityError:
            # Unreadable stored blob: allow a full re-entry only.
            current = {}
        merged = {**current, **replacements}
        merged = _validate_values(definition, merged, partial=False)
        self._check_values(gateway.provider, merged, GatewayEnvironment(gateway.environment))

        try:
            sealed = seal_credentials(
                tenant_id=tenant_id, gateway_id=gateway.id, provider=gateway.provider, values=merged
            )
        except CredentialStorageNotConfiguredError as exc:
            raise CredentialStorageUnavailableError() from exc

        # New credentials are unproven until verified again.
        gateway = await self.gateways.update(
            gateway,
            encrypted_credentials=sealed,
            credential_hints=_hints(definition, merged),
            status=GatewayStatus.UNVERIFIED.value,
            credentials_rotated_at=_now(),
            updated_by=actor_id,
        )
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="payment_gateway.credentials_rotated",
            target_type="tenant_payment_gateway",
            target_id=gateway.id,
            metadata={"provider": gateway.provider, "fields_replaced": sorted(replacements)},
        )
        return self.gateway_read(gateway, default_id=await self._default_id(tenant_id=tenant_id))

    async def verify(
        self, *, tenant_id: UUID, actor_id: UUID, gateway_id: UUID
    ) -> GatewayVerificationRead:
        gateway = await self._get_owned(tenant_id=tenant_id, gateway_id=gateway_id, lock=True)
        adapter = self.registry.get_adapter(gateway.provider)

        if adapter is None:
            outcome, message = (
                VerificationOutcome.PROVIDER_UNAVAILABLE,
                "This provider's integration isn't available.",
            )
        else:
            try:
                values = open_credentials(
                    token=gateway.encrypted_credentials,
                    tenant_id=tenant_id,
                    gateway_id=gateway.id,
                    provider=gateway.provider,
                )
            except CredentialStorageNotConfiguredError as exc:
                raise CredentialStorageUnavailableError() from exc
            except CredentialIntegrityError:
                values = None

            if values is None:
                outcome, message = (
                    VerificationOutcome.CONFIGURATION_INCOMPLETE,
                    "The saved credentials couldn't be read. Please enter them again.",
                )
            else:
                try:
                    result = await adapter.verify_credentials(
                        credentials=values, environment=GatewayEnvironment(gateway.environment)
                    )
                    outcome, message = result.outcome, result.message
                except Exception as exc:  # noqa: BLE001 — never surface a raw provider error
                    # Exception TYPE only: a provider error message may echo
                    # request data, including credentials.
                    logger.warning(
                        "payment_gateway.verify_failed",
                        provider=gateway.provider,
                        error_type=type(exc).__name__,
                    )
                    outcome, message = (
                        VerificationOutcome.PROVIDER_UNAVAILABLE,
                        "The provider couldn't be reached. Please try again shortly.",
                    )

        gateway = await self.gateways.update(
            gateway, status=outcome.value, last_verified_at=_now(), updated_by=actor_id
        )
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="payment_gateway.connection_tested",
            target_type="tenant_payment_gateway",
            target_id=gateway.id,
            metadata={"provider": gateway.provider, "result": outcome.value},
        )
        return GatewayVerificationRead(
            outcome=outcome.value,
            message=message,
            gateway=self.gateway_read(
                gateway, default_id=await self._default_id(tenant_id=tenant_id)
            ),
        )

    async def provider_balance(self, *, tenant_id: UUID, gateway_id: UUID) -> GatewayBalanceRead:
        """Asks the provider what the tenant holds in their OWN account.
        Read-only and display-only: nothing is stored, and nothing touches
        the Infinity Billing wallet or ledger."""
        gateway = await self._get_owned(tenant_id=tenant_id, gateway_id=gateway_id)
        adapter = self.registry.get_adapter(gateway.provider)
        if adapter is None or not adapter.supports(GatewayCapability.BALANCE):
            raise DomainValidationError("This provider doesn't report a balance")
        if not gateway.is_enabled or gateway.status != GatewayStatus.CONNECTED.value:
            raise DomainValidationError(
                "Verify this gateway's connection before checking its balance"
            )
        try:
            values = open_credentials(
                token=gateway.encrypted_credentials,
                tenant_id=tenant_id,
                gateway_id=gateway.id,
                provider=gateway.provider,
            )
        except CredentialStorageNotConfiguredError as exc:
            raise CredentialStorageUnavailableError() from exc
        except CredentialIntegrityError as exc:
            raise DomainValidationError(
                "The saved credentials couldn't be read. Please enter them again."
            ) from exc
        try:
            balance = await adapter.get_balance(
                credentials=values, environment=GatewayEnvironment(gateway.environment)
            )
        except Exception as exc:  # noqa: BLE001 — never surface a raw provider error
            logger.warning(
                "payment_gateway.balance_failed",
                provider=gateway.provider,
                error_type=type(exc).__name__,
            )
            raise ProviderBalanceUnavailableError() from exc
        return GatewayBalanceRead(
            gateway_id=gateway.id,
            available=balance.available,
            total=balance.total,
            currency=balance.currency,
            checked_at=_now(),
        )

    async def set_enabled(
        self, *, tenant_id: UUID, actor_id: UUID, gateway_id: UUID, enabled: bool
    ) -> GatewayRead:
        gateway = await self._get_owned(tenant_id=tenant_id, gateway_id=gateway_id, lock=True)
        default_id = await self._default_id(tenant_id=tenant_id)
        if not enabled and default_id == gateway.id:
            raise DomainValidationError(
                "This gateway is your default for collections. Choose another default first."
            )
        gateway = await self.gateways.update(gateway, is_enabled=enabled, updated_by=actor_id)
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="payment_gateway.enabled" if enabled else "payment_gateway.disabled",
            target_type="tenant_payment_gateway",
            target_id=gateway.id,
            metadata={"provider": gateway.provider},
        )
        return self.gateway_read(gateway, default_id=default_id)

    async def remove(self, *, tenant_id: UUID, actor_id: UUID, gateway_id: UUID) -> None:
        gateway = await self._get_owned(tenant_id=tenant_id, gateway_id=gateway_id, lock=True)
        if await self._default_id(tenant_id=tenant_id) == gateway.id:
            raise DomainValidationError(
                "This gateway is your default for collections. Choose another default first."
            )
        # Its credentials are the only way to find out how an open payment
        # ended, so they must outlive every unresolved payment it took.
        unresolved = await self.db.execute(
            select(Transaction.id)
            .where(
                Transaction.tenant_id == tenant_id,
                Transaction.gateway_id == gateway.id,
                Transaction.status.not_in([s.value for s in COLLECTION_TERMINAL_STATUSES]),
            )
            .limit(1)
        )
        if unresolved.first() is not None:
            raise DomainValidationError(
                "This gateway still has payments waiting for a final result. Disconnect it "
                "once they are resolved."
            )
        provider, environment = gateway.provider, gateway.environment
        await self.gateways.delete(gateway)
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="payment_gateway.disconnected",
            target_type="tenant_payment_gateway",
            target_id=gateway_id,
            metadata={"provider": provider, "environment": environment},
        )

    async def set_default(
        self,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        collection_gateway: str,
        gateway_id: UUID | None,
    ) -> CollectionGatewayChoiceRead:
        route = CollectionRoute(collection_gateway)
        if route is CollectionRoute.INFINITY_BILLING:
            if gateway_id is not None:
                raise DomainValidationError(
                    "Don't pass a gateway when choosing Infinity Billing Gateway"
                )
            target_id: UUID | None = None
        else:
            if gateway_id is None:
                raise DomainValidationError("Choose which of your gateways to use")
            # Resolution enforces ownership AND usability, with no fallback.
            resolved = await resolve_collection_gateway(
                self.db, tenant_id=tenant_id, requested_gateway_id=gateway_id
            )
            assert resolved.gateway is not None
            target_id = resolved.gateway.id

        preference = await self.preferences.get_for_tenant_for_update(tenant_id=tenant_id)
        previous = (
            {
                "collection_gateway": preference.collection_gateway,
                "gateway_id": str(preference.default_gateway_id)
                if preference.default_gateway_id
                else None,
            }
            if preference
            else None
        )
        if preference is None:
            await self.preferences.create(
                tenant_id=tenant_id,
                collection_gateway=route.value,
                default_gateway_id=target_id,
                updated_by=actor_id,
            )
        else:
            await self.preferences.update(
                preference,
                collection_gateway=route.value,
                default_gateway_id=target_id,
                updated_by=actor_id,
            )
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="payment_gateway.default_set",
            target_type="tenant_payment_preferences",
            target_id=tenant_id,
            metadata={
                "collection_gateway": route.value,
                "gateway_id": str(target_id) if target_id else None,
                "previous": previous,
            },
        )
        return CollectionGatewayChoiceRead(
            collection_gateway=route.value,
            gateway_id=target_id,
            explicit=True,
        )

    # ----------------------------------------------------------- webhooks

    async def process_webhook(
        self,
        *,
        public_reference: str,
        headers: Mapping[str, str],
        body: bytes,
        provider_slug: str | None = None,
    ) -> WebhookAckRead:
        """Verifies and RECORDS a tenant-gateway webhook. It does not finalize
        any transaction: a webhook is a hint, and payment finalization for
        tenant-owned gateways will go through the provider's status API
        (adapter.check_payment_status) once a collecting adapter exists."""
        gateway = await self.gateways.get_by_public_reference(public_reference=public_reference)
        if (
            gateway is not None
            and provider_slug is not None
            and (provider_slug.lower() != gateway.provider.lower())
        ):
            gateway = None  # a URL for a different provider resolves to nothing
        adapter = self.registry.get_adapter(gateway.provider) if gateway else None
        definition = self.registry.get_definition(gateway.provider) if gateway else None
        if (
            definition is None
            or definition.webhook_support is not WebhookSupport.SIGNED
            or gateway is None
            or not gateway.is_enabled
            or adapter is None
            or not adapter.supports(GatewayCapability.WEBHOOKS)
        ):
            raise NotFoundError("Not found")

        try:
            values = open_credentials(
                token=gateway.encrypted_credentials,
                tenant_id=gateway.tenant_id,
                gateway_id=gateway.id,
                provider=gateway.provider,
            )
        except (CredentialStorageNotConfiguredError, CredentialIntegrityError) as exc:
            logger.error(
                "payment_gateway.webhook_credentials_unreadable", provider=gateway.provider
            )
            raise NotFoundError("Not found") from exc

        try:
            verification = adapter.verify_webhook(credentials=values, headers=headers, body=body)
        except Exception:  # noqa: BLE001 — a malformed request is just an invalid one
            verification = None
        if verification is None or not verification.valid:
            logger.warning("payment_gateway.webhook_rejected", provider=gateway.provider)
            raise WebhookRejectedError()

        provider_tag = f"{WEBHOOK_PROVIDER_PREFIX}{gateway.provider}"
        if verification.event_id:
            duplicate = await self.db.execute(
                select(PaymentWebhook.id).where(
                    PaymentWebhook.tenant_id == gateway.tenant_id,
                    PaymentWebhook.provider == provider_tag,
                    PaymentWebhook.payload["event_id"].astext == verification.event_id,
                )
            )
            if duplicate.first() is not None:
                return WebhookAckRead(received=True, duplicate=True)

        try:
            parsed: Any = json.loads(body) if body else None
        except ValueError:
            parsed = None
        self.db.add(
            PaymentWebhook(
                tenant_id=gateway.tenant_id,
                provider=provider_tag,
                payload={
                    "gateway_id": str(gateway.id),
                    "event_id": verification.event_id,
                    "internal_reference": verification.internal_reference,
                    "raw_status": verification.raw_status,
                    "body": parsed,
                    "body_sha256": hashlib.sha256(body).hexdigest(),
                },
                signature_verified=True,
                processed=False,
            )
        )
        await self.gateways.update(gateway, last_webhook_at=_now())
        # A verified webhook is a SIGNAL only: look the payment up with the
        # provider and apply that answer, never the webhook's own claims.
        await TenantGatewayCollectionService(self.db).handle_webhook_signal(
            gateway=gateway, provider_reference=verification.extra.get("collection_id")
        )
        return WebhookAckRead(received=True, duplicate=False)
