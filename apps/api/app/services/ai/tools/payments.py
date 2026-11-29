"""Payment lookups. Mirrors GET /payments (FRONTLINE_ROLES). Read-only:
nothing here can initiate, resend, refund or alter a payment."""

from typing import Any, Literal

from pydantic import Field
from sqlalchemy import func, select

from app.core.enums import CollectionStatus
from app.core.roles import FRONTLINE_ROLES
from app.models.finance import Transaction
from app.models.network import Customer
from app.services.ai.security import mask_phone, mask_reference
from app.services.ai.tool_registry import AITool, ToolArgs, ToolContext, register
from app.services.ai.tools import (
    FAILED_PAYMENT_STATUSES,
    PENDING_PAYMENT_STATUSES,
    full_name,
    money,
    period_start,
    when,
)


class RecentPaymentsArgs(ToolArgs):
    outcome: Literal["successful", "failed", "pending", "all"] = "all"
    period: Literal["today", "7d", "30d"] = "today"
    limit: int = Field(default=10, ge=1, le=20)


class PaymentStatusArgs(ToolArgs):
    reference: str = Field(
        min_length=4, max_length=64, description="The payment reference/order id (or its ending)."
    )


class PendingArgs(ToolArgs):
    limit: int = Field(default=10, ge=1, le=20)


def _row(t: Transaction, customer: Customer | None) -> dict[str, Any]:
    return {
        "reference": mask_reference(t.reference),
        "amount": money(t.amount),
        "status": t.status,
        "channel": t.channel,
        "customer": full_name(customer.first_name, customer.last_name) if customer else None,
        "payer_phone": mask_phone(t.payer_phone),
        "created_at": when(t.created_at),
        "completed_at": when(t.completed_at),
        "service_activation": t.activation_status,
    }


def _statuses(outcome: str) -> set[str] | None:
    if outcome == "successful":
        return {CollectionStatus.COMPLETED.value}
    if outcome == "failed":
        return set(FAILED_PAYMENT_STATUSES)
    if outcome == "pending":
        return set(PENDING_PAYMENT_STATUSES)
    return None


async def _recent(ctx: ToolContext, args: RecentPaymentsArgs) -> dict[str, Any]:
    start = period_start(args.period)
    where = [Transaction.tenant_id == ctx.tenant_id, Transaction.created_at >= start]
    statuses = _statuses(args.outcome)
    if statuses is not None:
        where.append(Transaction.status.in_(statuses))
    totals = (
        await ctx.db.execute(
            select(func.count(), func.coalesce(func.sum(Transaction.amount), 0)).where(*where)
        )
    ).one()
    rows = await ctx.db.execute(
        select(Transaction, Customer)
        .outerjoin(Customer, Customer.id == Transaction.customer_id)
        .where(*where)
        .order_by(Transaction.created_at.desc())
        .limit(args.limit)
    )
    return {
        "outcome": args.outcome,
        "period": args.period,
        "total_count": int(totals[0]),
        "total_amount": money(totals[1]),
        "shown": [_row(t, c) for t, c in rows.all()],
    }


async def _status(ctx: ToolContext, args: PaymentStatusArgs) -> dict[str, Any]:
    rows = await ctx.db.execute(
        select(Transaction, Customer)
        .outerjoin(Customer, Customer.id == Transaction.customer_id)
        .where(
            Transaction.tenant_id == ctx.tenant_id,
            Transaction.reference.endswith(args.reference, autoescape=True),
        )
        .order_by(Transaction.created_at.desc())
        .limit(3)
    )
    matches = [_row(t, c) for t, c in rows.all()]
    return {"found": bool(matches), "matches": matches}


async def _pending(ctx: ToolContext, args: PendingArgs) -> dict[str, Any]:
    return await _recent(ctx, RecentPaymentsArgs(outcome="pending", period="7d", limit=args.limit))


for name, desc, model, handler in (
    (
        "list_recent_payments",
        "Customer payments for the user's business, filtered by outcome "
        "(successful/failed/pending/all) "
        "and period (today/7d/30d), with count and total amount.",
        RecentPaymentsArgs,
        _recent,
    ),
    (
        "get_payment_status",
        "Status of a specific payment by its reference (or the reference's ending), including "
        "whether "
        "the customer's service was activated.",
        PaymentStatusArgs,
        _status,
    ),
    (
        "list_pending_payments",
        "Payments from the last 7 days still awaiting a final result.",
        PendingArgs,
        _pending,
    ),
):
    register(
        AITool(
            name=name,
            description=desc,
            args_model=model,
            handler=handler,
            scopes=frozenset({"operator"}),
            roles=frozenset(FRONTLINE_ROLES),
            source="payments",
            audit_action="ai.payment_lookup",
        )
    )
