from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import DomainValidationError, NotFoundError
from app.core.pagination import ListParams
from app.models.finance import Transaction
from app.repositories.finance import TransactionRepository


class PaymentService:
    """Read-only: transactions are written by the Selcom Collection webhook
    handler once that integration is implemented — see
    apps/api/app/integrations/selcom/. Never fabricated here."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = TransactionRepository(db)

    async def list(
        self,
        *,
        tenant_id: UUID,
        params: ListParams,
        date_from: date | None = None,
        date_to: date | None = None,
        amount_min: Decimal | None = None,
        amount_max: Decimal | None = None,
    ) -> tuple[list[Transaction], int]:
        """Dates are calendar days in the operating timezone
        (Africa/Dar_es_Salaam), both inclusive; amounts are exact NUMERIC
        comparisons, both inclusive."""
        if date_from and date_to and date_from > date_to:
            raise DomainValidationError("date_from must be on or before date_to")
        if amount_min is not None and amount_max is not None and amount_min > amount_max:
            raise DomainValidationError("amount_min must not exceed amount_max")

        zone = ZoneInfo(get_settings().default_timezone)
        conditions: list[ColumnElement[bool]] = []
        if date_from:
            conditions.append(Transaction.created_at >= datetime.combine(date_from, time.min, zone))
        if date_to:
            next_day = datetime.combine(date_to + timedelta(days=1), time.min, zone)
            conditions.append(Transaction.created_at < next_day)
        if amount_min is not None:
            conditions.append(Transaction.amount >= amount_min)
        if amount_max is not None:
            conditions.append(Transaction.amount <= amount_max)
        return await self.repo.list_paginated(
            tenant_id=tenant_id, params=params, extra_conditions=conditions
        )

    async def get(self, *, tenant_id: UUID, transaction_id: UUID) -> Transaction:
        transaction = await self.repo.get_by_id(tenant_id=tenant_id, id=transaction_id)
        if transaction is None:
            raise NotFoundError("Transaction not found")
        return transaction
