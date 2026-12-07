"""Infinity AI endpoints. The browser only ever talks to these; the LLM
provider is called server-side with a server-side key.

Access: tenant staff of an ACTIVE tenant (operator scope) or a platform
SUPER_ADMIN (super_admin scope). Tenant and roles always come from the
verified session — no endpoint accepts a tenant_id for the caller's own
data. The customer assistant lives under /public/ai and is off unless
CUSTOMER_AI_ENABLED is set.
"""

import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.client_ip import client_ip
from app.core.config import get_settings
from app.core.context import enforce_platform_subscription
from app.core.enums import TenantStatus
from app.core.errors import NotFoundError
from app.core.roles import MANAGEMENT_ROLES, TENANT_STAFF_ROLES, Role
from app.core.security import AuthenticatedUser, get_current_user, require_role
from app.db.session import AsyncSessionLocal, get_db
from app.models.ai import AIKnowledgeEntry, AITenantSettings
from app.models.tenancy import Tenant
from app.schemas.ai import (
    ActionDecision,
    ActionDecisionResult,
    AIStatusRead,
    ChatRequest,
    ChatResult,
    ConversationCreate,
    ConversationDetail,
    ConversationRead,
    CustomerChatRequest,
    CustomerChatResult,
    KnowledgeEntryRead,
    KnowledgeEntryWrite,
    MessageRead,
    MessageRequest,
    TenantAISettingsRead,
    TenantAISettingsWrite,
)
from app.schemas.envelope import ApiResponse
from app.services.ai import actions, briefing, usage
from app.services.ai.assistant_service import AssistantService, scope_for
from app.services.ai.customer_assistant import CustomerTurn, customer_chat
from app.services.ai.language import normalize_preference
from app.services.ai.registry import get_ai_provider, provider_configured
from app.services.audit import write_audit_log

router = APIRouter()
public_router = APIRouter()


async def require_ai_user(
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AuthenticatedUser:
    if user.tenant_id is None:
        if not user.has_role(Role.SUPER_ADMIN):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions"
            )
        return user
    if user.tenant_status != TenantStatus.ACTIVE or not user.has_role(*TENANT_STAFF_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions"
        )
    await enforce_platform_subscription(db, user)
    return user


async def require_ai_manager(
    user: AuthenticatedUser = Depends(require_ai_user),
) -> AuthenticatedUser:
    if user.tenant_id is None or not user.has_role(*MANAGEMENT_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions"
        )
    return user


require_super_admin = require_role(Role.SUPER_ADMIN)


# --- status, briefing, suggestions ------------------------------------
@router.get("/status", response_model=ApiResponse[AIStatusRead])
async def ai_status(
    user: AuthenticatedUser = Depends(require_ai_user), db: AsyncSession = Depends(get_db)
) -> ApiResponse[AIStatusRead]:
    settings = get_settings()
    scope = scope_for(user)
    tenant_id = user.tenant_id if scope == "operator" else None
    reason = None
    if not settings.ai_enabled:
        reason = "disabled"
    elif not provider_configured():
        reason = "not_configured"
    elif not await usage.tenant_enabled(db, tenant_id):
        reason = "disabled_for_tenant"
    return ApiResponse(
        data=AIStatusRead(
            enabled=reason is None,
            reason=reason,
            scope=scope,
            customer_assistant_enabled=settings.customer_ai_enabled,
            daily_limit=settings.ai_daily_messages_per_user,
            used_today=await usage.used_today(db, user_id=user.id),
        )
    )


@router.get("/briefing", response_model=ApiResponse[dict[str, Any]])
async def ai_briefing(
    language: str | None = Query(default=None, max_length=5),
    user: AuthenticatedUser = Depends(require_ai_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, Any]]:
    return ApiResponse(
        data=await briefing.briefing(db, user, normalize_preference(language) or "en")
    )


