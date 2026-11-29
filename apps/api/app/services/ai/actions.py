"""AI action proposals: propose → user confirms → RBAC re-checked → execute
→ audit.

The model can only *propose*. Execution happens solely from the confirm
endpoint, called by the same signed-in user, and only for action types in
ACTIONS. Financial and destructive operations are deliberately absent and
can never be registered here (see FORBIDDEN_ACTION_TYPES).
"""

import datetime as dt
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError, NotFoundError
from app.core.roles import TENANT_STAFF_ROLES, Role
from app.core.security import AuthenticatedUser
from app.models.ai import AIActionProposal
from app.models.tenancy import Profile, Tenant
from app.schemas.contact import ContactInquiryRequest
from app.services.audit import write_audit_log
from app.services.contact import ContactService

PROPOSAL_TTL = dt.timedelta(minutes=15)

FORBIDDEN_ACTION_TYPES = frozenset(
    {
        "initiate_payment",
        "initiate_collection",
        "resend_stk",
        "request_withdrawal",
        "approve_withdrawal",
        "reject_withdrawal",
        "reverse_transaction",
        "refund_payment",
        "change_settlement_destination",
        "change_gateway_credentials",
        "disconnect_gateway",
        "adjust_ledger",
        "delete_customer",
        "change_subscription",
        "create_vouchers",
        "modify_router",
    }
)


class ContactSupportPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    subject: str = Field(min_length=3, max_length=120)
    message: str = Field(min_length=10, max_length=1500)


@dataclass(frozen=True)
class ActionDef:
    payload_model: type[BaseModel]
    roles: frozenset[str]
    execute: Callable[[AsyncSession, AuthenticatedUser, BaseModel], Awaitable[dict[str, Any]]]


async def _contact_support(
    db: AsyncSession, user: AuthenticatedUser, payload: BaseModel
) -> dict[str, Any]:
    assert isinstance(payload, ContactSupportPayload)
    if not user.email:
        raise ApiError(code="email_required", message="Your account has no email to reply to.")
    profile = await db.get(Profile, user.id)
    tenant = await db.get(Tenant, user.tenant_id) if user.tenant_id else None
    name = (profile.full_name if profile else None) or user.email.split("@")[0]
    try:
        inquiry = ContactInquiryRequest(
            name=name[:120] if len(name) >= 2 else "Infinity Billing user",
            email=user.email,
            business=tenant.name if tenant else None,
            message=f"[Sent via Infinity AI]\nSubject: {payload.subject}\n\n{payload.message}",
        )
    except ValidationError as exc:
        raise ApiError(
            code="email_required", message="Your account email can't receive a reply."
        ) from exc
    await ContactService().submit(inquiry)
    return {"sent": True}


ACTIONS: dict[str, ActionDef] = {
    "contact_support": ActionDef(
        payload_model=ContactSupportPayload,
        roles=frozenset({*TENANT_STAFF_ROLES, Role.SUPER_ADMIN}),
        execute=_contact_support,
    ),
}
assert not FORBIDDEN_ACTION_TYPES & ACTIONS.keys()


class ActionNotAllowedError(ApiError):
    def __init__(self, message: str = "This action can't be performed by Infinity AI.") -> None:
        super().__init__(code="ai_action_not_allowed", message=message, status_code=403)


async def propose(
    db: AsyncSession,
    *,
    user: AuthenticatedUser,
    tenant_id: UUID | None,
    conversation_id: UUID | None,
    action_type: str,
    payload: dict[str, Any],
) -> AIActionProposal:
    definition = ACTIONS.get(action_type)
    if definition is None or not user.has_role(*definition.roles):
        raise ActionNotAllowedError()
    validated = definition.payload_model.model_validate(payload)
    proposal = AIActionProposal(
        tenant_id=tenant_id,
        user_id=user.id,
        conversation_id=conversation_id,
        action_type=action_type,
        payload=validated.model_dump(),
        status="proposed",
        expires_at=dt.datetime.now(dt.UTC) + PROPOSAL_TTL,
    )
    db.add(proposal)
    await db.flush()
    await write_audit_log(
        db,
        tenant_id=tenant_id,
        actor_id=user.id,
        action="ai.action_proposed",
        target_type="ai_action_proposal",
        target_id=proposal.id,
        metadata={"action_type": action_type},
    )
    return proposal


async def decide(
    db: AsyncSession, *, user: AuthenticatedUser, proposal_id: UUID, approve: bool
) -> AIActionProposal:
    proposal = (
        await db.execute(
            select(AIActionProposal)
            .where(AIActionProposal.id == proposal_id, AIActionProposal.user_id == user.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    # Same answer for "not yours" and "doesn't exist".
    if proposal is None or proposal.tenant_id != user.tenant_id:
        raise NotFoundError("Action not found")
    if proposal.status != "proposed":
        raise ApiError(
            code="ai_action_already_decided",
            message="This action was already handled.",
            status_code=409,
        )
    now = dt.datetime.now(dt.UTC)
    if proposal.expires_at <= now:
        proposal.status = "expired"
        proposal.decided_at = now
        await db.flush()
        raise ApiError(
            code="ai_action_expired",
            message="This suggestion has expired. Ask again.",
            status_code=410,
        )

    definition = ACTIONS.get(proposal.action_type)
    # RBAC re-checked at execution time, against the caller's roles now.
    if definition is None or not user.has_role(*definition.roles):
        raise ActionNotAllowedError()

    proposal.decided_at = now
    if not approve:
        proposal.status = "rejected"
        await write_audit_log(
            db,
            tenant_id=proposal.tenant_id,
            actor_id=user.id,
            action="ai.action_rejected",
            target_type="ai_action_proposal",
            target_id=proposal.id,
            metadata={"action_type": proposal.action_type},
        )
        await db.flush()
        return proposal

    try:
        payload = definition.payload_model.model_validate(proposal.payload)
    except ValidationError as exc:
        raise ActionNotAllowedError("This suggestion is no longer valid.") from exc
    await write_audit_log(
        db,
        tenant_id=proposal.tenant_id,
        actor_id=user.id,
        action="ai.action_approved",
        target_type="ai_action_proposal",
        target_id=proposal.id,
        metadata={"action_type": proposal.action_type},
    )
    try:
        await definition.execute(db, user, payload)
    except ApiError:
        proposal.status = "failed"
        await db.flush()
        raise
    proposal.status = "executed"
    await write_audit_log(
        db,
        tenant_id=proposal.tenant_id,
        actor_id=user.id,
        action="ai.support_request_sent"
        if proposal.action_type == "contact_support"
        else "ai.action_executed",
        target_type="ai_action_proposal",
        target_id=proposal.id,
        metadata={"action_type": proposal.action_type},
    )
    await db.flush()
    return proposal
