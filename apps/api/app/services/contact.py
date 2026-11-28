"""Delivers public website contact-form enquiries to the team inbox.

Unauthenticated and therefore an obvious spam target, so it is guarded by:

    honeypot   an invisible field only bots fill; tripping it returns the
               normal success response but nothing is sent, so a bot
               learns nothing about why
    per-email  a fixed-window cap per sender address (hashed in the Redis
               key — the address itself is never stored)
    global     a ceiling across all senders, bounding the worst case even
               when a sender rotates addresses

The global IP rate-limit middleware still applies underneath. Like the
other limiters, Redis failures FAIL OPEN — losing a real enquiry because
the cache hiccupped is worse than an occasional extra email.

Unlike onboarding emails, a failed send is surfaced to the visitor: the
whole point of the request is the email, so the form must never claim it
was sent when it was not.
"""

import hashlib
import time

import redis.asyncio as redis_asyncio
import structlog
from fastapi import status

from app.core.config import get_settings
from app.core.errors import ApiError, RateLimitedError
from app.integrations.resend.service import ResendEmailService
from app.schemas.contact import ContactInquiryRequest

logger = structlog.get_logger("services.contact")


class ContactDeliveryError(ApiError):
    def __init__(self) -> None:
        super().__init__(
            code="contact_unavailable",
            message=(
                "We couldn't send your message right now. Please email "
                f"{get_settings().contact_inbox_email} directly."
            ),
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


def _optional(value: str | None) -> str | None:
    return value or None


class ContactService:
    def __init__(self, email_service: ResendEmailService | None = None) -> None:
        self._email_service = email_service
        self._redis: redis_asyncio.Redis | None = None

    def _get_client(self) -> redis_asyncio.Redis:
        if self._redis is None:
            self._redis = redis_asyncio.from_url(  # type: ignore[no-untyped-call]
                str(get_settings().redis_url)
            )
        return self._redis

    async def _hit(self, *, key: str, limit: int, window: int) -> bool:
        """True if this hit is within the limit. Fails open on any Redis error."""
        try:
            client = self._get_client()
            count = await client.incr(key)
            if count == 1:
                await client.expire(key, window)
            return bool(count <= limit)
        except Exception:  # noqa: BLE001 — never let Redis drop a real enquiry
            logger.warning("contact_rate_limit.backend_unavailable", exc_info=True)
            return True

    async def _enforce_limits(self, *, email: str) -> None:
        settings = get_settings()
        window = max(settings.contact_rate_limit_window_seconds, 1)
        now = int(time.time())
        bucket = now // window
        retry_after = window - (now % window)
        sender = hashlib.sha256(email.lower().encode()).hexdigest()[:32]

        if not await self._hit(
            key=f"contact:email:{sender}:{bucket}",
            limit=settings.contact_rate_limit_per_email,
            window=window,
        ):
            logger.info("contact.rate_limited", dimension="email")
            raise RateLimitedError(
                "You've already sent us a few messages. We'll get back to you soon.",
                retry_after_seconds=retry_after,
            )
        if not await self._hit(
            key=f"contact:global:{bucket}",
            limit=settings.contact_rate_limit_global,
            window=window,
        ):
            logger.warning("contact.rate_limited", dimension="global")
            raise RateLimitedError(
                "We're receiving a lot of messages right now. Please try again later "
                f"or email {settings.contact_inbox_email} directly.",
                retry_after_seconds=retry_after,
            )

    async def submit(self, payload: ContactInquiryRequest) -> None:
        if payload.website:
            logger.info("contact.honeypot_tripped")
            return

        email = str(payload.email)
        await self._enforce_limits(email=email)

        service = self._email_service or ResendEmailService()
        result = await service.send_contact_inquiry(
            to=get_settings().contact_inbox_email,
            name=payload.name,
            email=email,
            business=_optional(payload.business),
            phone=_optional(payload.phone),
            business_type=_optional(payload.business_type),
            message=payload.message,
        )
        if not result.sent:
            logger.error("contact.delivery_failed", error=result.error_message)
            raise ContactDeliveryError()
        logger.info("contact.delivered", provider_message_id=result.provider_message_id)
