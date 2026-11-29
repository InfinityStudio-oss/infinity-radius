"""Withdrawals (read-only, FINANCE_ROLES as GET /payouts) and the one
proposable action: contacting Infinity Billing support. Proposing only
records a suggestion — nothing is sent until the user confirms it."""

from typing import Any, Literal

from pydantic import Field
from sqlalchemy import func, select

from app.core.roles import FINANCE_ROLES, TENANT_STAFF_ROLES, Role
from app.models.finance import Withdrawal
from app.services.ai import actions
from app.services.ai.tool_registry import AITool, ToolArgs, ToolContext, register
from app.services.ai.tools import money, when


class WithdrawalsArgs(ToolArgs):
    status: Literal[
        "all",
        "PENDING_APPROVAL",
        "APPROVED",
        "PROCESSING",
        "AMBIGUOUS",
        "SUCCESS",
        "FAILED",
        "REJECTED",
    ] = "all"
    limit: int = Field(default=10, ge=1, le=20)


class ContactSupportArgs(ToolArgs):
    subject: str = Field(min_length=3, max_length=120, description="Short subject line.")
    message: str = Field(
        min_length=10,
        max_length=1500,
        description=(
            "What the user needs help with, in their words, plus relevant facts you found. No "
            "secrets."
        ),
    )


async def _withdrawals(ctx: ToolContext, args: WithdrawalsArgs) -> dict[str, Any]:
    where = [Withdrawal.tenant_id == ctx.tenant_id]
    if args.status != "all":
        where.append(Withdrawal.status == args.status)
    total = (
        await ctx.db.execute(select(func.count()).select_from(Withdrawal).where(*where))
    ).scalar_one()
    rows = await ctx.db.execute(
        select(Withdrawal).where(*where).order_by(Withdrawal.created_at.desc()).limit(args.limit)
    )
    return {
        "total": int(total),
        "withdrawals": [
            {
                "amount": money(w.amount),
                "status": w.status,
                "requested_at": when(w.created_at),
                "completed_at": when(w.completed_at),
            }
            for w in rows.scalars()
        ],
        "note": "Withdrawals are requested and approved only on the Withdrawals page.",
    }


async def _propose_contact(ctx: ToolContext, args: ContactSupportArgs) -> dict[str, Any]:
    assert ctx.user is not None
    proposal = await actions.propose(
        ctx.db,
        user=ctx.user,
        tenant_id=ctx.tenant_id,
        conversation_id=ctx.conversation_id,
        action_type="contact_support",
        payload=args.model_dump(),
    )
    return {
        "proposal": {
            "proposal_id": str(proposal.id),
            "action_type": "contact_support",
            "subject": args.subject,
            "message": args.message,
        },
        "status": "awaiting_user_confirmation",
        "note": "Nothing has been sent. The user must press Confirm in the panel.",
    }


register(
    AITool(
        name="list_withdrawals",
        description="The business's withdrawal requests and their statuses. Read-only.",
        args_model=WithdrawalsArgs,
        handler=_withdrawals,
        scopes=frozenset({"operator"}),
        roles=frozenset(FINANCE_ROLES),
        source="withdrawals",
    )
)
register(
    AITool(
        name="propose_contact_support",
        description=(
            "Prepare a message to Infinity Billing support for the user to review and confirm. Use "
            "when "
            "an issue needs a human: completed payment but service inactive, repeated payment "
            "failures, "
            "outages, refunds, account disputes, gateway errors, or anything you can't resolve. "
            "Does not send anything by itself."
        ),
        args_model=ContactSupportArgs,
        handler=_propose_contact,
        scopes=frozenset({"operator", "super_admin"}),
        roles=frozenset({*TENANT_STAFF_ROLES, Role.SUPER_ADMIN}),
        source="support",
    )
)
