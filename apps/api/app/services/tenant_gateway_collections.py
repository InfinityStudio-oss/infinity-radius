"""Collections through a TENANT'S OWN payment gateway (InfinityPay today).

The money settles in the tenant's own provider account, under the tenant's
agreement with that provider. So, unlike the Infinity Billing Gateway flow
(app/services/collections.py), a completed payment here NEVER credits the
Infinity Billing wallet and NEVER writes a ledger entry — there is nothing
in Infinity Billing's custody to account for. This module only records the
payment truthfully.

Financial controls, in order of importance:

1. No fallback. The route comes from resolve_collection_gateway; a gateway
   that can't collect is refused, never swapped for another.
2. Persist first. The CREATED row is committed BEFORE the provider is
   called, so a crash mid-request leaves a row the sweep can resolve —
   never a prompt on a customer's phone with no record of it.
3. Exactly one prompt per attempt. The provider idempotency key is the
   row's own reference, and the request body is built only from stored
   columns, so the sweep's retry of an unanswered request is byte-identical
   and the provider replays its original answer instead of prompting again.
4. Only an authenticated status lookup moves status. A webhook is a signal
   to look up, never evidence on its own. The lookup's amount and currency
   must equal ours, or the row goes to REQUIRES_REVIEW.
5. Latest answer wins only where the provider documents it: an `expired`
   failure may still turn into a success within 24 hours. Any other
   contradiction of a final state goes to REQUIRES_REVIEW for a person.
"""

from __future__ import annotations

import datetime as dt
import re
import secrets
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import (
    COLLECTION_TERMINAL_STATUSES,
    ActivationStatus,
    CollectionStatus,
    PaymentProvider,
    TransactionType,
)
from app.core.errors import DomainValidationError, NotFoundError
from app.models.finance import Transaction
from app.models.network import Customer
from app.models.payment_gateways import TenantPaymentGateway
from app.payment_gateways.base import (
    GatewayCapability,
    GatewayEnvironment,
    PaymentGatewayAdapter,
    ProviderPaymentRequest,
    ProviderPaymentResult,
)
from app.payment_gateways.credentials import (
    CredentialIntegrityError,
    CredentialStorageNotConfiguredError,
    open_credentials,
)
from app.payment_gateways.registry import get_provider_registry
from app.payment_gateways.routing import gateway_webhook_url
from app.repositories.finance import TransactionRepository
from app.services.audit import write_audit_log

logger = structlog.get_logger("tenant_gateway_collections")

# Provider keys this module can collect through, and the PaymentProvider
# value each one's transactions carry.
_PAYMENT_PROVIDER = {
    "INFINITYPAY": PaymentProvider.INFINITYPAY,
    "SNIPPE": PaymentProvider.SNIPPE,
}
TENANT_GATEWAY_PAYMENT_PROVIDERS = frozenset(p.value for p in _PAYMENT_PROVIDER.values())

# A replay of an unanswered request is only safe while a late prompt would
# still make sense to the customer.
REPLAY_WINDOW = dt.timedelta(minutes=10)
# A CREATED row this young may still be inside the request that is sending
# it right now (it commits before calling the provider); replaying it in
# parallel would put two same-key requests in flight at once.
IN_FLIGHT_GRACE = dt.timedelta(seconds=60)
# InfinityPay closes an unacted push after ~30 minutes; anything still open
# well past that is no longer "waiting", it needs a person.
STALE_AFTER = dt.timedelta(hours=2)
# InfinityPay keeps asking its provider about an `expired` push for 24 hours.
LATE_SUCCESS_WINDOW = dt.timedelta(hours=24)
EXPIRED_CODE = "expired"

_WAITING = (
    CollectionStatus.CREATED.value,
    CollectionStatus.STK_SENT.value,
    CollectionStatus.PENDING.value,
    CollectionStatus.INPROGRESS.value,
    CollectionStatus.AMBIGUOUS.value,
)
_TERMINAL = frozenset(s.value for s in COLLECTION_TERMINAL_STATUSES)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


_EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}")
_NAME_MAX = 100
CUSTOMER_DETAILS_REQUIRED = (
    "This payment gateway needs the customer's first name, last name and email."
)


@dataclass(frozen=True)
class PayerDetails:
    """Customer details a gateway requires (Snippe). Empty for every other
    provider: nothing personal is stored that the provider doesn't need."""

    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None


