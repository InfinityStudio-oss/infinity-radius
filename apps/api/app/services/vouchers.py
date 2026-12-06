import secrets
import string
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import PackageAccessType, PackageStatus, SubscriptionStatus, VoucherStatus
from app.core.errors import ConflictError, DomainValidationError, NotFoundError
from app.core.pagination import ListParams
from app.models.network import Customer, OfflineVoucher, Package, Subscription, VoucherBatch
from app.models.tenancy import Tenant
from app.repositories.billing import (
    OfflineVoucherRepository,
    PackageRepository,
    VoucherBatchRepository,
)
from app.repositories.customers import CustomerRepository
from app.services.audit import write_audit_log
from app.services.packages import require_access_type
from app.services.subscriptions import SubscriptionService

# Cryptographically secure (secrets.choice, not random) and non-sequential —
# a voucher code must never be guessable from another code in the same batch.
_CODE_ALPHABET = string.ascii_uppercase + string.digits
_CODE_LENGTH = 10
_MAX_BATCH_QUANTITY = 5000


def _generate_code(prefix: str | None) -> str:
    body = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))
    return f"{prefix}{body}" if prefix else body


def lifecycle(voucher: OfflineVoucher, subscription: Subscription | None, now: datetime) -> str:
    """One unambiguous state per voucher. A USED voucher is ACTIVE while the
    access it bought is live, REDEEMED while that access hasn't started
    (first-use packages) or was stopped by staff, and EXPIRED once it ran out."""
    if voucher.status == VoucherStatus.VOID:
        return "REVOKED"
    if voucher.status == VoucherStatus.UNUSED:
        return "AVAILABLE"
    if voucher.status == VoucherStatus.EXPIRED:
        return "EXPIRED"
    if subscription is None:
        return "REDEEMED"
    if subscription.status in (SubscriptionStatus.EXPIRED, SubscriptionStatus.QUOTA_EXCEEDED):
        return "EXPIRED"
    if subscription.expires_at is not None and subscription.expires_at <= now:
        return "EXPIRED"
    if subscription.status == SubscriptionStatus.ACTIVE:
        return "ACTIVE"
    return "REDEEMED"


