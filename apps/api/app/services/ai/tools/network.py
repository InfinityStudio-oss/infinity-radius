"""Router status. Router health is real only once the Network Agent
reports it; until then these tools say monitoring is not connected and
never present a stored "unknown" as online or offline."""

from typing import Any

from pydantic import Field
from sqlalchemy import select

from app.core.roles import TENANT_STAFF_ROLES
from app.models.network import Router
from app.services.ai.tool_registry import AITool, NoArgs, ToolArgs, ToolContext, register
from app.services.ai.tools import NETWORK_NOT_CONNECTED, network_monitoring_connected, when


class RouterNameArgs(ToolArgs):
    name: str = Field(min_length=1, max_length=80, description="The router's name (or part of it).")


def _not_connected(ctx: ToolContext, routers: list[Router]) -> dict[str, Any]:
    return {
        "network_monitoring_connected": False,
        "message": NETWORK_NOT_CONNECTED[ctx.language],
        "routers_registered": len(routers),
        "routers": [{"name": r.name, "setup": r.provisioning_status} for r in routers[:20]],
    }


async def _routers(ctx: ToolContext) -> list[Router]:
    rows = await ctx.db.execute(
        select(Router).where(Router.tenant_id == ctx.tenant_id).order_by(Router.name)
    )
    return list(rows.scalars())


async def _offline(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    routers = await _routers(ctx)
    if not network_monitoring_connected():
        return _not_connected(ctx, routers)
    offline = [r for r in routers if r.status == "offline"]
    unknown = [r for r in routers if r.status not in ("online", "offline")]
    return {
        "network_monitoring_connected": True,
        "routers_total": len(routers),
        "offline": [{"name": r.name, "last_seen_at": when(r.last_seen_at)} for r in offline],
        "no_status_reported": [r.name for r in unknown][:20],
    }


async def _status(ctx: ToolContext, args: RouterNameArgs) -> dict[str, Any]:
    routers = [r for r in await _routers(ctx) if args.name.lower() in r.name.lower()][:5]
    if not routers:
        return {"found": False}
    if not network_monitoring_connected():
        return {"found": True, **_not_connected(ctx, routers)}
    return {
        "found": True,
        "network_monitoring_connected": True,
        "routers": [
            {
                "name": r.name,
                "status": r.status,
                "last_seen_at": when(r.last_seen_at),
                "setup": r.provisioning_status,
            }
            for r in routers
        ],
    }


register(
    AITool(
        name="list_offline_routers",
        description=(
            "Routers currently reported offline. If network monitoring isn't connected, says so."
        ),
        args_model=NoArgs,
        handler=_offline,
        scopes=frozenset({"operator"}),
        roles=frozenset(TENANT_STAFF_ROLES),
        source="routers",
        audit_action="ai.router_lookup",
    )
)
register(
    AITool(
        name="get_router_status",
        description=(
            "Status and last-seen time of a router by name. If network monitoring isn't connected, "
            "says so."
        ),
        args_model=RouterNameArgs,
        handler=_status,
        scopes=frozenset({"operator"}),
        roles=frozenset(TENANT_STAFF_ROLES),
        source="routers",
        audit_action="ai.router_lookup",
    )
)
