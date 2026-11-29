"""Infinity AI usage controls and metrics.

* Kill switch: AI_ENABLED (platform) and ai_tenant_settings.enabled.
* Daily allowances per user and per tenant are counted from
  ai_usage_events in the database — authoritative, and still enforced if
  Redis is down (a cost cap must not fail open).
* A short burst limit per user (and per IP for the customer assistant)
  uses Redis and fails open, like the API-wide limiter.
* Metrics rows never contain prompt or answer text.
"""

import datetime as dt
import time
from typing import Any
from uuid import UUID

import redis.asyncio as redis_asyncio
import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ApiError
from app.models.ai import AITenantSettings, AIUsageEvent
from app.services.ai.registry import provider_configured

logger = structlog.get_logger("app.ai.usage")

_COUNTED = ("success", "error")


class AIUnavailableError(ApiError):
    def __init__(self, code: str = "ai_unavailable") -> None:
        super().__init__(
            code=code,
            message=(
                "Infinity AI is temporarily unavailable. Your Infinity Billing services are not "
                "affected."
            ),
            status_code=503,
        )


class AIDisabledError(ApiError):
    def __init__(self) -> None:
        super().__init__(
            code="ai_disabled",
            message="Infinity AI is turned off for this account.",
            status_code=403,
        )


class AIRateLimitedError(ApiError):
    def __init__(self, scope: str, retry_after: int) -> None:
        super().__init__(
            code="ai_rate_limited",
            message="You've reached the Infinity AI limit for now. Please try again later.",
            status_code=429,
            retry_after_seconds=retry_after,
        )
        self.limit_scope = scope


_redis: redis_asyncio.Redis | None = None


def _client() -> redis_asyncio.Redis:
    global _redis
    if _redis is None:
        _redis = redis_asyncio.from_url(str(get_settings().redis_url))  # type: ignore[no-untyped-call]
    return _redis


async def _burst_ok(key: str, limit: int, window: int) -> bool:
    try:
        client = _client()
        bucket = int(time.time() // window)
        full = f"ai:burst:{key}:{bucket}"
        count = await client.incr(full)
        if count == 1:
            await client.expire(full, window)
        return bool(count <= limit)
    except Exception:  # noqa: BLE001 — burst limiter fails open; daily caps still apply
        logger.warning("ai.burst_limiter_unavailable", exc_info=True)
        return True


def platform_enabled() -> bool:
    return get_settings().ai_enabled and provider_configured()


async def tenant_settings(db: AsyncSession, tenant_id: UUID | None) -> AITenantSettings | None:
    if tenant_id is None:
        return None
    return await db.get(AITenantSettings, tenant_id)


async def tenant_enabled(db: AsyncSession, tenant_id: UUID | None) -> bool:
    row = await tenant_settings(db, tenant_id)
    return row is None or row.enabled


def _day_start() -> dt.datetime:
    now = dt.datetime.now(dt.UTC)
    return dt.datetime.combine(now.date(), dt.time.min, tzinfo=dt.UTC)


def _seconds_to_midnight() -> int:
    return int((_day_start() + dt.timedelta(days=1) - dt.datetime.now(dt.UTC)).total_seconds())


async def used_today(
    db: AsyncSession, *, user_id: UUID | None = None, tenant_id: UUID | None = None
) -> int:
    where = [AIUsageEvent.created_at >= _day_start(), AIUsageEvent.status.in_(_COUNTED)]
    if user_id is not None:
        where.append(AIUsageEvent.user_id == user_id)
    if tenant_id is not None:
        where.append(AIUsageEvent.tenant_id == tenant_id)
    return int(
        (
            await db.execute(select(func.count()).select_from(AIUsageEvent).where(*where))
        ).scalar_one()
    )


async def tenant_daily_limit(db: AsyncSession, tenant_id: UUID | None) -> int | None:
    if tenant_id is None:
        return None
    row = await tenant_settings(db, tenant_id)
    if row is not None and row.daily_message_limit is not None:
        return row.daily_message_limit
    return get_settings().ai_daily_messages_per_tenant


async def enforce_operator_limits(
    db: AsyncSession, *, user_id: UUID, tenant_id: UUID | None
) -> None:
    settings = get_settings()
    if not await _burst_ok(f"user:{user_id}", settings.ai_burst_per_user_per_minute, 60):
        raise AIRateLimitedError("burst", 60)
    if await used_today(db, user_id=user_id) >= settings.ai_daily_messages_per_user:
        raise AIRateLimitedError("user_daily", _seconds_to_midnight())
    limit = await tenant_daily_limit(db, tenant_id)
    if limit is not None and await used_today(db, tenant_id=tenant_id) >= limit:
        raise AIRateLimitedError("tenant_daily", _seconds_to_midnight())


async def enforce_customer_limits(*, client_ip: str) -> None:
    settings = get_settings()
    if not await _burst_ok(f"ip:{client_ip}", settings.customer_ai_per_ip_per_hour, 3600):
        raise AIRateLimitedError("ip_hourly", 3600)


async def record_usage(
    db: AsyncSession,
    *,
    tenant_id: UUID | None,
    user_id: UUID | None,
    scope: str,
    status: str,
    error_code: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    latency_ms: int | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    tool_calls: int = 0,
) -> None:
    db.add(
        AIUsageEvent(
            tenant_id=tenant_id,
            user_id=user_id,
            scope=scope,
            status=status,
            error_code=error_code,
            provider=provider,
            model=model,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            tool_calls=tool_calls,
        )
    )
    await db.flush()


async def provider_health_summary(db: AsyncSession) -> dict[str, Any]:
    settings = get_settings()
    since = dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)
    rows = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(AIUsageEvent.status == "error"),
                func.avg(AIUsageEvent.latency_ms).filter(AIUsageEvent.status == "success"),
                func.coalesce(func.sum(AIUsageEvent.input_tokens), 0),
                func.coalesce(func.sum(AIUsageEvent.output_tokens), 0),
            ).where(AIUsageEvent.created_at >= since, AIUsageEvent.status.in_(_COUNTED))
        )
    ).one()
    total, errors, avg_latency, tokens_in, tokens_out = rows
    last_success = (
        await db.execute(
            select(func.max(AIUsageEvent.created_at)).where(AIUsageEvent.status == "success")
        )
    ).scalar_one()
    error_rate = (errors / total) if total else 0.0

    if not settings.ai_enabled:
        status = "disabled"
    elif not provider_configured():
        status = "not_configured"
    elif total == 0:
        status = "no_recent_traffic"
    elif error_rate >= 0.5 and (
        last_success is None or last_success < dt.datetime.now(dt.UTC) - dt.timedelta(minutes=15)
    ):
        status = "offline"
    elif error_rate > 0.1:
        status = "degraded"
    else:
        status = "healthy"
    return {
        "status": status,
        "provider": settings.ai_provider,
        "model": settings.ai_model,
        "enabled": settings.ai_enabled,
        "configured": provider_configured(),
        "customer_assistant_enabled": settings.customer_ai_enabled,
        "requests_last_hour": int(total),
        "errors_last_hour": int(errors),
        "error_rate_last_hour": round(error_rate, 3),
        "avg_latency_ms_last_hour": int(avg_latency) if avg_latency is not None else None,
        "tokens_last_hour": {"input": int(tokens_in), "output": int(tokens_out)},
        "last_successful_request_at": last_success.isoformat() if last_success else None,
    }
