from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import PackageAccessType, PackageActivationType, PackageStatus
from app.core.errors import DomainValidationError, NotFoundError
from app.core.pagination import ListParams
from app.models.network import Package
from app.repositories.billing import PackageRepository
from app.services.audit import write_audit_log


def require_access_type(package: Package, access_type: PackageAccessType) -> None:
    """Refuse to sell a package through a channel the tenant turned off for
    it (e.g. a PPPoE-only package offered as a voucher)."""
    if str(access_type) not in (package.access_types or []):
        raise DomainValidationError(f"This package is not available for {access_type.value} access")


class PackageService:
    """WiFi access plans. Every package is created by the tenant themselves —
    nothing here is ever seeded as a default/sample offering."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = PackageRepository(db)

    async def list_active_packages(self, *, tenant_id: UUID) -> list[Package]:
        """For the public captive portal — only ever this tenant's own
        active packages, resolved from a signed router token, never a
        tenant_id taken directly from client input."""
        stmt = select(Package).where(
            Package.tenant_id == tenant_id,
            Package.status == PackageStatus.ACTIVE,
            Package.access_types.contains([PackageAccessType.HOTSPOT.value]),
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list(self, *, tenant_id: UUID, params: ListParams) -> tuple[list[Package], int]:
        return await self.repo.list_paginated(tenant_id=tenant_id, params=params)

    async def get(self, *, tenant_id: UUID, package_id: UUID) -> Package:
        package = await self.repo.get_by_id(tenant_id=tenant_id, id=package_id)
        if package is None:
            raise NotFoundError("Package not found")
        return package

    async def create(
        self,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        name: str,
        description: str | None,
        price_tzs: Decimal,
        duration_minutes: int | None,
        bytes_limit: int | None,
        download_speed_kbps: int | None,
        upload_speed_kbps: int | None,
        device_limit: int,
        simultaneous_sessions: int,
        activation_type: PackageActivationType,
        status: PackageStatus,
        access_types: Sequence[PackageAccessType] | None = None,
    ) -> Package:
        package = await self.repo.create(
            tenant_id=tenant_id,
            name=name,
            description=description,
            price_tzs=price_tzs,
            duration_minutes=duration_minutes,
            bytes_limit=bytes_limit,
            download_speed_kbps=download_speed_kbps,
            upload_speed_kbps=upload_speed_kbps,
            device_limit=device_limit,
            simultaneous_sessions=simultaneous_sessions,
            activation_type=str(activation_type),
            status=str(status),
            access_types=[str(a) for a in (access_types or list(PackageAccessType))],
        )
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="package.created",
            target_type="package",
            target_id=package.id,
        )
        return package

    async def update(
        self, *, tenant_id: UUID, actor_id: UUID, package_id: UUID, changes: dict[str, object]
    ) -> Package:
        """Edits apply to future sales only: existing subscriptions keep the
        expiry they were given at activation."""
        package = await self.get(tenant_id=tenant_id, package_id=package_id)
        values: dict[str, object] = {}
        for key, value in changes.items():
            if key == "access_types" and value is not None:
                values[key] = [str(a) for a in value]  # type: ignore[attr-defined]
            elif key in {"activation_type", "status"} and value is not None:
                values[key] = str(value)
            else:
                values[key] = value
        if not values:
            return package
        package = await self.repo.update(package, **values)
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="package.updated",
            target_type="package",
            target_id=package.id,
            metadata={"fields": sorted(values)},
        )
        return package
