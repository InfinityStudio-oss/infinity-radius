"""Platform SMS delivery (app/services/platform_sms.py).

deliver_platform_sms: handed one notification id right after the business
transaction commits. sweep_platform_sms (beat, every minute): picks up
due retries and any notification whose hand-off was lost (Redis down at
commit time, worker restart).

Like reconciliation, the worker does not hold the platform's SMS
credentials: it asks web's HMAC-authenticated internal route to send.
Only on a deployment with no internal web route configured (local
development) does it send in-process. Both paths call the same
PlatformSmsService.deliver, which locks the row and reuses the provider
Idempotency-Key, so running it twice for one notification sends once.
"""

import asyncio
from uuid import UUID

import structlog

from app.core.celery_app import celery_app
from app.db.session import AsyncSessionLocal
from app.integrations.internal_web.client import (
    InternalWebClient,
    InternalWebError,
    InternalWebNotConfiguredError,
    InternalWebTransportError,
)
from app.services.platform_sms import PlatformSmsService

logger = structlog.get_logger("tasks.platform_sms")


async def _deliver_local(ids: list[UUID]) -> None:
    for notification_id in ids:
        async with AsyncSessionLocal() as db:
            try:
                await PlatformSmsService(db).deliver(notification_id)
                await db.commit()
            except Exception:  # noqa: BLE001 — one bad row never stops the rest
                await db.rollback()
                logger.warning("platform_sms.deliver_failed", notification_id=str(notification_id))


async def _deliver_many(ids: list[UUID]) -> int:
    if not ids:
        return 0
    try:
        client = InternalWebClient()
    except InternalWebNotConfiguredError:
        await _deliver_local(ids)
        return len(ids)
    async with client:
        for notification_id in ids:
            try:
                await client.deliver_platform_sms(notification_id=notification_id)
            except (InternalWebError, InternalWebTransportError):
                # Left QUEUED: the next sweep tries again.
                logger.warning(
                    "platform_sms.internal_deliver_failed", notification_id=str(notification_id)
                )
    return len(ids)


async def _sweep() -> int:
    async with AsyncSessionLocal() as db:
        ids = await PlatformSmsService(db).due_ids()
    return await _deliver_many(ids)


@celery_app.task(name="infinity_radius.deliver_platform_sms")  # type: ignore[untyped-decorator]
def deliver_platform_sms(notification_id: str) -> int:
    return asyncio.run(_deliver_many([UUID(notification_id)]))


@celery_app.task(name="infinity_radius.sweep_platform_sms")  # type: ignore[untyped-decorator]
def sweep_platform_sms() -> int:
    return asyncio.run(_sweep())