class VoucherService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.batch_repo = VoucherBatchRepository(db)
        self.voucher_repo = OfflineVoucherRepository(db)
        self.package_repo = PackageRepository(db)
        self.customer_repo = CustomerRepository(db)

    async def list_batches(
        self, *, tenant_id: UUID, params: ListParams
    ) -> tuple[list[VoucherBatch], int]:
        return await self.batch_repo.list_paginated(tenant_id=tenant_id, params=params)

    async def list_vouchers(
        self, *, tenant_id: UUID, params: ListParams
    ) -> tuple[list[OfflineVoucher], int]:
        return await self.voucher_repo.list_paginated(tenant_id=tenant_id, params=params)

    async def describe(
        self, *, tenant_id: UUID, vouchers: list[OfflineVoucher]
    ) -> list[dict[str, object]]:
        """Adds package, customer, expiry and lifecycle to one page of
        vouchers with three tenant-scoped lookups (never one per row)."""
        batch_ids = {v.batch_id for v in vouchers}
        sub_ids = {v.redeemed_subscription_id for v in vouchers if v.redeemed_subscription_id}
        cust_ids = {v.redeemed_by_customer_id for v in vouchers if v.redeemed_by_customer_id}
        packages: dict[UUID, tuple[UUID, str]] = {}
        if batch_ids:
            rows = await self.db.execute(
                select(VoucherBatch.id, Package.id, Package.name)
                .join(Package, Package.id == VoucherBatch.package_id)
                .where(VoucherBatch.tenant_id == tenant_id, VoucherBatch.id.in_(batch_ids))
            )
            packages = {batch_id: (pkg_id, name) for batch_id, pkg_id, name in rows.all()}
        subs: dict[UUID, Subscription] = {}
        if sub_ids:
            result = await self.db.execute(
                select(Subscription).where(
                    Subscription.tenant_id == tenant_id, Subscription.id.in_(sub_ids)
                )
            )
            subs = {s.id: s for s in result.scalars().all()}
        customers: dict[UUID, str] = {}
        if cust_ids:
            rows = await self.db.execute(
                select(Customer.id, Customer.first_name, Customer.last_name, Customer.phone).where(
                    Customer.tenant_id == tenant_id, Customer.id.in_(cust_ids)
                )
            )
            for cid, first, last, phone in rows.all():
                full = " ".join(p for p in (first, last) if p)
                customers[cid] = full or phone
        now = datetime.now(UTC)
        out: list[dict[str, object]] = []
        for v in vouchers:
            sub = subs.get(v.redeemed_subscription_id) if v.redeemed_subscription_id else None
            pkg = packages.get(v.batch_id)
            out.append(
                {
                    "lifecycle": lifecycle(v, sub, now),
                    "package_id": pkg[0] if pkg else None,
                    "package_name": pkg[1] if pkg else None,
                    "customer_name": (
                        customers.get(v.redeemed_by_customer_id)
                        if v.redeemed_by_customer_id
                        else None
                    ),
                    "expires_at": sub.expires_at if sub else None,
                    "bytes_used": sub.bytes_used if sub else None,
                }
            )
        return out

    async def revoke(self, *, tenant_id: UUID, actor_id: UUID, voucher_id: UUID) -> OfflineVoucher:
        """Only a code nobody has redeemed can be revoked. Access already
        granted by a redeemed code is managed on its subscription."""
        voucher = await self.voucher_repo.get_by_id(tenant_id=tenant_id, id=voucher_id)
        if voucher is None:
            raise NotFoundError("Voucher not found")
        if voucher.status != VoucherStatus.UNUSED:
            raise ConflictError("Only an available (unredeemed) voucher can be revoked")
        voucher = await self.voucher_repo.update(voucher, status=VoucherStatus.VOID)
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="voucher.revoked",
            target_type="offline_voucher",
            target_id=voucher.id,
        )
        return voucher

    async def print_batch(
        self, *, tenant_id: UUID, actor_id: UUID, batch_id: UUID
    ) -> dict[str, object]:
        batch = await self.get_batch(tenant_id=tenant_id, batch_id=batch_id)
        package = await self.package_repo.get_by_id(tenant_id=tenant_id, id=batch.package_id)
        if package is None:
            raise NotFoundError("Package not found")
        tenant = (await self.db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        codes = (
            await self.db.execute(
                select(OfflineVoucher.id, OfflineVoucher.code)
                .where(
                    OfflineVoucher.tenant_id == tenant_id,
                    OfflineVoucher.batch_id == batch.id,
                    OfflineVoucher.status == VoucherStatus.UNUSED,
                )
                .order_by(OfflineVoucher.created_at, OfflineVoucher.code)
            )
        ).all()
        # Codes are bearer credentials: record who pulled them for printing.
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="voucher_batch.printed",
            target_type="voucher_batch",
            target_id=batch.id,
            metadata={"codes": len(codes)},
        )
        return {
            "batch_id": batch.id,
            "tenant_name": tenant.name,
            "tenant_logo_url": tenant.logo_url,
            "support_phone": tenant.business_phone,
            "package_name": package.name,
            "price_tzs": package.price_tzs,
            "duration_minutes": package.duration_minutes,
            "bytes_limit": package.bytes_limit,
            "download_speed_kbps": package.download_speed_kbps,
            "upload_speed_kbps": package.upload_speed_kbps,
            "codes": [{"id": cid, "code": code} for cid, code in codes],
        }

    async def get_batch(self, *, tenant_id: UUID, batch_id: UUID) -> VoucherBatch:
        batch = await self.batch_repo.get_by_id(tenant_id=tenant_id, id=batch_id)
        if batch is None:
            raise NotFoundError("Voucher batch not found")
        return batch

    async def generate_batch(
        self,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        package_id: UUID,
        quantity: int,
        prefix: str | None,
    ) -> VoucherBatch:
        if quantity < 1 or quantity > _MAX_BATCH_QUANTITY:
            raise DomainValidationError(f"quantity must be between 1 and {_MAX_BATCH_QUANTITY}")

        package = await self.package_repo.get_by_id(tenant_id=tenant_id, id=package_id)
        if package is None:
            raise DomainValidationError("package_id does not belong to this tenant")
        require_access_type(package, PackageAccessType.VOUCHER)

        batch = await self.batch_repo.create(
            tenant_id=tenant_id,
            package_id=package_id,
            quantity=quantity,
            prefix=prefix,
            created_by=actor_id,
        )

        # Codes must be unique per tenant — regenerate on the rare collision
        # rather than letting the unique constraint fail the whole batch.
        created = 0
        attempts = 0
        max_attempts = quantity * 5 + 20
        while created < quantity and attempts < max_attempts:
            attempts += 1
            code = _generate_code(prefix)
            if await self.voucher_repo.exists_by_code(tenant_id=tenant_id, code=code):
                continue
            await self.voucher_repo.create(
                tenant_id=tenant_id, batch_id=batch.id, code=code, status=VoucherStatus.UNUSED
            )
            created += 1

        if created < quantity:
            raise DomainValidationError(
                "Could not generate enough unique voucher codes — try a shorter prefix"
            )

        await self.db.flush()

        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="voucher_batch.generated",
            target_type="voucher_batch",
            target_id=batch.id,
            metadata={"quantity": quantity},
        )
        return batch

    async def redeem(
        self, *, tenant_id: UUID, actor_id: UUID | None, code: str, customer_id: UUID
    ) -> tuple[OfflineVoucher, Subscription]:
        """The one voucher-redemption transaction: lock the voucher row,
        validate tenant + UNUSED, load the package, create/activate the
        subscription, mark the voucher USED, write an audit event. Every
        step runs against the same request-scoped session/transaction — the
        caller commits once at the end — so this either fully happens or
        (on any error) nothing happens at all.
        """
        # Row lock first: a concurrent redemption of the same code blocks
        # here until this transaction commits or rolls back, then re-reads
        # status=USED and is rejected — this is what prevents double
        # redemption under a race, not just the UNUSED check by itself.
        voucher = await self.voucher_repo.get_by_code_for_update(tenant_id=tenant_id, code=code)
        if voucher is None:
            raise NotFoundError("Voucher not found")
        if voucher.status != VoucherStatus.UNUSED:
            raise ConflictError("This voucher has already been used")

        customer = await self.customer_repo.get_by_id(tenant_id=tenant_id, id=customer_id)
        if customer is None:
            raise DomainValidationError("customer_id does not belong to this tenant")

        batch = await self.batch_repo.get_by_id(tenant_id=tenant_id, id=voucher.batch_id)
        if batch is None:
            raise DomainValidationError("Voucher's batch no longer exists")

        package = await self.package_repo.get_by_id(tenant_id=tenant_id, id=batch.package_id)
        if package is None:
            raise DomainValidationError("Voucher's package no longer exists")
        if package.status != PackageStatus.ACTIVE:
            raise DomainValidationError("This package is no longer active")

        subscription_service = SubscriptionService(self.db)
        subscription = await subscription_service.create_from_voucher(
            tenant_id=tenant_id,
            actor_id=actor_id,
            customer_id=customer_id,
            package=package,
            voucher_id=voucher.id,
        )

        voucher = await self.voucher_repo.update(
            voucher,
            status=VoucherStatus.USED,
            redeemed_by_customer_id=customer_id,
            redeemed_subscription_id=subscription.id,
            redeemed_at=datetime.now(UTC),
        )

        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="voucher.redeemed",
            target_type="offline_voucher",
            target_id=voucher.id,
            metadata={"subscription_id": str(subscription.id), "customer_id": str(customer_id)},
        )

        return voucher, subscription
