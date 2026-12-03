"""Super Admin view of every tenant's payment setup: fund-custody mode,
collection gateway choice, connected gateways (state only — never any
credential, not even a masked hint), recent payment volume and open
withdrawals. Read-only; aggregates are computed in SQL with exact
NUMERIC sums, never floats."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import CollectionStatus, SettlementMode, WithdrawalStatus
from app.models.finance import TenantSettlementConfig, Transaction, Withdrawal
from app.models.payment_gateways import TenantPaymentGateway, TenantPaymentPreference
from app.models.tenancy import Tenant
from app.payment_gateways.registry import get_provider_registry
from app.payment_gateways.routing import CollectionRoute, GatewayStatus
from app.schemas.payment_gateways import (
    AdminGatewayRead,
    AdminPaymentInfrastructureRead,
    AdminProviderSummaryRead,
    AdminTenantPaymentRow,
)

_FAILED = (
    CollectionStatus.FAILED,
    CollectionStatus.DECLINED,
    CollectionStatus.REJECTED,
    CollectionStatus.EXPIRED,
)
_OPEN_WITHDRAWALS = (
    WithdrawalStatus.DRAFT,
    WithdrawalStatus.PENDING_APPROVAL,
    WithdrawalStatus.APPROVED,
    WithdrawalStatus.PROCESSING,
    WithdrawalStatus.AMBIGUOUS,
)
_NEEDS_ATTENTION = (
    GatewayStatus.INVALID_CREDENTIALS,
    GatewayStatus.PROVIDER_UNAVAILABLE,
    GatewayStatus.CONFIGURATION_INCOMPLETE,
)


class PaymentInfrastructureService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def overview(self) -> AdminPaymentInfrastructureRead:
        since = datetime.now(UTC) - timedelta(days=30)

        tenants = (
            await self.db.execute(
                select(Tenant.id, Tenant.name, Tenant.status).order_by(Tenant.name)
            )
        ).all()

        modes = {
            row.tenant_id: row.mode
            for row in (
                await self.db.execute(
                    select(TenantSettlementConfig.tenant_id, TenantSettlementConfig.mode).where(
                        TenantSettlementConfig.is_active.is_(True)
                    )
                )
            ).all()
        }
        preferences = {
            p.tenant_id: p
            for p in (await self.db.execute(select(TenantPaymentPreference))).scalars().all()
        }
        gateways_by_tenant: dict[UUID, list[TenantPaymentGateway]] = defaultdict(list)
        for g in (
            await self.db.execute(
                select(TenantPaymentGateway).order_by(TenantPaymentGateway.created_at)
            )
        ).scalars():
            gateways_by_tenant[g.tenant_id].append(g)

        completed = {
            row.tenant_id: (row.n, row.total)
            for row in (
                await self.db.execute(
                    select(
                        Transaction.tenant_id,
                        func.count().label("n"),
                        func.coalesce(func.sum(Transaction.amount), 0).label("total"),
                    )
                    .where(
                        Transaction.status == CollectionStatus.COMPLETED,
                        Transaction.created_at >= since,
                    )
                    .group_by(Transaction.tenant_id)
                )
            ).all()
        }
        failed = {
            row.tenant_id: row.n
            for row in (
                await self.db.execute(
                    select(Transaction.tenant_id, func.count().label("n"))
                    .where(Transaction.status.in_(_FAILED), Transaction.created_at >= since)
                    .group_by(Transaction.tenant_id)
                )
            ).all()
        }
        open_withdrawals = {
            row.tenant_id: row.n
            for row in (
                await self.db.execute(
                    select(Withdrawal.tenant_id, func.count().label("n"))
                    .where(Withdrawal.status.in_(_OPEN_WITHDRAWALS))
                    .group_by(Withdrawal.tenant_id)
                )
            ).all()
        }

        registry = get_provider_registry()
        rows: list[AdminTenantPaymentRow] = []
        for tenant in tenants:
            preference = preferences.get(tenant.id)
            default_id = preference.default_gateway_id if preference else None
            gateways = [
                AdminGatewayRead(
                    id=g.id,
                    provider=g.provider,
                    provider_name=(
                        d.name if (d := registry.get_definition(g.provider)) else g.provider
                    ),
                    display_name=g.display_name,
                    environment=g.environment,
                    status=g.status,
                    is_enabled=g.is_enabled,
                    is_default=g.id == default_id,
                    credential_state="configured",
                    last_verified_at=g.last_verified_at,
                    last_webhook_at=g.last_webhook_at,
                )
                for g in gateways_by_tenant.get(tenant.id, [])
            ]
            count, volume = completed.get(tenant.id, (0, Decimal("0")))
            rows.append(
                AdminTenantPaymentRow(
                    tenant_id=tenant.id,
                    tenant_name=tenant.name,
                    tenant_status=tenant.status,
                    settlement_mode=modes.get(
                        tenant.id, SettlementMode.DIRECT_MERCHANT_SETTLEMENT.value
                    ),
                    collection_gateway=(
                        preference.collection_gateway
                        if preference
                        else CollectionRoute.INFINITY_BILLING.value
                    ),
                    collection_gateway_explicit=preference is not None,
                    gateways=gateways,
                    completed_payments_30d=count,
                    completed_volume_30d_tzs=Decimal(volume).quantize(Decimal("0.01")),
                    failed_payments_30d=failed.get(tenant.id, 0),
                    open_withdrawals=open_withdrawals.get(tenant.id, 0),
                )
            )

        all_gateways = [g for gs in gateways_by_tenant.values() for g in gs]
        return AdminPaymentInfrastructureRead(
            tenants=len(rows),
            tenants_on_own_gateway=sum(
                1 for r in rows if r.collection_gateway == CollectionRoute.TENANT_GATEWAY.value
            ),
            gateways_connected=sum(
                1 for g in all_gateways if g.status == GatewayStatus.CONNECTED and g.is_enabled
            ),
            gateways_needing_attention=sum(1 for g in all_gateways if g.status in _NEEDS_ATTENTION),
            open_withdrawals=sum(open_withdrawals.values()),
            rows=rows,
            providers=[
                AdminProviderSummaryRead(
                    key=d.key,
                    name=d.name,
                    availability=d.availability.value,
                    integrations=len(mine := [g for g in all_gateways if g.provider == d.key]),
                    verified=sum(1 for g in mine if g.status == GatewayStatus.CONNECTED),
                    needing_attention=sum(1 for g in mine if g.status in _NEEDS_ATTENTION),
                    last_webhook_at=max(
                        (g.last_webhook_at for g in mine if g.last_webhook_at), default=None
                    ),
                )
                for d in registry.list_definitions()
            ],
        )
