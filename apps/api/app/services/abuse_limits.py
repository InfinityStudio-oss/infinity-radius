"""Per-flow abuse limits for endpoints the global per-IP limiter can't
protect well on its own: account creation, verification emails, SMS test
sends (real messages, real cost) and provider credential checks (calls to
a third party on every click).

Fixed windows in Redis, like app/services/captive_rate_limit.py, and the
same rule: FAIL OPEN. If Redis is unreachable the request is allowed and
a warning is logged, so a cache outage never blocks sign-up or payments.

Keys never contain a raw email address: it's hashed, so Redis holds no
personal data.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass

import redis.asyncio as redis_asyncio
import structlog

from app.core.config import get_settings
from app.core.errors import RateLimitedError

logger = structlog.get_logger("app.abuse_limits")


@dataclass(frozen=True)
class Limit:
    name: str
    limit: int
    window_seconds: int


# Sign-up: a handful of real attempts per person; bots get stopped early.
SIGNUP_PER_IP = Limit("signup:ip", 10, 3600)
SIGNUP_PER_EMAIL = Limit("signup:email", 5, 3600)
# Verification email resends: also stops someone mail-bombing a victim.
RESEND_PER_IP = Limit("resend:ip", 10, 3600)
RESEND_PER_EMAIL = Limit("resend:email", 3, 3600)
# SMS test sends cost the tenant real money.
SMS_TEST_PER_TENANT = Limit("smstest:tenant", 10, 3600)
# The platform's own SMS account: test sends and manual "Retry SMS" on a
# failed notification, across all Super Admins.
PLATFORM_SMS_TEST = Limit("smstest:platform", 10, 3600)
PLATFORM_SMS_RESEND = Limit("smsresend:platform", 20, 3600)
# Platform subscription STK pushes: each one rings the payer's phone.
PLATFORM_SUBSCRIPTION_PAY_PER_TENANT = Limit("subpay:tenant", 10, 3600)
# Credential checks call the provider every time.
GATEWAY_VERIFY_PER_GATEWAY = Limit("gwverify:gateway", 20, 3600)

_client: redis_asyncio.Redis | None = None


def _redis() -> redis_asyncio.Redis:
    global _client
    if _client is None:
        _client = redis_asyncio.from_url(str(get_settings().redis_url))  # type: ignore[no-untyped-call]
    return _client


def email_key(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()[:32]


async def _hit(limit: Limit, subject: str) -> bool:
    bucket = int(time.time() // limit.window_seconds)
    key = f"abuse:{limit.name}:{subject}:{bucket}"
    try:
        client = _redis()
        count = await client.incr(key)
        if count == 1:
            await client.expire(key, limit.window_seconds)
        return bool(count <= limit.limit)
    except Exception:  # noqa: BLE001 — fail open, never block on a cache outage
        logger.warning("abuse_limit.backend_unavailable", limit=limit.name, exc_info=True)
        return True


async def enforce(*checks: tuple[Limit, str], message: str) -> None:
    """Counts one attempt against every (limit, subject) pair; raises 429 if
    any is over. Every pair is counted, so splitting attempts across
    dimensions doesn't buy extra budget."""
    if not get_settings().abuse_limits_enabled:
        return
    exceeded: Limit | None = None
    for limit, subject in checks:
        if not await _hit(limit, subject) and exceeded is None:
            exceeded = limit
    if exceeded is not None:
        logger.info("abuse_limit.rejected", limit=exceeded.name)
        raise RateLimitedError(message, retry_after_seconds=exceeded.window_seconds)
