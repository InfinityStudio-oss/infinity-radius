"""Platform subscription scheduler (Celery beat, every 5 minutes): trial and
subscription expiry transitions, reminders (3/1/0 days for trials, 7/3/1/0
for paid periods) and the email notice outbox.

Never depends on a user logging in. Like the other sweeps, the worker holds
no provider credentials: it asks web's internal route to do the work. Only
on a deployment without the internal route (local development) does it run
in-process. Every step is idempotent (unique dedupe keys, status written
only when it changes), so overlapping or repeated runs are harmless.
"""

import asyncio

import structlog

from app.core.celery_app import celery_app
from app.db.session import AsyncSessionLocal
from app.integrations.internal_web.client import (
    InternalWebClient,
    InternalWebError,
    InternalWebNotConfiguredError,
    InternalWebTransportError,
)
from app.services.platform_subscriptions import run_scheduler

logger = structlog.get_logger("tasks.platform_subscriptions")


async def _run() -> dict[str, object]:
    try:
        client = InternalWebClient()
    except InternalWebNotConfiguredError:
        async with AsyncSessionLocal() as db:
            return dict(await run_scheduler(db))
    async with client:
        try:
            return await client.run_platform_subscription_tick()
        except (InternalWebError, InternalWebTransportError):
            logger.warning("platform_subscriptions.tick_failed")
            return {}


@celery_app.task(name="infinity_radius.platform_subscriptions_tick")  # type: ignore[untyped-decorator]
def platform_subscriptions_tick() -> dict[str, object]:
    return asyncio.run(_run())
