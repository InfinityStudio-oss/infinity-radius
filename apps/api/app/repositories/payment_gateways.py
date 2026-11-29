from uuid import UUID

from sqlalchemy import select

from app.models.payment_gateways import TenantPaymentGateway, TenantPaymentPreference
from app.repositories.base import BaseRepository


class TenantPaymentGatewayRepository(BaseRepository[TenantPaymentGateway]):
    model = TenantPaymentGateway
    filterable_fields = ("provider", "environment", "status", "is_enabled")
    sortable_fields = ("created_at", "display_name")

    async def list_for_tenant(self, *, tenant_id: UUID) -> list[TenantPaymentGateway]:
        stmt = self._base_query(tenant_id=tenant_id).order_by(TenantPaymentGateway.created_at)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_public_reference(
        self, *, public_reference: str
    ) -> TenantPaymentGateway | None:
        """Webhook entry point only: the caller is a payment provider with no
        tenant context, so the unguessable public reference IS the scope."""
        stmt = select(TenantPaymentGateway).where(
            TenantPaymentGateway.public_reference == public_reference
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def list_all(self) -> list[TenantPaymentGateway]:
        """Super Admin oversight only."""
        result = await self.db.execute(
            select(TenantPaymentGateway).order_by(TenantPaymentGateway.created_at)
        )
        return list(result.scalars().all())


class TenantPaymentPreferenceRepository(BaseRepository[TenantPaymentPreference]):
    model = TenantPaymentPreference

    async def get_for_tenant(self, *, tenant_id: UUID) -> TenantPaymentPreference | None:
        result = await self.db.execute(
            select(TenantPaymentPreference).where(TenantPaymentPreference.tenant_id == tenant_id)
        )
        return result.scalar_one_or_none()

    async def get_for_tenant_for_update(self, *, tenant_id: UUID) -> TenantPaymentPreference | None:
        result = await self.db.execute(
            select(TenantPaymentPreference)
            .where(TenantPaymentPreference.tenant_id == tenant_id)
            .with_for_update()
        )
        return result.scalar_one_or_none()

    async def list_all(self) -> list[TenantPaymentPreference]:
        result = await self.db.execute(select(TenantPaymentPreference))
        return list(result.scalars().all())