@router.get("/suggestions", response_model=ApiResponse[list[str]])
async def ai_suggestions(
    language: str | None = Query(default=None, max_length=5),
    user: AuthenticatedUser = Depends(require_ai_user),
) -> ApiResponse[list[str]]:
    return ApiResponse(data=briefing.suggestions(user, normalize_preference(language) or "en"))


# --- chat ---------------------------------------------------------------
def _sse(event: dict[str, Any]) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


async def _chat(
    user: AuthenticatedUser,
    *,
    message: str,
    conversation_id: UUID | None,
    language: str | None,
    stream: bool,
) -> Any:
    db = AsyncSessionLocal()
    try:
        service = AssistantService(db, user)
        text = await service.preflight(message)
        if conversation_id is not None:
            await service.get_conversation(conversation_id)  # 404 before streaming
    except BaseException:
        await db.close()
        raise

    events = service.run(
        message=text, conversation_id=conversation_id, language_preference=language, prechecked=True
    )

    if stream:

        async def body() -> AsyncIterator[str]:
            try:
                async for event in events:
                    yield _sse(event)
            finally:
                await db.close()

        return StreamingResponse(
            body(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    result = ChatResult(
        conversation_id=None, language=None, answer="", sources=[], proposals=[], escalate=False
    )
    try:
        async for event in events:
            kind = event["type"]
            if kind == "meta":
                result.conversation_id = UUID(event["conversation_id"])
                result.language = event["language"]
            elif kind == "delta":
                result.answer += event["text"]
            elif kind == "done":
                result.sources = event.get("sources", [])
                result.proposals = event.get("proposals", [])
                result.escalate = event.get("escalate", False)
                result.blocked = event.get("blocked")
            elif kind == "error":
                result.error = {"code": event["code"], "message": event["message"]}
                result.answer = ""
    finally:
        await db.close()
    return ApiResponse(data=result)


@router.post("/chat", response_model=None)
async def chat(body: ChatRequest, user: AuthenticatedUser = Depends(require_ai_user)) -> Any:
    return await _chat(
        user,
        message=body.message,
        conversation_id=body.conversation_id,
        language=body.language,
        stream=body.stream,
    )


# --- conversations ------------------------------------------------------
def _conv_read(c: Any) -> ConversationRead:
    return ConversationRead(
        id=c.id,
        title=c.title,
        language=c.language,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


@router.get("/conversations", response_model=ApiResponse[list[ConversationRead]])
async def list_conversations(
    user: AuthenticatedUser = Depends(require_ai_user), db: AsyncSession = Depends(get_db)
) -> ApiResponse[list[ConversationRead]]:
    return ApiResponse(
        data=[_conv_read(c) for c in await AssistantService(db, user).list_conversations()]
    )


@router.post("/conversations", response_model=ApiResponse[ConversationRead], status_code=201)
async def create_conversation(
    body: ConversationCreate,
    user: AuthenticatedUser = Depends(require_ai_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ConversationRead]:
    conv = await AssistantService(db, user).create_conversation(
        title=body.title or "New chat", language=body.language
    )
    await db.commit()
    await db.refresh(conv)
    return ApiResponse(data=_conv_read(conv))


@router.get("/conversations/{conversation_id}", response_model=ApiResponse[ConversationDetail])
async def get_conversation(
    conversation_id: UUID,
    user: AuthenticatedUser = Depends(require_ai_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ConversationDetail]:
    conv, messages = await AssistantService(db, user).get_conversation(conversation_id)
    return ApiResponse(
        data=ConversationDetail(
            **_conv_read(conv).model_dump(),
            messages=[
                MessageRead(
                    id=m.id,
                    role=m.role,
                    content=m.content,
                    sources=m.sources,
                    language=m.language,
                    created_at=m.created_at,
                )
                for m in messages
            ],
        )
    )


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: UUID,
    user: AuthenticatedUser = Depends(require_ai_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    await AssistantService(db, user).delete_conversation(conversation_id)
    await db.commit()


@router.post("/conversations/{conversation_id}/messages", response_model=None)
async def post_message(
    conversation_id: UUID, body: MessageRequest, user: AuthenticatedUser = Depends(require_ai_user)
) -> Any:
    return await _chat(
        user,
        message=body.message,
        conversation_id=conversation_id,
        language=body.language,
        stream=body.stream,
    )


# --- action confirmation -----------------------------------------------
@router.post("/actions/{proposal_id}/confirm", response_model=ApiResponse[ActionDecisionResult])
async def decide_action(
    proposal_id: UUID,
    body: ActionDecision,
    user: AuthenticatedUser = Depends(require_ai_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ActionDecisionResult]:
    try:
        proposal = await actions.decide(
            db, user=user, proposal_id=proposal_id, approve=body.approve
        )
    except Exception:
        await db.commit()  # keep expired/failed status + audit rows
        raise
    await db.commit()
    return ApiResponse(data=ActionDecisionResult(proposal_id=proposal.id, status=proposal.status))


# --- tenant knowledge base ---------------------------------------------
def _kb_read(e: AIKnowledgeEntry) -> KnowledgeEntryRead:
    return KnowledgeEntryRead(
        id=e.id,
        doc_type=e.doc_type,
        title=e.title,
        body=e.body,
        customer_visible=e.customer_visible,
        source_ref=e.source_ref,
        updated_at=e.updated_at,
    )


@router.get("/knowledge", response_model=ApiResponse[list[KnowledgeEntryRead]])
async def list_knowledge(
    user: AuthenticatedUser = Depends(require_ai_user), db: AsyncSession = Depends(get_db)
) -> ApiResponse[list[KnowledgeEntryRead]]:
    if user.tenant_id is None:
        return ApiResponse(data=[])
    rows = await db.execute(
        select(AIKnowledgeEntry)
        .where(AIKnowledgeEntry.tenant_id == user.tenant_id)
        .order_by(AIKnowledgeEntry.updated_at.desc())
        .limit(200)
    )
    return ApiResponse(data=[_kb_read(e) for e in rows.scalars()])


@router.post("/knowledge", response_model=ApiResponse[KnowledgeEntryRead], status_code=201)
async def create_knowledge(
    body: KnowledgeEntryWrite,
    user: AuthenticatedUser = Depends(require_ai_manager),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[KnowledgeEntryRead]:
    entry = AIKnowledgeEntry(tenant_id=user.tenant_id, created_by=user.id, **body.model_dump())
    db.add(entry)
    await db.flush()
    await write_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_id=user.id,
        action="ai.knowledge_created",
        target_type="ai_knowledge_entry",
        target_id=entry.id,
    )
    await db.commit()
    await db.refresh(entry)
    return ApiResponse(data=_kb_read(entry))


async def _own_entry(db: AsyncSession, user: AuthenticatedUser, entry_id: UUID) -> AIKnowledgeEntry:
    entry = (
        await db.execute(
            select(AIKnowledgeEntry).where(
                AIKnowledgeEntry.id == entry_id, AIKnowledgeEntry.tenant_id == user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundError("Knowledge entry not found")
    return entry


@router.put("/knowledge/{entry_id}", response_model=ApiResponse[KnowledgeEntryRead])
async def update_knowledge(
    entry_id: UUID,
    body: KnowledgeEntryWrite,
    user: AuthenticatedUser = Depends(require_ai_manager),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[KnowledgeEntryRead]:
    entry = await _own_entry(db, user, entry_id)
    for key, value in body.model_dump().items():
        setattr(entry, key, value)
    await write_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_id=user.id,
        action="ai.knowledge_updated",
        target_type="ai_knowledge_entry",
        target_id=entry.id,
    )
    await db.commit()
    await db.refresh(entry)
    return ApiResponse(data=_kb_read(entry))


@router.delete("/knowledge/{entry_id}", status_code=204)
async def delete_knowledge(
    entry_id: UUID,
    user: AuthenticatedUser = Depends(require_ai_manager),
    db: AsyncSession = Depends(get_db),
) -> None:
    entry = await _own_entry(db, user, entry_id)
    await db.delete(entry)
    await write_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_id=user.id,
        action="ai.knowledge_deleted",
        target_type="ai_knowledge_entry",
        target_id=entry_id,
    )
    await db.commit()


# --- super admin --------------------------------------------------------
@router.get("/admin/health", response_model=ApiResponse[dict[str, Any]])
async def ai_health(
    _user: AuthenticatedUser = Depends(require_super_admin), db: AsyncSession = Depends(get_db)
) -> ApiResponse[dict[str, Any]]:
    return ApiResponse(data=await usage.provider_health_summary(db))


@router.post("/admin/health/check", response_model=ApiResponse[dict[str, Any]])
async def ai_health_check(
    _user: AuthenticatedUser = Depends(require_super_admin),
) -> ApiResponse[dict[str, Any]]:
    provider = get_ai_provider()
    if provider is None:
        return ApiResponse(data={"ok": False, "latency_ms": None, "error_code": "not_configured"})
    result = await provider.health_check()
    return ApiResponse(
        data={"ok": result.ok, "latency_ms": result.latency_ms, "error_code": result.error_code}
    )


async def _tenant_settings_read(db: AsyncSession, tenant_id: UUID) -> TenantAISettingsRead:
    row = await db.get(AITenantSettings, tenant_id)
    return TenantAISettingsRead(
        tenant_id=tenant_id,
        enabled=row.enabled if row else True,
        daily_message_limit=row.daily_message_limit if row else None,
        used_today=await usage.used_today(db, tenant_id=tenant_id),
    )


@router.get("/admin/tenants/{tenant_id}/settings", response_model=ApiResponse[TenantAISettingsRead])
async def get_tenant_ai_settings(
    tenant_id: UUID,
    _user: AuthenticatedUser = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TenantAISettingsRead]:
    if await db.get(Tenant, tenant_id) is None:
        raise NotFoundError("Tenant not found")
    return ApiResponse(data=await _tenant_settings_read(db, tenant_id))


@router.put("/admin/tenants/{tenant_id}/settings", response_model=ApiResponse[TenantAISettingsRead])
async def put_tenant_ai_settings(
    tenant_id: UUID,
    body: TenantAISettingsWrite,
    user: AuthenticatedUser = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TenantAISettingsRead]:
    if await db.get(Tenant, tenant_id) is None:
        raise NotFoundError("Tenant not found")
    row = await db.get(AITenantSettings, tenant_id)
    if row is None:
        row = AITenantSettings(tenant_id=tenant_id)
        db.add(row)
    row.enabled = body.enabled
    row.daily_message_limit = body.daily_message_limit
    row.updated_by = user.id
    await write_audit_log(
        db,
        tenant_id=tenant_id,
        actor_id=user.id,
        action="ai.tenant_settings_updated",
        target_type="tenant",
        target_id=tenant_id,
        metadata={"enabled": body.enabled, "daily_message_limit": body.daily_message_limit},
    )
    await db.commit()
    return ApiResponse(data=await _tenant_settings_read(db, tenant_id))


# --- customer assistant (public, feature-flagged) -----------------------
@public_router.post("/{tenant_slug}/chat", response_model=ApiResponse[CustomerChatResult])
async def public_customer_chat(
    tenant_slug: str,
    body: CustomerChatRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CustomerChatResult]:
    result = await customer_chat(
        db,
        tenant_slug=tenant_slug[:63],
        message=body.message,
        history=[CustomerTurn(role=t.role, content=t.content) for t in body.history],
        language_preference=body.language,
        client_ip=client_ip(request),
    )
    return ApiResponse(data=CustomerChatResult(**result))
