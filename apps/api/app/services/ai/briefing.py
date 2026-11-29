"""Greeting, live cards and suggested prompts for the Infinity AI panel.

Deterministic backend metrics only — no model call on page render. The
same role checks as the tools decide which cards and prompts appear.
"""

import datetime as dt
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.roles import GATEWAY_VIEW_ROLES
from app.core.security import AuthenticatedUser
from app.models.payment_gateways import TenantPaymentGateway
from app.models.tenancy import Profile
from app.services.ai import tool_registry
from app.services.ai.assistant_service import scope_for
from app.services.ai.language import Language
from app.services.ai.tools import local_tz, money
from app.services.ai.tools.metrics import daily_metrics
from app.services.super_admin_dashboard import SuperAdminDashboardService

# (tool that must be available, English, Kiswahili)
_OPERATOR_PROMPTS = (
    (
        "list_recent_payments",
        "Show today's successful payments",
        "Nionyeshe malipo yaliyofanikiwa leo",
    ),
    (
        "list_expiring_subscriptions",
        "Which subscriptions expire this week?",
        "Ni usajili gani unaisha wiki hii?",
    ),
    ("list_offline_routers", "Which routers are offline?", "Ni ruta zipi hazipo mtandaoni?"),
    ("get_gateway_health", "Explain my gateway status", "Nielezee hali ya payment gateway"),
    (
        "list_expiring_subscriptions",
        "Show customers with overdue payments",
        "Nionyeshe wateja wenye malipo yaliyochelewa",
    ),
    (
        "get_daily_metrics",
        "Create a summary of today's activity",
        "Nipe muhtasari wa shughuli za leo",
    ),
)
_SUPER_ADMIN_PROMPTS = (
    (
        "get_platform_summary",
        "Summarize platform health today",
        "Nipe muhtasari wa afya ya jukwaa leo",
    ),
    (
        "get_tenant_onboarding",
        "How many tenants are waiting for review?",
        "Ni wateja wangapi wanasubiri ukaguzi?",
    ),
    (
        "get_reconciliation_health",
        "Is reconciliation running normally?",
        "Je, ulinganishaji unaendelea vizuri?",
    ),
    (
        "get_gateway_issues",
        "Which gateway problems need attention?",
        "Ni matatizo gani ya malango yanahitaji uangalizi?",
    ),
)


def suggestions(user: AuthenticatedUser, language: Language) -> list[str]:
    scope = scope_for(user)
    allowed = {t.name for t in tool_registry.tools_for(scope, user)}  # type: ignore[arg-type]
    prompts = _SUPER_ADMIN_PROMPTS if scope == "super_admin" else _OPERATOR_PROMPTS
    return [sw if language == "sw" else en for tool, en, sw in prompts if tool in allowed]


def _time_of_day() -> str:
    hour = dt.datetime.now(local_tz()).hour
    if hour < 12:
        return "morning"
    if hour < 17:
        return "afternoon"
    return "evening"


async def briefing(db: AsyncSession, user: AuthenticatedUser, language: Language) -> dict[str, Any]:
    profile = await db.get(Profile, user.id)
    first_name = None
    if profile:
        first_name = profile.first_name or ((profile.full_name or "").split(" ")[0] or None)
    scope = scope_for(user)
    data: dict[str, Any] = {"time_of_day": _time_of_day(), "first_name": first_name, "scope": scope}
    attention: list[dict[str, Any]] = []

    if scope == "super_admin":
        s = await SuperAdminDashboardService(db).summary()
        data["cards"] = {
            "active_tenants": s.active_tenants,
            "collections_today": money(s.collections_today_tzs),
            "pending_payouts": s.pending_payouts,
            "failed_webhooks": s.failed_webhooks,
        }
        if s.pending_payouts:
            attention.append({"code": "pending_payouts", "count": s.pending_payouts})
        if s.failed_webhooks:
            attention.append({"code": "failed_webhooks", "count": s.failed_webhooks})
    else:
        ctx = tool_registry.ToolContext(
            db=db, scope="operator", language=language, user=user, tenant_id=user.tenant_id
        )
        metrics = await daily_metrics(ctx)
        cards: dict[str, Any] = {}
        for key in (
            "revenue_today",
            "successful_payments_today",
            "failed_payments_today",
            "subscriptions_expiring_24h",
            "routers_online",
            "routers_total",
        ):
            if key in metrics:
                cards[key] = metrics[key]
        cards["network_monitoring_connected"] = metrics["network_monitoring_connected"]
        if user.has_role(*GATEWAY_VIEW_ROLES):
            problems = (
                await db.execute(
                    select(func.count()).where(
                        TenantPaymentGateway.tenant_id == user.tenant_id,
                        TenantPaymentGateway.is_enabled.is_(True),
                        TenantPaymentGateway.status != "connected",
                    )
                )
            ).scalar_one()
            cards["gateways_needing_attention"] = int(problems)
            if problems:
                attention.append({"code": "gateway_attention", "count": int(problems)})
        data["cards"] = cards
        for code in (
            "failed_payments_today",
            "pending_payments_today",
            "subscriptions_expiring_24h",
        ):
            count = metrics.get(code)
            if count:
                attention.append({"code": code, "count": count})
    data["attention"] = attention
    return data
