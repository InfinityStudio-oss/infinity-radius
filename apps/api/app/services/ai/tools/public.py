"""Customer-assistant tools (behind CUSTOMER_AI_ENABLED). Public
information only: a business's active packages. Nothing account-specific —
customer identity verification doesn't exist yet, so account questions are
escalated instead of answered."""

from typing import Any

from sqlalchemy import select

from app.core.enums import PackageStatus
from app.models.network import Package
from app.services.ai.tool_registry import AITool, NoArgs, ToolContext, register
from app.services.ai.tools import money


async def _packages(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    rows = await ctx.db.execute(
        select(Package)
        .where(Package.tenant_id == ctx.tenant_id, Package.status == PackageStatus.ACTIVE.value)
        .order_by(Package.price_tzs)
        .limit(20)
    )
    return {
        "packages": [
            {
                "name": p.name,
                "price": money(p.price_tzs),
                "duration_minutes": p.duration_minutes,
                "data_limit_mb": (p.bytes_limit // 1_000_000) if p.bytes_limit else None,
                "devices": p.device_limit,
                "description": p.description,
            }
            for p in rows.scalars()
        ]
    }


register(
    AITool(
        name="list_available_packages",
        description="The WiFi packages this provider currently sells, with prices and validity.",
        args_model=NoArgs,
        handler=_packages,
        scopes=frozenset({"customer"}),
        roles=frozenset(),
        source="packages",
    )
)
