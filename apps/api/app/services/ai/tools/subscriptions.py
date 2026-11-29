"""Subscriptions, packages and vouchers. Mirrors their GET endpoints
(any tenant staff)."""

import datetime as dt
from typing import Any

from pydantic import Field
from sqlalchemy import select

from app.core.enums import SubscriptionStatus
from app.core.roles import TENANT_STAFF_ROLES
from app.models.network import Customer, OfflineVoucher, Package, Subscription
from app.services.ai.security import mask_phone
from app.services.ai.tool_registry import AITool, NoArgs, ToolArgs, ToolContext, register
from app.services.ai.tools import full_name, money, when


class ExpiringArgs(ToolArgs):
    within_hours: int = Field(default=168, ge=1, le=720, description="Look-ahead window in hours.")
    include_recently_expired: bool = Field(
        default=False,
        description=(
            "Also list subscriptions that expired in the last 7 days (closest thing to 'overdue')."
        ),
    )
    limit: int = Field(default=15, ge=1, le=20)


class VoucherArgs(ToolArgs):
    code: str = Field(min_length=4, max_length=40, description="The voucher code.")


def _sub_row(sub: Subscription, customer: Customer, package: str) -> dict[str, Any]:
    return {
        "customer": full_name(customer.first_name, customer.last_name) or customer.customer_number,
        "customer_number": customer.customer_number,
        "phone": mask_phone(customer.phone),
        "package": package,
        "status": sub.status,
        "expires_at": when(sub.expires_at),
    }


async def _expiring(ctx: ToolContext, args: ExpiringArgs) -> dict[str, Any]:
    now = dt.datetime.now(dt.UTC)
    base = (
        select(Subscription, Customer, Package.name)
        .join(Customer, Customer.id == Subscription.customer_id)
        .join(Package, Package.id == Subscription.package_id)
        .where(Subscription.tenant_id == ctx.tenant_id, Subscription.expires_at.is_not(None))
    )
    upcoming = await ctx.db.execute(
        base.where(
            Subscription.status == SubscriptionStatus.ACTIVE.value,
            Subscription.expires_at >= now,
            Subscription.expires_at < now + dt.timedelta(hours=args.within_hours),
        )
        .order_by(Subscription.expires_at)
        .limit(args.limit)
    )
    data: dict[str, Any] = {
        "within_hours": args.within_hours,
        "expiring": [_sub_row(s, c, p) for s, c, p in upcoming.all()],
    }
    if args.include_recently_expired:
        expired = await ctx.db.execute(
            base.where(
                Subscription.expires_at < now,
                Subscription.expires_at >= now - dt.timedelta(days=7),
            )
            .order_by(Subscription.expires_at.desc())
            .limit(args.limit)
        )
        data["expired_last_7_days"] = [_sub_row(s, c, p) for s, c, p in expired.all()]
        data["note"] = "Infinity Billing is prepaid; there are no invoices or overdue balances."
    return data


async def _packages(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    rows = await ctx.db.execute(
        select(Package).where(Package.tenant_id == ctx.tenant_id).order_by(Package.price_tzs)
    )
    return {
        "packages": [
            {
                "name": p.name,
                "price": money(p.price_tzs),
                "duration_minutes": p.duration_minutes,
                "data_limit_mb": (p.bytes_limit // 1_000_000) if p.bytes_limit else None,
                "download_kbps": p.download_speed_kbps,
                "devices": p.device_limit,
                "status": p.status,
                "description": p.description,
            }
            for p in rows.scalars()
        ]
    }


async def _voucher(ctx: ToolContext, args: VoucherArgs) -> dict[str, Any]:
    voucher = (
        await ctx.db.execute(
            select(OfflineVoucher).where(
                OfflineVoucher.tenant_id == ctx.tenant_id, OfflineVoucher.code == args.code.upper()
            )
        )
    ).scalar_one_or_none()
    if voucher is None:
        voucher = (
            await ctx.db.execute(
                select(OfflineVoucher).where(
                    OfflineVoucher.tenant_id == ctx.tenant_id, OfflineVoucher.code == args.code
                )
            )
        ).scalar_one_or_none()
    if voucher is None:
        return {"found": False}
    return {"found": True, "status": voucher.status, "redeemed_at": when(voucher.redeemed_at)}


register(
    AITool(
        name="list_expiring_subscriptions",
        description=(
            "Active subscriptions expiring within a window (default 7 days), optionally with ones "
            "that expired recently."
        ),
        args_model=ExpiringArgs,
        handler=_expiring,
        scopes=frozenset({"operator"}),
        roles=frozenset(TENANT_STAFF_ROLES),
        source="subscriptions",
    )
)
register(
    AITool(
        name="get_package_details",
        description=(
            "All WiFi packages the business sells: price, duration, data limit, speed, devices, "
            "status."
        ),
        args_model=NoArgs,
        handler=_packages,
        scopes=frozenset({"operator"}),
        roles=frozenset(TENANT_STAFF_ROLES),
        source="packages",
    )
)
register(
    AITool(
        name="get_voucher_status",
        description=(
            "Whether a voucher code exists for this business and if it is unused, used, expired or "
            "void."
        ),
        args_model=VoucherArgs,
        handler=_voucher,
        scopes=frozenset({"operator"}),
        roles=frozenset(TENANT_STAFF_ROLES),
        source="vouchers",
    )
)
