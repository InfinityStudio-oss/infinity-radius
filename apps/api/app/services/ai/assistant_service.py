"""Infinity AI conversation engine.

`AssistantService.run` yields UI events while it:
  1. checks the platform/tenant switches and usage limits,
  2. resolves the reply language,
  3. answers blocked requests (secrets, SQL, other tenants, money movement)
     deterministically, without calling the model,
  4. otherwise runs a bounded tool loop against the configured provider,
     executing only approved, RBAC-checked, read-only tools,
  5. stores the visible exchange and a metrics row.

A provider failure ends with a friendly error event; it never affects
anything outside Infinity AI.
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ApiError, NotFoundError
from app.core.roles import Role
from app.core.security import AuthenticatedUser
from app.models.ai import AIConversation, AIMessage
from app.models.tenancy import Profile, Tenant
from app.services.ai import tool_registry, usage
from app.services.ai.context_builder import PromptContext, build_instructions
from app.services.ai.language import Language, resolve_language
from app.services.ai.provider import (
    AIProvider,
    AIProviderError,
    ProviderTurn,
    TextDelta,
    TurnComplete,
    Usage,
)
from app.services.ai.registry import get_ai_provider
from app.services.ai.security import blocked_message, classify_blocked_request, redact_text
from app.services.audit import write_audit_log

logger = structlog.get_logger("app.ai.assistant")

ERROR_MESSAGES: dict[Language, str] = {
    "en": (
        "Infinity AI is temporarily unavailable. Your Infinity Billing services are not affected."
    ),
    "sw": (
        "Infinity AI haipatikani kwa muda. Huduma zako za Infinity Billing zinaendelea kufanya "
        "kazi."
    ),
}

# Phrases that suggest the user should be offered a human.
_ESCALATE_HINTS = (
    "support",
    "msaada",
    "refund",
    "marejesho",
    "outage",
    "dispute",
    "not active",
    "haijaanza",
    "imeshindwa tena",
    "failed again",
)

Event = dict[str, Any]


@dataclass
class _RunState:
    text: str = ""
    sources: list[str] = field(default_factory=list)
    proposals: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def add_usage(self, u: Usage) -> None:
        self.input_tokens += u.input_tokens
        self.output_tokens += u.output_tokens

    def add_source(self, source: str | None) -> None:
        if source and source not in self.sources:
            self.sources.append(source)


def scope_for(user: AuthenticatedUser) -> str:
    if user.tenant_id is None and user.has_role(Role.SUPER_ADMIN):
        return "super_admin"
    return "operator"


class AssistantService:
    def __init__(
        self, db: AsyncSession, user: AuthenticatedUser, provider: AIProvider | None = None
    ) -> None:
        self.db = db
        self.user = user
        self.scope = scope_for(user)
        self.tenant_id = user.tenant_id if self.scope == "operator" else None
        self._provider = provider

    # --- conversations -------------------------------------------------
    async def _owned_conversation(self, conversation_id: UUID) -> AIConversation:
        conv = (
            await self.db.execute(
                select(AIConversation).where(
                    AIConversation.id == conversation_id,
                    AIConversation.user_id == self.user.id,
                    AIConversation.scope == self.scope,
                )
            )
        ).scalar_one_or_none()
        # Tenant re-checked too: a user moved between tenants can't reopen old history.
        if conv is None or conv.tenant_id != self.tenant_id:
            raise NotFoundError("Conversation not found")
        return conv

    async def list_conversations(self, limit: int = 30) -> list[AIConversation]:
        rows = await self.db.execute(
            select(AIConversation)
            .where(
                AIConversation.user_id == self.user.id,
                AIConversation.scope == self.scope,
                AIConversation.tenant_id.is_(None)
                if self.tenant_id is None
                else AIConversation.tenant_id == self.tenant_id,
            )
            .order_by(AIConversation.updated_at.desc())
            .limit(limit)
        )
        return list(rows.scalars())

    async def get_conversation(
        self, conversation_id: UUID
    ) -> tuple[AIConversation, list[AIMessage]]:
        conv = await self._owned_conversation(conversation_id)
        rows = await self.db.execute(
            select(AIMessage)
            .where(AIMessage.conversation_id == conv.id)
            .order_by(AIMessage.created_at)
        )
        return conv, list(rows.scalars())

    async def create_conversation(self, *, title: str, language: Language) -> AIConversation:
        conv = AIConversation(
            tenant_id=self.tenant_id,
            user_id=self.user.id,
            scope=self.scope,
            title=title[:80] or "New chat",
            language=language,
        )
        self.db.add(conv)
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=self.tenant_id,
            actor_id=self.user.id,
            action="ai.conversation_created",
            target_type="ai_conversation",
            target_id=conv.id,
        )
        return conv

    async def delete_conversation(self, conversation_id: UUID) -> None:
        conv = await self._owned_conversation(conversation_id)
        await self.db.delete(conv)
        await self.db.flush()

    # --- helpers -------------------------------------------------------
    async def _prompt_context(self, language: Language) -> PromptContext:
        profile = await self.db.get(Profile, self.user.id)
        first = (profile.first_name or (profile.full_name or "").split(" ")[0]) if profile else None
        business = None
        if self.tenant_id is not None:
            tenant = await self.db.get(Tenant, self.tenant_id)
            business = tenant.name if tenant else None
        return PromptContext(
            language=language,
            first_name=first or None,
            business=business,
            roles=tuple(sorted(self.user.roles)),
        )

    async def _history(self, conv: AIConversation, provider: AIProvider) -> list[dict[str, Any]]:
        limit = get_settings().ai_history_messages
        rows = await self.db.execute(
            select(AIMessage)
            .where(AIMessage.conversation_id == conv.id)
            .order_by(AIMessage.created_at.desc())
            .limit(limit)
        )
        items = []
        for msg in reversed(list(rows.scalars())):
            content = msg.content[:2000]
            items.append(
                provider.user_item(content)
                if msg.role == "user"
                else provider.assistant_item(content)
            )
        return items

    async def _save(
        self,
        conv: AIConversation,
        role: str,
        content: str,
        language: Language,
        sources: list[str] | None = None,
    ) -> AIMessage:
        msg = AIMessage(
            conversation_id=conv.id,
            role=role,
            content=content,
            language=language,
            sources=sources or [],
        )
        self.db.add(msg)
        conv.language = language
        await self.db.flush()
        return msg

    # --- main entry ----------------------------------------------------
    async def preflight(self, message: str) -> str:
        """Checks that can fail before any streaming starts (→ plain HTTP errors)."""
        settings = get_settings()
        if not settings.ai_enabled:
            raise usage.AIUnavailableError("ai_disabled")
        if self._provider is None:
            self._provider = get_ai_provider()
        if self._provider is None:
            raise usage.AIUnavailableError("ai_not_configured")
        if not await usage.tenant_enabled(self.db, self.tenant_id):
            raise usage.AIDisabledError()
        text = message.strip()
        if not text:
            raise ApiError(code="validation_error", message="Message is empty.", status_code=422)
        if len(text) > settings.ai_max_input_chars:
            raise ApiError(code="message_too_long", message="Message is too long.", status_code=422)
        await usage.enforce_operator_limits(self.db, user_id=self.user.id, tenant_id=self.tenant_id)
        return text

    async def run(
        self,
        *,
        message: str,
        conversation_id: UUID | None,
        language_preference: str | None,
        prechecked: bool = False,
    ) -> AsyncIterator[Event]:
        text = message.strip() if prechecked else await self.preflight(message)
        provider = self._provider
        assert provider is not None
        language = resolve_language(text, language_preference)
        conv = (
            await self._owned_conversation(conversation_id)
            if conversation_id
            else await self.create_conversation(title=text, language=language)
        )
        history = await self._history(conv, provider)
        await self._save(conv, "user", text, language)
        await self.db.commit()
        yield {"type": "meta", "conversation_id": str(conv.id), "language": language}

        blocked = classify_blocked_request(text)
        if blocked is not None:
            answer = blocked_message(blocked, language)
            msg = await self._save(conv, "assistant", answer, language)
            await usage.record_usage(
                self.db,
                tenant_id=self.tenant_id,
                user_id=self.user.id,
                scope=self.scope,
                status="blocked",
                error_code=blocked,
            )
            await write_audit_log(
                self.db,
                tenant_id=self.tenant_id,
                actor_id=self.user.id,
                action="ai.request_blocked",
                target_type="ai_conversation",
                target_id=conv.id,
                metadata={"reason": blocked},
            )
            await self.db.commit()
            yield {"type": "delta", "text": answer}
            yield {
                "type": "done",
                "message_id": str(msg.id),
                "sources": [],
                "escalate": False,
                "blocked": blocked,
            }
            return

        state = _RunState()
        started = time.monotonic()
        instructions = build_instructions(self.scope, await self._prompt_context(language))
        ctx = tool_registry.ToolContext(
            db=self.db,
            scope=self.scope,  # type: ignore[arg-type]
            language=language,
            user=self.user,
            tenant_id=self.tenant_id,
            conversation_id=conv.id,
        )
        tools = tool_registry.tools_for(self.scope, self.user)  # type: ignore[arg-type]
        specs = [t.spec() for t in tools]
        items = [*history, provider.user_item(text)]
        max_rounds = get_settings().ai_max_tool_rounds

        try:
            for round_no in range(max_rounds + 1):
                final_round = round_no == max_rounds
                turn: ProviderTurn | None = None
                async for event in provider.stream_response(
                    instructions=instructions, items=items, tools=specs
                ):
                    if isinstance(event, TextDelta):
                        state.text += event.text
                        yield {"type": "delta", "text": event.text}
                    elif isinstance(event, TurnComplete):
                        turn = event.turn
                if turn is None:
                    raise AIProviderError("bad_response", "no turn")
                state.add_usage(turn.usage)
                if not turn.tool_calls or final_round:
                    break
                items.extend(turn.history_items)
                for call in turn.tool_calls:
                    state.tool_calls += 1
                    yield {"type": "tool", "name": call.name, "status": "running"}
                    result = await tool_registry.execute(call.name, call.arguments, ctx)
                    state.add_source(result.source)
                    if result.ok and call.name == "propose_contact_support":
                        proposal = json.loads(result.output).get("proposal")
                        if proposal:
                            state.proposals.append(proposal)
                            yield {"type": "proposal", "proposal": proposal}
                    items.append(provider.tool_result_item(call, result.output))
                    yield {"type": "tool", "name": call.name, "status": "done"}
                await self.db.commit()
        except AIProviderError as exc:
            logger.warning("ai.provider_error", code=exc.code)
            await self._finish_error(conv, state, started, exc.code)
            yield {"type": "error", "code": "ai_unavailable", "message": ERROR_MESSAGES[language]}
            return
        except asyncio.CancelledError:
            # Client pressed Stop / disconnected: keep what was shown.
            await asyncio.shield(self._finish_cancelled(conv, state, started, language))
            raise

        answer = redact_text(state.text).strip() or (
            "I couldn't produce an answer. Please try rephrasing."
            if language == "en"
            else "Sikuweza kupata jibu. Tafadhali uliza kwa njia nyingine."
        )
        msg = await self._save(conv, "assistant", answer, language, state.sources)
        await usage.record_usage(
            self.db,
            tenant_id=self.tenant_id,
            user_id=self.user.id,
            scope=self.scope,
            status="success",
            provider=provider.name,
            model=provider.model,
            latency_ms=int((time.monotonic() - started) * 1000),
            input_tokens=state.input_tokens,
            output_tokens=state.output_tokens,
            tool_calls=state.tool_calls,
        )
        await self.db.commit()
        escalate = bool(state.proposals) or any(h in text.lower() for h in _ESCALATE_HINTS)
        yield {
            "type": "done",
            "message_id": str(msg.id),
            "sources": state.sources,
            "escalate": escalate,
            "proposals": state.proposals,
        }

    async def _finish_error(
        self, conv: AIConversation, state: _RunState, started: float, code: str
    ) -> None:
        provider = self._provider
        await self.db.rollback()
        await usage.record_usage(
            self.db,
            tenant_id=self.tenant_id,
            user_id=self.user.id,
            scope=self.scope,
            status="error",
            error_code=code,
            provider=provider.name if provider else None,
            model=provider.model if provider else None,
            latency_ms=int((time.monotonic() - started) * 1000),
            input_tokens=state.input_tokens,
            output_tokens=state.output_tokens,
            tool_calls=state.tool_calls,
        )
        await self.db.commit()

    async def _finish_cancelled(
        self, conv: AIConversation, state: _RunState, started: float, language: Language
    ) -> None:
        try:
            if state.text.strip():
                await self._save(
                    conv, "assistant", redact_text(state.text).strip(), language, state.sources
                )
            await usage.record_usage(
                self.db,
                tenant_id=self.tenant_id,
                user_id=self.user.id,
                scope=self.scope,
                status="success",
                error_code="cancelled",
                provider=self._provider.name if self._provider else None,
                model=self._provider.model if self._provider else None,
                latency_ms=int((time.monotonic() - started) * 1000),
                input_tokens=state.input_tokens,
                output_tokens=state.output_tokens,
                tool_calls=state.tool_calls,
            )
            await self.db.commit()
        except Exception:  # noqa: BLE001 — best effort on disconnect
            logger.warning("ai.cancel_persist_failed", exc_info=True)
