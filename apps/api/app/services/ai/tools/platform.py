"""Super Admin tools — platform-wide, SUPER_ADMIN only, separate scope from
tenant tools. Aggregates and states only; no credentials, no tenant
customer PII."""

import datetime as dt
from typing import Any

from sqlalchemy import func, select

from app.core.roles import Role
from app.models.payment_gateways import TenantPaymentGateway
from app.models.tenancy import Tenant
from app.services.ai.tool_registry import AITool, NoArgs, ToolContext, register
from app.services.ai.tools import money, network_monitoring_connected, when
from app.services.ai.usage import provider_health_summary
from app.services.super_admin_dashboard import SuperAdminDashboardService

_SA = frozenset({Role.SUPER_ADMIN})


async def _summary(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    s = await SuperAdminDashboardService(ctx.db).summary()
    return {
        "active_tenants": s.active_tenants,
        "suspended_tenants": s.suspended_tenants,
        "routers_total": s.routers_total,
        "collections_today": money(s.collections_today_tzs),
        "pending_payouts": s.pending_payouts,
        "pending_payouts_amount": money(s.pending_payouts_amount_tzs),
        "failed_webhooks": s.failed_webhooks,
        "network_monitoring_connected": network_monitoring_connected(),
    }


async def _onboarding(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    rows = await ctx.db.execute(select(Tenant.status, func.count()).group_by(Tenant.status))
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=7)
    new = (
        await ctx.db.execute(
            select(func.count()).select_from(Tenant).where(Tenant.created_at >= since)
        )
    ).scalar_one()
    return {
        "tenants_by_status": {status: int(n) for status, n in rows.all()},
        "signed_up_last_7_days": int(new),
    }


async def _reconciliation(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    h = await SuperAdminDashboardService(ctx.db).reconciliation_health()
    return {
        "last_run_at": when(h.last_run_at),
        "minutes_since_last_run": h.minutes_since_last_run,
        "currently_processing": h.currently_processing,
        "currently_ambiguous": h.currently_ambiguous,
        "last_failed": h.last_failed,
    }


async def _gateway_issues(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    rows = await ctx.db.execute(
        select(TenantPaymentGateway.status, func.count()).group_by(TenantPaymentGateway.status)
    )
    return {"tenant_gateways_by_status": {status: int(n) for status, n in rows.all()}}


async def _ai_health(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    return await provider_health_summary(ctx.db)


for name, desc, handler in (
    (
        "get_platform_summary",
        "Platform-wide counts: tenants, routers, today's collections, pending payouts, failed "
        "webhooks.",
        _summary,
    ),
    (
        "get_tenant_onboarding",
        "Tenants by account status and sign-ups in the last 7 days.",
        _onboarding,
    ),
    (
        "get_reconciliation_health",
        "When payment/withdrawal reconciliation last ran and what's still unresolved.",
        _reconciliation,
    ),
    (
        "get_gateway_issues",
        "Tenant-owned payment gateways grouped by status (e.g. invalid credentials, provider "
        "unavailable).",
        _gateway_issues,
    ),
    (
        "get_ai_provider_health",
        "Infinity AI provider status, latency and error rate over the last hour.",
        _ai_health,
    ),
):
    register(
        AITool(
            name=name,
            description=desc,
            args_model=NoArgs,
            handler=handler,
            scopes=frozenset({"super_admin"}),
            roles=_SA,
            source="platform",
        )
    )
