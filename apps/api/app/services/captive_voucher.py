"""Voucher redemption from the public captive portal.

Reuses VoucherService.redeem — the same row-locked, single-transaction
redemption staff use — and adds only what an anonymous caller needs:

* SCOPE. The tenant comes from the captive session's router, never from
  the request, and the voucher lookup is filtered by that tenant. A code
  from another tenant is indistinguishable from a code that doesn't exist.
* ABUSE. Every attempt (good or bad) is counted per session, per phone and
  per router before any lookup happens. Codes are 10 random characters
  from 36, so the limits make guessing hopeless.
* NO REUSE. A USED voucher never grants new access. The one exception is
  the SAME phone asking again while the access it already bought is still
  live: that re-issues the same login (needed when the first login form
  never reached the router) and creates nothing.
* HONEST STATES. Access is reported "active" only after RADIUS
  provisioning actually succeeded. Provisioning runs AFTER the redemption
  commits, so a FreeRADIUS outage cannot un-redeem a voucher or leave a
  half-written subscription; it is reported as "activation_failed" and the
  same phone + code can retry.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import PackageStatus, SubscriptionStatus, VoucherStatus
from app.core.errors import DomainValidationError
from app.core.phone import normalize_tz_phone
from app.models.network import Customer, Package, Subscription, VoucherBatch
from app.repositories.billing import OfflineVoucherRepository
from app.schemas.captive_voucher import CaptiveVoucherRedeemResult
from app.services.audit import write_audit_log
from app.services.captive_rate_limit import CaptiveRateLimiter
from app.services.captive_session import CaptivePortalSessionService, CaptiveSessionError
from app.services.customers import CustomerService
from app.services.radius_provisioning import provision_access
from app.services.radius_sync import derive_radius_password
from app.services.sms_events import notify_subscription_activated
from app.services.subscriptions import SubscriptionService
from app.services.vouchers import VoucherService

logger = structlog.get_logger("services.captive_voucher")

_INVALID = "This voucher code is not valid. Check the code and try again."
_USED = "This voucher has already been used."


def normalize_voucher_code(raw: str) -> str:
    """Upper-cases and strips spaces/dashes customers add when typing a
    printed code. Codes are generated from A-Z0-9 (+ an optional prefix)."""
    return "".join(ch for ch in raw.upper() if ch.isalnum())[:40]


@dataclass(frozen=True)
class _Redeemed:
    subscription_id: UUID
    customer_phone: str
    package_id: UUID
    reused: bool


class CaptiveVoucherService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def redeem(
        self, *, intent_token: str, code: str, phone: str
    ) -> CaptiveVoucherRedeemResult:
        session_service = CaptivePortalSessionService(self.db)
        try:
            session = await session_service.resolve(intent_token=intent_token)
        except CaptiveSessionError:
            return CaptiveVoucherRedeemResult(
                status="session_expired",
                message="This session has expired. Please start again.",
            )

        try:
            normalized_phone = normalize_tz_phone(phone)
        except ValueError as exc:
            raise DomainValidationError("Enter a valid Tanzanian mobile number") from exc
        normalized_code = normalize_voucher_code(code)

        decision = await CaptiveRateLimiter().check_voucher(
            session_id=session.id, phone=normalized_phone, router_id=session.router_id
        )
        if not decision.allowed:
            await write_audit_log(
                self.db,
                tenant_id=session.tenant_id,
                actor_id=None,
                action="captive_portal.voucher_rate_limited",
                target_type="captive_session",
                target_id=session.id,
                metadata={"dimension": decision.dimension},
            )
            await self.db.commit()
            return CaptiveVoucherRedeemResult(
                status="rate_limited",
                message="Too many voucher attempts. Please wait a few minutes and try again.",
            )

        if len(normalized_code) < 6:
            return await self._reject(session.tenant_id, session.id, "malformed")

        outcome = await self._redeem_locked(
            tenant_id=session.tenant_id,
            code=normalized_code,
            phone=normalized_phone,
        )
        if isinstance(outcome, str):
            return await self._reject(session.tenant_id, session.id, outcome)

        if not outcome.reused:
            await session_service.consume(session=session)
        await self.db.commit()
        return await self._provision(tenant_id=session.tenant_id, redeemed=outcome)

    async def _reject(
        self, tenant_id: UUID, session_id: UUID, reason: str
    ) -> CaptiveVoucherRedeemResult:
        await self.db.rollback()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=None,
            action="captive_portal.voucher_rejected",
            target_type="captive_session",
            target_id=session_id,
            # The reason only — never the attempted code.
            metadata={"reason": reason},
        )
        await self.db.commit()
        return CaptiveVoucherRedeemResult(
            status="used" if reason == "used" else "invalid",
            message=_USED if reason == "used" else _INVALID,
        )

    async def _redeem_locked(
        self, *, tenant_id: UUID, code: str, phone: str
    ) -> _Redeemed | str:
        """Returns what was redeemed, or a rejection reason. Runs inside the
        caller's transaction with the voucher row locked."""
        voucher = await OfflineVoucherRepository(self.db).get_by_code_for_update(
            tenant_id=tenant_id, code=code
        )
        if voucher is None:
            return "not_found"

        if voucher.status == VoucherStatus.USED:
            return await self._reissue_if_same_holder(
                tenant_id=tenant_id,
                customer_id=voucher.redeemed_by_customer_id,
                subscription_id=voucher.redeemed_subscription_id,
                phone=phone,
            )
        if voucher.status != VoucherStatus.UNUSED:
            return "not_redeemable"

        batch = (
            await self.db.execute(
                select(VoucherBatch).where(
                    VoucherBatch.id == voucher.batch_id, VoucherBatch.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        package = (
            await self.db.execute(
                select(Package).where(
                    Package.id == batch.package_id, Package.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none() if batch is not None else None
        if package is None or package.status != PackageStatus.ACTIVE:
            return "package_unavailable"

        customer = await CustomerService(self.db).get_or_create_by_phone(
            tenant_id=tenant_id, phone=phone
        )
        _voucher, subscription = await VoucherService(self.db).redeem(
            tenant_id=tenant_id, actor_id=None, code=code, customer_id=customer.id
        )
        # A "first use" package starts now: redeeming on the hotspot IS the
        # first use. An "immediate" one was already activated by redeem().
        if subscription.status == SubscriptionStatus.PENDING:
            subscription = await SubscriptionService(self.db).activate(
                tenant_id=tenant_id, actor_id=None, subscription_id=subscription.id
            )
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=None,
            action="captive_portal.voucher_redeemed",
            target_type="subscription",
            target_id=subscription.id,
        )
        return _Redeemed(
            subscription_id=subscription.id,
            customer_phone=customer.phone,
            package_id=package.id,
            reused=False,
        )

    async def _reissue_if_same_holder(
        self,
        *,
        tenant_id: UUID,
        customer_id: UUID | None,
        subscription_id: UUID | None,
        phone: str,
    ) -> _Redeemed | str:
        if customer_id is None or subscription_id is None:
            return "used"
        customer = (
            await self.db.execute(
                select(Customer).where(Customer.id == customer_id, Customer.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        subscription = (
            await self.db.execute(
                select(Subscription).where(
                    Subscription.id == subscription_id, Subscription.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if customer is None or subscription is None or customer.phone != phone:
            return "used"
        still_live = subscription.status == SubscriptionStatus.ACTIVE and (
            subscription.expires_at is None or subscription.expires_at > datetime.now(UTC)
        )
        if not still_live:
            return "used"
        return _Redeemed(
            subscription_id=subscription.id,
            customer_phone=customer.phone,
            package_id=subscription.package_id,
            reused=True,
        )

    async def _provision(
        self, *, tenant_id: UUID, redeemed: _Redeemed
    ) -> CaptiveVoucherRedeemResult:
        subscription = (
            await self.db.execute(
                select(Subscription).where(Subscription.id == redeemed.subscription_id)
            )
        ).scalar_one()
        package = (
            await self.db.execute(select(Package).where(Package.id == redeemed.package_id))
        ).scalar_one()
        common = {
            "package_name": package.name,
            "expires_at": subscription.expires_at,
            "duration_minutes": package.duration_minutes,
        }
        try:
            await provision_access(
                customer_phone=redeemed.customer_phone,
                package_id=package.id,
                radius_password=derive_radius_password(subscription.id),
                download_speed_kbps=package.download_speed_kbps,
                upload_speed_kbps=package.upload_speed_kbps,
                session_timeout_seconds=(
                    package.duration_minutes * 60 if package.duration_minutes else None
                ),
                simultaneous_sessions=package.simultaneous_sessions,
            )
        except Exception as exc:  # noqa: BLE001 — any provisioning failure is retryable
            logger.warning(
                "captive_voucher.provisioning_failed",
                subscription_id=str(subscription.id),
                error=type(exc).__name__,
            )
            await write_audit_log(
                self.db,
                tenant_id=tenant_id,
                actor_id=None,
                action="captive_portal.voucher_activation_failed",
                target_type="subscription",
                target_id=subscription.id,
                metadata={"retryable": True},
            )
            await self.db.commit()
            return CaptiveVoucherRedeemResult(
                status="activation_failed",
                message=(
                    "Your voucher is valid and has been applied, but we could not switch on "
                    "your access yet. Try again in a moment with the same code and number."
                ),
                **common,
            )
        if not redeemed.reused:
            # Best-effort, never raises; off unless the tenant enabled it.
            await notify_subscription_activated(
                tenant_id=tenant_id, subscription_id=subscription.id
            )
        return CaptiveVoucherRedeemResult(
            status="active",
            message="You are connected. Enjoy your internet.",
            login_username=redeemed.customer_phone,
            login_password=derive_radius_password(subscription.id),
            **common,
        )
