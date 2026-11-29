"""Today's operational snapshot — the same numbers as the dashboard cards."""

import datetime as dt
from typing import Any

from sqlalchemy import func, select

from app.core.enums import CollectionStatus, SubscriptionStatus
from app.core.roles import FINANCE_ROLES, FRONTLINE_ROLES, TENANT_STAFF_ROLES
from app.models.finance import Transaction
from app.models.network import Subscription
from app.services.ai.tool_registry import AITool, NoArgs, ToolContext, register
from app.services.ai.tools import (
    FAILED_PAYMENT_STATUSES,
    NETWORK_NOT_CONNECTED,
    money,
    network_monitoring_connected,
    today_start,
)
from app.services.dashboard import DashboardService


async def daily_metrics(ctx: ToolContext) -> dict[str, Any]:
    """Shared by the get_daily_metrics tool and the deterministic briefing.
    Fields are included only when the caller's role may see them."""
    assert ctx.tenant_id is not None
    tenant_id = ctx.tenant_id
    start = today_start()
    summary = await DashboardService(ctx.db).summary(tenant_id=tenant_id)
    data: dict[str, Any] = {"date": start.date().isoformat(), "timezone": str(start.tzinfo)}

    if ctx.has_role(*FRONTLINE_ROLES, *FINANCE_ROLES):
        data["revenue_today"] = money(summary.today_collections_tzs)
        data["revenue_today_tzs"] = str(summary.today_collections_tzs)
    if ctx.has_role(*FRONTLINE_ROLES):
        ok = await ctx.db.execute(
            select(func.count(), func.coalesce(func.sum(Transaction.amount), 0)).where(
                Transaction.tenant_id == tenant_id,
                Transaction.status == CollectionStatus.COMPLETED.value,
                Transaction.completed_at >= start,
            )
        )
        count, total = ok.one()
        data["successful_payments_today"] = int(count)
        data["successful_payments_total_today"] = money(total)
        data["failed_payments_today"] = summary.failed_transactions
        pending = await ctx.db.execute(
            select(func.count()).where(
                Transaction.tenant_id == tenant_id,
                Transaction.status.notin_(
                    FAILED_PAYMENT_STATUSES | {CollectionStatus.COMPLETED.value}
                ),
                Transaction.created_at >= start,
            )
        )
        data["pending_payments_today"] = int(pending.scalar_one())
    if ctx.has_role(*FINANCE_ROLES):
        data["available_wallet_balance"] = money(summary.available_wallet_balance_tzs)

    now = dt.datetime.now(dt.UTC)
    expiring = await ctx.db.execute(
        select(func.count()).where(
            Subscription.tenant_id == tenant_id,
            Subscription.status == SubscriptionStatus.ACTIVE.value,
            Subscription.expires_at.is_not(None),
            Subscription.expires_at >= now,
            Subscription.expires_at < now + dt.timedelta(hours=24),
        )
    )
    data["subscriptions_expiring_24h"] = int(expiring.scalar_one())
    data["unused_vouchers"] = summary.active_vouchers
    data["routers_total"] = summary.routers_total
    if network_monitoring_connected():
        data["network_monitoring_connected"] = True
        data["routers_online"] = summary.routers_online
        data["online_users"] = summary.online_users
    else:
        data["network_monitoring_connected"] = False
        data["network_note"] = NETWORK_NOT_CONNECTED[ctx.language]
    data["support_tickets"] = "Support ticketing is not available in Infinity Billing yet."
    return data


async def _handler(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    return await daily_metrics(ctx)


register(
    AITool(
        name="get_daily_metrics",
        description=(
            "Today's operational snapshot for the user's business (Dar es Salaam day): revenue, "
            "successful/failed/pending payments, subscriptions expiring in 24h, vouchers, routers. "
            "Use for summaries and 'what needs attention' questions."
        ),
        args_model=NoArgs,
        handler=_handler,
        scopes=frozenset({"operator"}),
        roles=frozenset(TENANT_STAFF_ROLES),
        source="daily_metrics",
    )
)
