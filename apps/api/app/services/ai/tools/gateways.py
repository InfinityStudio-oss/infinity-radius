"""Payment gateway health. Mirrors GET /payment-gateways (GATEWAY_VIEW_ROLES)
and uses the same service in view-only mode. Only names, states and
timestamps leave this module — never credentials, hints or webhook URLs."""

from typing import Any

from app.core.roles import GATEWAY_VIEW_ROLES
from app.services.ai.tool_registry import AITool, NoArgs, ToolContext, register
from app.services.ai.tools import when
from app.services.payment_gateways import PaymentGatewayService


async def _health(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    assert ctx.tenant_id is not None
    overview = await PaymentGatewayService(ctx.db).overview(
        tenant_id=ctx.tenant_id, can_manage=False
    )
    ib = overview.infinity_billing
    return {
        "collecting_through": overview.choice.collection_gateway,
        "infinity_billing_gateway": {
            "collections_enabled": ib.collections_enabled,
            "withdrawals": ib.withdrawals,
            "settlement_mode": ib.settlement_mode,
            "is_default": ib.is_default,
        },
        "own_gateways": [
            {
                "name": g.display_name,
                "provider": g.provider_name,
                "environment": g.environment,
                "status": g.status,
                "enabled": g.is_enabled,
                "default": g.is_default,
                "can_collect": g.can_collect,
                "last_verified_at": when(g.last_verified_at),
                "last_webhook_at": when(g.last_webhook_at),
            }
            for g in overview.gateways
        ],
    }


register(
    AITool(
        name="get_gateway_health",
        description=(
            "Which gateway the business collects through and the status of each payment gateway "
            "(connected, not verified, invalid credentials, provider unavailable…). No secrets."
        ),
        args_model=NoArgs,
        handler=_health,
        scopes=frozenset({"operator"}),
        roles=frozenset(GATEWAY_VIEW_ROLES),
        source="payment_gateways",
    )
)
