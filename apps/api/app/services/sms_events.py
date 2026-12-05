"""Automatic SMS triggers. Each runs AFTER the business transaction has
committed, in its own session, and swallows every error: a customer must
never lose access (or be told a payment failed) because an SMS could not
be sent. With SMS off — the default — these do nothing at all."""

from uuid import UUID

import structlog
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.models.finance import Transaction
from app.models.network import Customer, Package, Subscription
from app.services.sms import SmsService
from app.services.sms_templates import format_amount, format_expiry

logger = structlog.get_logger("services.sms_events")


async def notify_payment_activated(*, transaction_id: UUID) -> None:
    if not get_settings().sms_enabled:
        return
    try:
        async with AsyncSessionLocal() as db:
            tx = (
                await db.execute(select(Transaction).where(Transaction.id == transaction_id))
            ).scalar_one()
            if tx.customer_id is None or tx.subscription_id is None:
                return
            customer = (
                await db.execute(select(Customer).where(Customer.id == tx.customer_id))
            ).scalar_one()
            sub = (
                await db.execute(select(Subscription).where(Subscription.id == tx.subscription_id))
            ).scalar_one()
            package = (
                await db.execute(select(Package).where(Package.id == sub.package_id))
            ).scalar_one()
            service = SmsService(db)
            settings_row = await service._settings(tx.tenant_id)
            lang = settings_row.default_language if settings_row else "sw"
            await service.notify(
                tenant_id=tx.tenant_id,
                event="payment_successful",
                phone=customer.phone,
                language=lang,
                idempotency_key=str(transaction_id),
                values={
                    "amount": format_amount(tx.amount),
                    "package": package.name,
                    "expiry": format_expiry(sub.expires_at, lang),
                },
            )
            await db.commit()
    except Exception:  # noqa: BLE001 — never let an SMS problem surface
        logger.warning("sms_events.payment_activated_failed", exc_info=True)


async def notify_subscription_activated(*, tenant_id: UUID, subscription_id: UUID) -> None:
    if not get_settings().sms_enabled:
        return
    try:
        async with AsyncSessionLocal() as db:
            sub = (
                await db.execute(
                    select(Subscription).where(
                        Subscription.id == subscription_id, Subscription.tenant_id == tenant_id
                    )
                )
            ).scalar_one()
            customer = (
                await db.execute(select(Customer).where(Customer.id == sub.customer_id))
            ).scalar_one()
            package = (
                await db.execute(select(Package).where(Package.id == sub.package_id))
            ).scalar_one()
            service = SmsService(db)
            settings_row = await service._settings(tenant_id)
            lang = settings_row.default_language if settings_row else "sw"
            await service.notify(
                tenant_id=tenant_id,
                event="subscription_activated",
                phone=customer.phone,
                language=lang,
                idempotency_key=str(subscription_id),
                values={"package": package.name, "expiry": format_expiry(sub.expires_at, lang)},
            )
            await db.commit()
    except Exception:  # noqa: BLE001
        logger.warning("sms_events.subscription_activated_failed", exc_info=True)


async def notify_pppoe_account_created(*, tenant_id: UUID, account_id: UUID) -> None:
    """Tells a new PPPoE subscriber their username and package. NEVER the
    password: that is handed over in person (or by the tenant's own
    channel) from the one-time reveal on the dashboard."""
    if not get_settings().sms_enabled:
        return
    from app.models.network import PppoeAccount

    try:
        async with AsyncSessionLocal() as db:
            account = (
                await db.execute(
                    select(PppoeAccount).where(
                        PppoeAccount.id == account_id, PppoeAccount.tenant_id == tenant_id
                    )
                )
            ).scalar_one()
            customer = (
                await db.execute(select(Customer).where(Customer.id == account.customer_id))
            ).scalar_one()
            package = (
                await db.execute(select(Package).where(Package.id == account.package_id))
            ).scalar_one()
            service = SmsService(db)
            settings_row = await service._settings(tenant_id)
            lang = settings_row.default_language if settings_row else "sw"
            await service.notify(
                tenant_id=tenant_id,
                event="pppoe_account_created",
                phone=customer.phone,
                language=lang,
                values={
                    "username": account.username,
                    "package": package.name,
                    "expiry": format_expiry(account.expires_at, lang),
                },
                idempotency_key=str(account_id),
                explicit=True,
            )
            await db.commit()
    except Exception:  # noqa: BLE001
        logger.warning("sms_events.pppoe_account_created_failed", exc_info=True)
