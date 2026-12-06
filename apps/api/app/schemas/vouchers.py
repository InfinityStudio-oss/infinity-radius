from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.money import Money
from app.schemas.billing import SubscriptionRead

# What an operator sees, derived from the stored voucher status plus the
# subscription it created (see VoucherService.lifecycle). ISSUED is not
# modelled: nothing records a voucher being handed to a reseller yet.
VoucherLifecycle = Literal["AVAILABLE", "REDEEMED", "ACTIVE", "EXPIRED", "REVOKED"]


class VoucherBatchRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    package_id: UUID
    quantity: int
    prefix: str | None
    created_by: UUID | None
    created_at: datetime


class VoucherBatchCreate(BaseModel):
    package_id: UUID
    quantity: int = Field(gt=0, le=5000)
    prefix: str | None = Field(default=None, max_length=8)


class OfflineVoucherRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    batch_id: UUID
    code: str
    status: str
    redeemed_by_customer_id: UUID | None
    redeemed_subscription_id: UUID | None
    redeemed_at: datetime | None
    created_at: datetime
    # Filled by the register listing; absent on other responses.
    lifecycle: VoucherLifecycle | None = None
    package_id: UUID | None = None
    package_name: str | None = None
    customer_name: str | None = None
    expires_at: datetime | None = None
    # RADIUS-accounted usage of the access this voucher bought; null until
    # redeemed. Zero is a real zero only once accounting is connected.
    bytes_used: int | None = None


class VoucherPrintCode(BaseModel):
    id: UUID
    code: str


class VoucherBatchPrint(BaseModel):
    """Everything a printed card needs — and only AVAILABLE codes: a
    redeemed or revoked code is never re-printed."""

    batch_id: UUID
    tenant_name: str
    tenant_logo_url: str | None
    support_phone: str | None
    package_name: str
    price_tzs: Money
    duration_minutes: int | None
    bytes_limit: int | None
    download_speed_kbps: int | None
    upload_speed_kbps: int | None
    codes: list[VoucherPrintCode]


class VoucherRedeemRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    customer_id: UUID


class VoucherRedeemResult(BaseModel):
    voucher: OfflineVoucherRead
    subscription: SubscriptionRead
