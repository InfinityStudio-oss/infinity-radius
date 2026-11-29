"""Approved, read-only tools the model may call.

Every call goes through `ToolRegistry.execute`, which:
  1. refuses any tool not offered to this caller (scope + RBAC re-checked
     at call time, not only when the tool list was built);
  2. validates arguments against a strict Pydantic model (unknown fields
     rejected — there is no tenant_id/user_id argument anywhere);
  3. runs the handler with a ToolContext whose tenant_id comes only from
     the verified session;
  4. sanitizes and size-caps the result;
  5. writes an audit entry for sensitive lookups.

Handlers use parameterized SQLAlchemy queries; nothing the model sends is
ever interpreted as SQL.
"""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

import structlog
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser
from app.services.ai.language import Language
from app.services.ai.provider import ToolSpec
from app.services.ai.security import sanitize_tool_output
from app.services.audit import write_audit_log

logger = structlog.get_logger("app.ai.tools")

Scope = Literal["operator", "super_admin", "customer"]


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NoArgs(ToolArgs):
    pass


@dataclass(frozen=True)
class ToolContext:
    db: AsyncSession
    scope: Scope
    language: Language
    user: AuthenticatedUser | None
    # Operator scope: the caller's own tenant (from the session). Customer
    # scope: the tenant whose public assistant is being used. Never from
    # model output or request body.
    tenant_id: UUID | None
    conversation_id: UUID | None = None

    def has_role(self, *roles: str) -> bool:
        return self.user is not None and self.user.has_role(*roles)


Handler = Callable[[ToolContext, Any], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class AITool:
    name: str
    description: str
    args_model: type[ToolArgs]
    handler: Handler
    scopes: frozenset[str]
    # Empty = any caller in scope (customer scope has no roles).
    roles: frozenset[str]
    # Source category shown to the user ("payments", "help_center", …).
    source: str
    audit_action: str | None = None

    def allowed_for(self, scope: Scope, user: AuthenticatedUser | None) -> bool:
        if scope not in self.scopes:
            return False
        if not self.roles:
            return True
        return user is not None and user.has_role(*self.roles)

    def spec(self) -> ToolSpec:
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        for prop in (schema.get("properties") or {}).values():
            if isinstance(prop, dict):
                prop.pop("title", None)
        schema["additionalProperties"] = False
        schema.setdefault("properties", {})
        return ToolSpec(name=self.name, description=self.description, parameters=schema)


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    output: str
    source: str | None


_REGISTRY: dict[str, AITool] = {}


def register(tool: AITool) -> AITool:
    if tool.name in _REGISTRY:
        raise ValueError(f"duplicate AI tool {tool.name}")
    _REGISTRY[tool.name] = tool
    return tool


def all_tools() -> dict[str, AITool]:
    _ensure_loaded()
    return dict(_REGISTRY)


def tools_for(scope: Scope, user: AuthenticatedUser | None) -> list[AITool]:
    _ensure_loaded()
    return [t for t in _REGISTRY.values() if t.allowed_for(scope, user)]


_loaded = False


def _ensure_loaded() -> None:
    global _loaded
    if _loaded:
        return
    # Importing the modules registers their tools.
    from app.services.ai.tools import (  # noqa: F401
        customers,
        gateways,
        knowledge,
        metrics,
        network,
        payments,
        platform,
        public,
        subscriptions,
        support,
    )

    _loaded = True


def _error(code: str) -> ToolResult:
    return ToolResult(ok=False, output=json.dumps({"error": code}), source=None)


async def execute(name: str, raw_arguments: str, ctx: ToolContext) -> ToolResult:
    _ensure_loaded()
    tool = _REGISTRY.get(name)
    if tool is None or not tool.allowed_for(ctx.scope, ctx.user):
        logger.info("ai.tool.denied", tool=name, scope=ctx.scope)
        return _error("tool_not_permitted")
    if ctx.scope == "operator" and ctx.tenant_id is None:
        return _error("tool_not_permitted")
    try:
        parsed = json.loads(raw_arguments or "{}")
        if not isinstance(parsed, dict):
            return _error("invalid_arguments")
        args = tool.args_model.model_validate(parsed)
    except (ValueError, ValidationError):
        return _error("invalid_arguments")
    try:
        data = await tool.handler(ctx, args)
    except Exception:  # noqa: BLE001 — a tool failure must not end the conversation
        logger.warning("ai.tool.failed", tool=name, exc_info=True)
        return _error("tool_failed")
    if tool.audit_action and ctx.user is not None:
        await write_audit_log(
            ctx.db,
            tenant_id=ctx.tenant_id,
            actor_id=ctx.user.id,
            action=tool.audit_action,
            target_type="ai_tool",
            metadata={"tool": name, "conversation_id": str(ctx.conversation_id or "")},
        )
    return ToolResult(ok=True, output=sanitize_tool_output(data), source=tool.source)