def _clean_name(value: str | None) -> str | None:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        return None
    if len(cleaned) > _NAME_MAX or any(ord(c) < 32 for c in cleaned):
        raise DomainValidationError("Enter a valid first and last name.")
    return cleaned


def _clean_email(value: str | None) -> str | None:
    cleaned = (value or "").strip()
    if not cleaned:
        return None
    if len(cleaned) > 254 or not _EMAIL.fullmatch(cleaned):
        raise DomainValidationError("Enter a valid email address.")
    return cleaned


def resolve_payer_details(
    *,
    gateway: TenantPaymentGateway,
    customer: Customer | None,
    supplied: PayerDetails,
) -> PayerDetails:
    """The details to send for one payment through `gateway`.

    Not required by the provider -> empty (nothing stored). Required ->
    what was supplied, else what the customer record already holds; never
    a placeholder. Missing anything -> refused before a row exists.
    Supplied values fill the customer record's EMPTY fields only; an
    existing name or email is never overwritten from a payment form."""
    definition = get_provider_registry().get_definition(gateway.provider)
    if definition is None or not definition.requires_customer_details:
        return PayerDetails()
    first = _clean_name(supplied.first_name) or _clean_name(
        customer.first_name if customer else None
    )
    last = _clean_name(supplied.last_name) or _clean_name(customer.last_name if customer else None)
    email = _clean_email(supplied.email) or _clean_email(customer.email if customer else None)
    if not (first and last and email):
        raise DomainValidationError(CUSTOMER_DETAILS_REQUIRED)
    if customer is not None:
        if not customer.first_name:
            customer.first_name = first
        if not customer.last_name:
            customer.last_name = last
        if not customer.email:
            customer.email = email
    return PayerDetails(first_name=first, last_name=last, email=email)


class TenantGatewayCollectionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = TransactionRepository(db)
        self.registry = get_provider_registry()

    # ------------------------------------------------------------ helpers

    def _adapter(self, gateway: TenantPaymentGateway) -> PaymentGatewayAdapter:
        adapter = self.registry.get_adapter(gateway.provider)
        if (
            adapter is None
            or gateway.provider not in _PAYMENT_PROVIDER
            or not adapter.supports(GatewayCapability.COLLECTIONS)
        ):
            raise DomainValidationError(
                "This payment gateway can't take payments. Choose another default gateway."
            )
        return adapter

    def _credentials(self, gateway: TenantPaymentGateway) -> dict[str, str]:
        try:
            return open_credentials(
                token=gateway.encrypted_credentials,
                tenant_id=gateway.tenant_id,
                gateway_id=gateway.id,
                provider=gateway.provider,
            )
        except (CredentialStorageNotConfiguredError, CredentialIntegrityError) as exc:
            raise DomainValidationError(
                "This gateway's saved credentials can't be read. Replace them under "
                "Payment Gateways."
            ) from exc

    @staticmethod
    def _request_for(
        transaction: Transaction, gateway: TenantPaymentGateway
    ) -> ProviderPaymentRequest:
        """Built ONLY from stored columns, so every send of one attempt is
        identical — the precondition for an idempotent replay."""
        return ProviderPaymentRequest(
            internal_reference=transaction.reference,
            idempotency_key=transaction.reference,
            amount=Decimal(transaction.amount),
            currency=transaction.currency,
            payer_phone=f"+{transaction.payer_phone}" if transaction.payer_phone else None,
            payer_first_name=transaction.payer_first_name,
            payer_last_name=transaction.payer_last_name,
            payer_email=transaction.payer_email,
            webhook_url=gateway_webhook_url(gateway),
        )

    async def _audit(
        self, transaction: Transaction, action: str, actor_id: UUID | None, **metadata: Any
    ) -> None:
        await write_audit_log(
            self.db,
            tenant_id=transaction.tenant_id,
            actor_id=actor_id,
            action=action,
            target_type="transaction",
            target_id=transaction.id,
            metadata={"payment_provider": transaction.payment_provider, **metadata},
        )

    async def _set_status(
        self,
        transaction: Transaction,
        status: CollectionStatus,
        *,
        actor_id: UUID | None,
        message: str | None = None,
        **fields: Any,
    ) -> None:
        before = transaction.status
        values: dict[str, Any] = {"status": status.value, **fields}
        if message is not None:
            values["provider_message"] = message[:300]
        if status is CollectionStatus.COMPLETED:
            values.setdefault("completed_at", _now())
            # A paid hotspot purchase still needs its access granted. Marked
            # PENDING here, in the same transaction as COMPLETED, so the
            # existing activation sweep (app/services/captive_activation.py,
            # provider-agnostic) picks it up even if this process dies now.
            if (
                transaction.transaction_type == TransactionType.CAPTIVE_PORTAL.value
                and transaction.activation_status is None
            ):
                values.setdefault("activation_status", ActivationStatus.PENDING.value)
        if status in (CollectionStatus.FAILED, CollectionStatus.CANCELLED):
            values.setdefault("failed_at", _now())
        await self.repo.update(transaction, **values)
        if before != status.value:
            await self._audit(
                transaction,
                "collection.status_changed",
                actor_id,
                **{"from": before, "to": status.value},
            )

    # --------------------------------------------------------- initiation

    async def create_attempt(
        self,
        *,
        gateway: TenantPaymentGateway,
        tenant_id: UUID,
        actor_id: UUID | None,
        transaction_type: TransactionType,
        amount: Decimal,
        currency: str,
        normalized_phone: str,
        audit_action: str,
        payer: PayerDetails | None = None,
        **row: Any,
    ) -> Transaction:
        """Creates the CREATED row (not yet committed) for one payment
        attempt through `gateway`. The caller adds anything that must commit
        WITH the row (e.g. consuming a single-use captive session), then
        calls `send`. Caller has already resolved `gateway` (owned, enabled,
        verified, collecting) and validated amount/currency/phone."""
        if gateway.tenant_id != tenant_id:  # defense in depth; resolution guarantees it
            raise NotFoundError("Payment gateway not found")
        self._adapter(gateway)
        self._credentials(gateway)  # unreadable credentials: refuse before any row exists
        payer = payer or PayerDetails()
        definition = self.registry.get_definition(gateway.provider)
        if (
            definition is not None
            and definition.requires_customer_details
            and not (payer.first_name and payer.last_name and payer.email)
        ):
            raise DomainValidationError(CUSTOMER_DETAILS_REQUIRED)
        transaction = await self.repo.create(
            tenant_id=tenant_id,
            transaction_type=transaction_type.value,
            payment_provider=_PAYMENT_PROVIDER[gateway.provider].value,
            gateway_id=gateway.id,
            reference=f"ib-{secrets.token_hex(10)}",
            amount=str(amount),
            currency=currency,
            status=CollectionStatus.CREATED.value,
            payer_phone=normalized_phone,
            payer_first_name=payer.first_name,
            payer_last_name=payer.last_name,
            payer_email=payer.email,
            **row,
        )
        await self._audit(
            transaction,
            audit_action,
            actor_id,
            amount=str(amount),
            gateway_id=str(gateway.id),
        )
        return transaction

    async def send(
        self,
        transaction: Transaction,
        *,
        gateway: TenantPaymentGateway,
        actor_id: UUID | None,
    ) -> Transaction:
        """Commits the attempt (control 2: the row exists before anything
        reaches the provider), then sends it once."""
        adapter = self._adapter(gateway)
        credentials = self._credentials(gateway)
        await self.db.commit()
        result = await adapter.create_payment(
            credentials=credentials,
            environment=GatewayEnvironment(gateway.environment),
            request=self._request_for(transaction, gateway),
        )
        await self._apply_send_result(transaction, result, actor_id=actor_id)
        return transaction

    async def initiate(
        self,
        *,
        gateway: TenantPaymentGateway,
        tenant_id: UUID,
        actor_id: UUID,
        amount: Decimal,
        currency: str,
        normalized_phone: str,
        customer_id: UUID | None,
        payer: PayerDetails | None = None,
    ) -> Transaction:
        """A staff-requested Collection through the tenant's own gateway."""
        transaction = await self.create_attempt(
            gateway=gateway,
            tenant_id=tenant_id,
            actor_id=actor_id,
            transaction_type=TransactionType.COLLECTION,
            amount=amount,
            currency=currency,
            normalized_phone=normalized_phone,
            audit_action="collection.created",
            payer=payer,
            customer_id=customer_id,
        )
        return await self.send(transaction, gateway=gateway, actor_id=actor_id)

    async def _apply_send_result(
        self, transaction: Transaction, result: ProviderPaymentResult, *, actor_id: UUID | None
    ) -> None:
        if result.status is CollectionStatus.STK_SENT and result.provider_reference:
            await self._set_status(
                transaction,
                CollectionStatus.STK_SENT,
                actor_id=actor_id,
                message=result.message,
                provider_reference=result.provider_reference,
                provider_status=result.raw_status,
                stk_requested_at=_now(),
            )
        elif result.status is CollectionStatus.FAILED:
            await self._set_status(
                transaction, CollectionStatus.FAILED, actor_id=actor_id, message=result.message
            )
        else:
            # Unknown whether a prompt went out: the sweep resolves it by
            # replaying the same request (control 3).
            await self._set_status(
                transaction, CollectionStatus.AMBIGUOUS, actor_id=actor_id, message=result.message
            )

    # ----------------------------------------------------- reconciliation

    async def _gateway_for(self, transaction: Transaction) -> TenantPaymentGateway | None:
        if transaction.gateway_id is None:
            return None
        result = await self.db.execute(
            select(TenantPaymentGateway).where(
                TenantPaymentGateway.id == transaction.gateway_id,
                TenantPaymentGateway.tenant_id == transaction.tenant_id,
            )
        )
        return result.scalar_one_or_none()

    async def reconcile(self, *, transaction_id: UUID) -> Transaction:
        """Row-locked. Safe to call any number of times: it only ever asks
        the provider, and applies what the provider says."""
        transaction = await self.repo.get_by_id_for_update(tenant_id=None, id=transaction_id)
        if (
            transaction is None
            or transaction.payment_provider not in TENANT_GATEWAY_PAYMENT_PROVIDERS
        ):
            raise NotFoundError("Collection transaction not found")
        await self.query_and_apply(transaction)
        return transaction

    async def query_and_apply(self, transaction: Transaction) -> None:
        """Assumes the caller holds this row's lock."""
        gateway = await self._gateway_for(transaction)
        if gateway is None:
            if transaction.status not in _TERMINAL:
                await self._set_status(
                    transaction,
                    CollectionStatus.REQUIRES_REVIEW,
                    actor_id=None,
                    message="The gateway for this payment was removed; check with the provider.",
                )
            return
        adapter = self._adapter(gateway)
        credentials = self._credentials(gateway)
        environment = GatewayEnvironment(gateway.environment)
        now = _now()

        if not transaction.provider_reference:
            # The send was never answered. Replay it (same key, same body)
            # while a prompt would still make sense; otherwise hand it to a
            # person rather than prompting a customer late.
            if transaction.status in _TERMINAL:
                return
            if (
                transaction.status == CollectionStatus.CREATED.value
                and now - transaction.created_at < IN_FLIGHT_GRACE
            ):
                return
            if now - transaction.created_at > REPLAY_WINDOW:
                await self._set_status(
                    transaction,
                    CollectionStatus.REQUIRES_REVIEW,
                    actor_id=None,
                    message="Couldn't confirm the payment request reached the provider.",
                )
                return
            result = await adapter.create_payment(
                credentials=credentials,
                environment=environment,
                request=self._request_for(transaction, gateway),
            )
            await self._apply_send_result(transaction, result, actor_id=None)
            return

        result = await adapter.check_payment_status(
            credentials=credentials,
            environment=environment,
            internal_reference=transaction.reference,
            provider_reference=transaction.provider_reference,
        )
        await self.apply_status(transaction, result, now=now)

    async def apply_status(
        self, transaction: Transaction, result: ProviderPaymentResult, *, now: dt.datetime
    ) -> None:
        """The state machine. Only ever fed by an authenticated lookup."""
        current = transaction.status
        fields: dict[str, Any] = {}
        if result.raw_status is not None:
            fields["provider_status"] = result.raw_status

        # Control 4: the provider must describe OUR payment.
        if result.amount is not None and (
            result.amount != Decimal(transaction.amount)
            or (result.currency or transaction.currency) != transaction.currency
        ):
            await self._set_status(
                transaction,
                CollectionStatus.REQUIRES_REVIEW,
                actor_id=None,
                message="The provider reported a different amount or currency for this payment.",
                **fields,
            )
            return

        status = result.status
        if status is CollectionStatus.COMPLETED:
            if current == CollectionStatus.COMPLETED.value:
                return
            late_success_allowed = (
                current == CollectionStatus.FAILED.value
                and transaction.provider_resultcode == EXPIRED_CODE
                and transaction.failed_at is not None
                and now - transaction.failed_at <= LATE_SUCCESS_WINDOW
            )
            if current in _TERMINAL and not late_success_allowed:
                await self._set_status(
                    transaction,
                    CollectionStatus.REQUIRES_REVIEW,
                    actor_id=None,
                    message="The provider reported success after a final failure.",
                    **fields,
                )
                return
            await self._set_status(
                transaction, CollectionStatus.COMPLETED, actor_id=None, message=None, **fields
            )
            return

        if status in (CollectionStatus.FAILED, CollectionStatus.CANCELLED):
            if current == CollectionStatus.COMPLETED.value:
                await self._set_status(
                    transaction,
                    CollectionStatus.REQUIRES_REVIEW,
                    actor_id=None,
                    message="The provider reported a failure after a success.",
                    **fields,
                )
                return
            if current in _TERMINAL:
                if fields:
                    await self.repo.update(transaction, **fields)
                return
            await self._set_status(
                transaction,
                CollectionStatus.FAILED,
                actor_id=None,
                message=result.message,
                provider_resultcode=result.failure_code,
                **fields,
            )
            return

        if status is CollectionStatus.REQUIRES_REVIEW:  # e.g. reversed
            await self._set_status(
                transaction,
                CollectionStatus.REQUIRES_REVIEW,
                actor_id=None,
                message="The provider reversed this payment.",
                **fields,
            )
            return

        if status in (CollectionStatus.PENDING, CollectionStatus.INPROGRESS):
            if current in _TERMINAL or current == CollectionStatus.REQUIRES_REVIEW.value:
                return
            if now - transaction.created_at > STALE_AFTER:
                await self._set_status(
                    transaction,
                    CollectionStatus.REQUIRES_REVIEW,
                    actor_id=None,
                    message="Still unresolved long after the provider should have closed it.",
                    **fields,
                )
                return
            await self._set_status(transaction, status, actor_id=None, **fields)
            return

        # AMBIGUOUS: an answer we don't understand changes nothing final.
        logger.warning(
            "tenant_gateway_collections.unrecognized_status",
            transaction_id=str(transaction.id),
            provider_status=result.raw_status,
        )
        if fields:
            await self.repo.update(transaction, **fields)

    async def list_reconcilable(self) -> list[Transaction]:
        """Rows the sweep should ask about: anything still waiting (or
        flagged for review) in the last 48 hours, plus `expired` failures
        still inside the provider's 24-hour late-success window."""
        now = _now()
        stmt = select(Transaction).where(
            Transaction.payment_provider.in_(TENANT_GATEWAY_PAYMENT_PROVIDERS),
            Transaction.gateway_id.is_not(None),
            or_(
                and_(
                    Transaction.status.in_([*_WAITING, CollectionStatus.REQUIRES_REVIEW.value]),
                    Transaction.created_at >= now - dt.timedelta(hours=48),
                ),
                and_(
                    Transaction.status == CollectionStatus.FAILED.value,
                    Transaction.provider_resultcode == EXPIRED_CODE,
                    Transaction.failed_at >= now - LATE_SUCCESS_WINDOW,
                ),
            ),
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def handle_webhook_signal(
        self, *, gateway: TenantPaymentGateway, provider_reference: str | None
    ) -> None:
        """A verified webhook names one of this gateway's payments: look it
        up with the provider (never trusting the webhook's own claims).
        Failures are logged; the sweep will try again."""
        if not provider_reference:
            return
        result = await self.db.execute(
            select(Transaction)
            .where(
                Transaction.tenant_id == gateway.tenant_id,
                Transaction.gateway_id == gateway.id,
                Transaction.provider_reference == provider_reference,
            )
            .with_for_update()
        )
        transaction = result.scalar_one_or_none()
        if transaction is None:
            return
        try:
            await self.query_and_apply(transaction)
        except Exception as exc:  # noqa: BLE001 — the webhook ack must not depend on this
            logger.warning(
                "tenant_gateway_collections.webhook_lookup_failed",
                transaction_id=str(transaction.id),
                error_type=type(exc).__name__,
            )
