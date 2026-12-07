"""Keeps platform subscription payments out of every tenant-facing query.

A business paying Infinity Billing is stored as a `transactions` row with
transaction_type = PLATFORM_SUBSCRIPTION, so the shared Selcom provider,
its webhook and its reconciliation sweep handle it exactly like any other
Selcom payment. But that row is NOT the tenant's revenue: it must never
appear in the tenant's Collections, Payments, dashboard, reports, AI tools,
notification feed or the Platform Admin's gateway views.

Instead of adding a filter to each of those queries (and relying on every
future query to remember it), every ORM SELECT/UPDATE/DELETE on
Transaction gets `transaction_type IS DISTINCT FROM 'PLATFORM_SUBSCRIPTION'`
added automatically. IS DISTINCT FROM keeps legacy NULL-type rows visible.

Code that legitimately works on these rows opts in per statement with
`.execution_options(include_platform_billing=True)` (see
`with_platform_billing`): the platform subscription service and the
platform-wide provider lookups (webhook by reference, reconciliation by id
or provider). Column refreshes and lazy loads of an already-loaded row are
never filtered.
"""

from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.core.enums import TransactionType
from app.models.finance import Transaction

INCLUDE_PLATFORM_BILLING = "include_platform_billing"


def with_platform_billing[S](stmt: S) -> S:
    """Marks one statement as allowed to see platform subscription rows."""
    return stmt.execution_options(**{INCLUDE_PLATFORM_BILLING: True})  # type: ignore[attr-defined, no-any-return]


@event.listens_for(Session, "do_orm_execute")
def _hide_platform_billing(state: ORMExecuteState) -> None:
    if state.is_column_load or state.is_relationship_load:
        return
    if not (state.is_select or state.is_update or state.is_delete):
        return
    if state.execution_options.get(INCLUDE_PLATFORM_BILLING):
        return
    state.statement = state.statement.options(
        with_loader_criteria(
            Transaction,
            _criteria,
            include_aliases=True,
        )
    )


def _criteria(cls: Any) -> Any:
    return cls.transaction_type.is_distinct_from(TransactionType.PLATFORM_SUBSCRIPTION.value)
