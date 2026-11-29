"""Customer payment transactions — read-only, thin route handlers.

Populated once app.integrations.selcom's Collection API is implemented;
until then this legitimately (not fabricated) returns an empty list."""

from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantContext, require_tenant_role
from app.core.pagination import ListParams, build_pagination_meta, list_params
from app.core.roles import FRONTLINE_ROLES
from app.db.session import get_db
from app.schemas.envelope import ApiListResponse, ApiResponse
from app.schemas.finance import TransactionRead
from app.services.payments import PaymentService

router = APIRouter()


@router.get("", response_model=ApiListResponse[TransactionRead])
async def list_payments(
    params: ListParams = Depends(list_params),
    date_from: date | None = Query(default=None, description="Created on/after (YYYY-MM-DD)"),
    date_to: date | None = Query(default=None, description="Created on/before (YYYY-MM-DD)"),
    amount_min: Decimal | None = Query(default=None, ge=0, max_digits=14, decimal_places=2),
    amount_max: Decimal | None = Query(default=None, ge=0, max_digits=14, decimal_places=2),
    ctx: TenantContext = Depends(require_tenant_role(*FRONTLINE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiListResponse[TransactionRead]:
    """Every payment row for the caller's tenant — Collections and captive
    portal payments alike. Exact-match filters (status, transaction_type,
    payment_provider, channel) come through the generic list params."""
    service = PaymentService(db)
    items, total = await service.list(
        tenant_id=ctx.tenant_id,
        params=params,
        date_from=date_from,
        date_to=date_to,
        amount_min=amount_min,
        amount_max=amount_max,
    )
    return ApiListResponse(
        data=[TransactionRead.from_transaction(item) for item in items],
        meta=build_pagination_meta(total=total, params=params),
    )


@router.get("/{transaction_id}", response_model=ApiResponse[TransactionRead])
async def get_payment(
    transaction_id: UUID,
    ctx: TenantContext = Depends(require_tenant_role(*FRONTLINE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TransactionRead]:
    service = PaymentService(db)
    transaction = await service.get(tenant_id=ctx.tenant_id, transaction_id=transaction_id)
    return ApiResponse(data=TransactionRead.from_transaction(transaction))
