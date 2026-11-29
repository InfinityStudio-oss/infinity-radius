"""Customer lookup. Mirrors GET /customers (any tenant staff). Phones and
emails are masked; payments inside a summary only for roles that can read
payments (FRONTLINE_ROLES, as GET /payments)."""

import re
from typing import Any
from uuid import UUID

from pydantic import Field
from sqlalchemy import or_, select

from app.core.roles import FRONTLINE_ROLES, TENANT_STAFF_ROLES
from app.models.finance import Transaction
from app.models.network import Customer, Package, Subscription
from app.services.ai.security import mask_email, mask_phone, mask_reference
from app.services.ai.tool_registry import AITool, ToolArgs, ToolContext, register
from app.services.ai.tools import full_name, money, when


class SearchCustomersArgs(ToolArgs):
    query: str = Field(
        min_length=2,
        max_length=60,
        description="Part of a customer's name, customer number, username, or phone digits.",
    )
    limit: int = Field(default=10, ge=1, le=10)


class CustomerIdArgs(ToolArgs):
    customer_id: UUID = Field(description="A customer id returned by search_customers.")


def _customer_row(c: Customer) -> dict[str, Any]:
    return {
        "customer_id": str(c.id),
        "customer_number": c.customer_number,
        "name": full_name(c.first_name, c.last_name),
        "phone": mask_phone(c.phone),
        "status": c.status,
    }


async def _search(ctx: ToolContext, args: SearchCustomersArgs) -> dict[str, Any]:
    like = f"%{args.query}%"
    conditions = [
        Customer.first_name.ilike(like),
        Customer.last_name.ilike(like),
        Customer.customer_number.ilike(like),
        Customer.username.ilike(like),
    ]
    digits = re.sub(r"\D", "", args.query)
    if len(digits) >= 4:
        conditions.append(Customer.phone.like(f"%{digits}%"))
    rows = (
        await ctx.db.execute(
            select(Customer)
            .where(Customer.tenant_id == ctx.tenant_id, or_(*conditions))
            .order_by(Customer.created_at.desc())
            .limit(args.limit)
        )
    ).scalars()
    customers = [_customer_row(c) for c in rows]
    return {"count": len(customers), "customers": customers}


async def _load(ctx: ToolContext, customer_id: UUID) -> Customer | None:
    return (
        await ctx.db.execute(
            select(Customer).where(Customer.id == customer_id, Customer.tenant_id == ctx.tenant_id)
        )
    ).scalar_one_or_none()


async def _subscriptions(ctx: ToolContext, customer_id: UUID, limit: int) -> list[dict[str, Any]]:
    rows = await ctx.db.execute(
        select(Subscription, Package.name)
        .join(Package, Package.id == Subscription.package_id)
        .where(Subscription.tenant_id == ctx.tenant_id, Subscription.customer_id == customer_id)
        .order_by(Subscription.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "package": package_name,
            "status": sub.status,
            "activated_at": when(sub.activated_at),
            "expires_at": when(sub.expires_at),
        }
        for sub, package_name in rows.all()
    ]


async def _summary(ctx: ToolContext, args: CustomerIdArgs) -> dict[str, Any]:
    customer = await _load(ctx, args.customer_id)
    if customer is None:
        return {"found": False}
    data: dict[str, Any] = {"found": True, **_customer_row(customer)}
    data["email"] = mask_email(customer.email)
    data["subscriptions"] = await _subscriptions(ctx, customer.id, 3)
    if ctx.has_role(*FRONTLINE_ROLES):
        payments = await ctx.db.execute(
            select(Transaction)
            .where(Transaction.tenant_id == ctx.tenant_id, Transaction.customer_id == customer.id)
            .order_by(Transaction.created_at.desc())
            .limit(5)
        )
        data["recent_payments"] = [
            {
                "reference": mask_reference(t.reference),
                "amount": money(t.amount),
                "status": t.status,
                "created_at": when(t.created_at),
                "activation_status": t.activation_status,
            }
            for t in payments.scalars()
        ]
    return data


async def _subscription(ctx: ToolContext, args: CustomerIdArgs) -> dict[str, Any]:
    customer = await _load(ctx, args.customer_id)
    if customer is None:
        return {"found": False}
    subs = await _subscriptions(ctx, customer.id, 1)
    return {
        "found": True,
        "customer_number": customer.customer_number,
        "latest_subscription": subs[0] if subs else None,
    }


register(
    AITool(
        name="search_customers",
        description=(
            "Find customers of the user's business by name, customer number, username or phone "
            "digits. Phones are masked."
        ),
        args_model=SearchCustomersArgs,
        handler=_search,
        scopes=frozenset({"operator"}),
        roles=frozenset(TENANT_STAFF_ROLES),
        source="customers",
        audit_action="ai.customer_lookup",
    )
)
register(
    AITool(
        name="get_customer_summary",
        description=(
            "One customer's profile, latest subscriptions and (if permitted) recent payments. "
            "Needs a customer_id from search_customers."
        ),
        args_model=CustomerIdArgs,
        handler=_summary,
        scopes=frozenset({"operator"}),
        roles=frozenset(TENANT_STAFF_ROLES),
        source="customers",
        audit_action="ai.customer_lookup",
    )
)
register(
    AITool(
        name="get_customer_subscription",
        description=(
            "The latest subscription (package, status, activation and expiry) for one customer_id."
        ),
        args_model=CustomerIdArgs,
        handler=_subscription,
        scopes=frozenset({"operator"}),
        roles=frozenset(TENANT_STAFF_ROLES),
        source="subscriptions",
        audit_action="ai.customer_lookup",
    )
)
