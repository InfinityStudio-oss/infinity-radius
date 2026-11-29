"""Customer-facing assistant (CUSTOMER_AI_ENABLED, default off).

Stateless and anonymous: no account data, no persistence, public tools
only (packages, help articles, the provider's customer-visible knowledge).
Identity verification for customers doesn't exist yet, so anything
account-specific is escalated to the provider's support, never answered.
Kept entirely separate from the operator assistant: different scope,
different tools, different instructions, IP-based limits.
"""

import time
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.enums import TenantStatus
from app.core.errors import NotFoundError
from app.models.tenancy import Tenant
from app.services.ai import tool_registry, usage
from app.services.ai.assistant_service import ERROR_MESSAGES
from app.services.ai.context_builder import PromptContext, build_instructions
from app.services.ai.language import resolve_language
from app.services.ai.provider import AIProviderError
from app.services.ai.registry import get_ai_provider
from app.services.ai.security import blocked_message, classify_blocked_request, redact_text

_ACCOUNT_HINTS = (
    "my payment",
    "my subscription",
    "my account",
    "i paid",
    "nimelipa",
    "malipo yangu",
    "akaunti yangu",
    "usajili wangu",
    "charged",
    "nimekatwa",
)


@dataclass(frozen=True)
class CustomerTurn:
    role: Literal["user", "assistant"]
    content: str


async def customer_chat(
    db: AsyncSession,
    *,
    tenant_slug: str,
    message: str,
    history: list[CustomerTurn],
    language_preference: str | None,
    client_ip: str,
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.customer_ai_enabled:
        raise NotFoundError()
    provider = get_ai_provider()
    if not settings.ai_enabled or provider is None:
        raise usage.AIUnavailableError()
    tenant = (
        await db.execute(
            select(Tenant).where(
                Tenant.slug == tenant_slug, Tenant.status == TenantStatus.ACTIVE.value
            )
        )
    ).scalar_one_or_none()
    if tenant is None or not await usage.tenant_enabled(db, tenant.id):
        raise NotFoundError()
    await usage.enforce_customer_limits(client_ip=client_ip)

    text = message.strip()[: settings.ai_max_input_chars]
    language = resolve_language(text, language_preference)
    blocked = classify_blocked_request(text)
    if blocked is not None:
        await usage.record_usage(
            db,
            tenant_id=tenant.id,
            user_id=None,
            scope="customer",
            status="blocked",
            error_code=blocked,
        )
        await db.commit()
        return {
            "answer": blocked_message(blocked, language),
            "language": language,
            "escalate": False,
            "sources": [],
        }

    ctx = tool_registry.ToolContext(
        db=db, scope="customer", language=language, user=None, tenant_id=tenant.id
    )
    specs = [t.spec() for t in tool_registry.tools_for("customer", None)]
    items: list[dict[str, Any]] = []
    for turn in history[-6:]:
        content = turn.content[:1000]
        items.append(
            provider.user_item(content) if turn.role == "user" else provider.assistant_item(content)
        )
    items.append(provider.user_item(text))
    instructions = build_instructions(
        "customer", PromptContext(language=language, first_name=None, business=tenant.name)
    )

    sources: list[str] = []
    calls = 0
    tokens_in = tokens_out = 0
    started = time.monotonic()
    answer = ""
    try:
        for round_no in range(3):
            turn_result = await provider.generate_response(
                instructions=instructions, items=items, tools=specs
            )
            tokens_in += turn_result.usage.input_tokens
            tokens_out += turn_result.usage.output_tokens
            answer += turn_result.text
            if not turn_result.tool_calls or round_no == 2:
                break
            items.extend(turn_result.history_items)
            for call in turn_result.tool_calls:
                calls += 1
                result = await tool_registry.execute(call.name, call.arguments, ctx)
                if result.source and result.source not in sources:
                    sources.append(result.source)
                items.append(provider.tool_result_item(call, result.output))
    except AIProviderError as exc:
        await usage.record_usage(
            db,
            tenant_id=tenant.id,
            user_id=None,
            scope="customer",
            status="error",
            error_code=exc.code,
            provider=provider.name,
            model=provider.model,
        )
        await db.commit()
        raise usage.AIUnavailableError() from exc

    await usage.record_usage(
        db,
        tenant_id=tenant.id,
        user_id=None,
        scope="customer",
        status="success",
        provider=provider.name,
        model=provider.model,
        latency_ms=int((time.monotonic() - started) * 1000),
        input_tokens=tokens_in,
        output_tokens=tokens_out,
        tool_calls=calls,
    )
    await db.commit()
    lowered = text.lower()
    return {
        "answer": redact_text(answer).strip() or ERROR_MESSAGES[language],
        "language": language,
        "sources": sources,
        "escalate": any(h in lowered for h in _ACCOUNT_HINTS),
    }
