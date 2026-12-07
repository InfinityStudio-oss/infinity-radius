from datetime import datetime
from decimal import Decimal
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.enums import (
    ALL_PACKAGE_ACCESS_TYPES,
    PackageAccessType,
    PackageActivationType,
    PackageStatus,
)
from app.core.money import Money
from app.core.text import Notes
from app.core.units import SpeedUnit, ValidityUnit, speed_to_kbps, validity_to_minutes


class PackageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    name: str
    description: str | None
    price_tzs: Money
    duration_minutes: int | None
    bytes_limit: int | None
    download_speed_kbps: int | None
    upload_speed_kbps: int | None
    device_limit: int
    simultaneous_sessions: int
    activation_type: str
    status: str
    access_types: list[str]
    created_at: datetime
    updated_at: datetime


class Validity(BaseModel):
    value: int = Field(gt=0, le=100_000)
    unit: ValidityUnit


class Speed(BaseModel):
    value: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    unit: SpeedUnit


def _normalise_access_types(
    value: list[PackageAccessType] | None,
) -> list[PackageAccessType] | None:
    if value is None:
        return None
    if not value:
        raise ValueError("choose at least one access type")
    # De-duplicate, keep a stable canonical order.
    chosen = {str(v) for v in value}
    return [PackageAccessType(v) for v in ALL_PACKAGE_ACCESS_TYPES if v in chosen]


class _PackageUnits(BaseModel):
    """Either the raw stored fields (duration_minutes, *_speed_kbps) or the
    human ones (validity, download_speed, upload_speed) — never both for the
    same value. The human ones are converted here, server-side."""

    validity: Validity | None = None
    download_speed: Speed | None = None
    upload_speed: Speed | None = None

    def _apply_units(self) -> None:
        pairs = (
            ("validity", "duration_minutes"),
            ("download_speed", "download_speed_kbps"),
            ("upload_speed", "upload_speed_kbps"),
        )
        for human, raw in pairs:
            human_value = getattr(self, human)
            if human_value is None:
                continue
            if getattr(self, raw, None) is not None:
                raise ValueError(f"send either {human} or {raw}, not both")
            if human == "validity":
                converted = validity_to_minutes(human_value.value, human_value.unit)
            else:
                converted = speed_to_kbps(human_value.value, human_value.unit)
            setattr(self, raw, converted)
            setattr(self, human, None)


class PackageCreate(_PackageUnits):
    name: str = Field(min_length=1, max_length=120)
    description: Notes | None = None
    price_tzs: Money = Field(ge=0, max_digits=14, decimal_places=2)
    duration_minutes: int | None = Field(default=None, gt=0)
    bytes_limit: int | None = Field(default=None, gt=0)
    download_speed_kbps: int | None = Field(default=None, gt=0)
    upload_speed_kbps: int | None = Field(default=None, gt=0)
    device_limit: int = Field(default=1, gt=0)
    simultaneous_sessions: int = Field(default=1, gt=0, le=100)
    activation_type: PackageActivationType = PackageActivationType.IMMEDIATE
    status: PackageStatus = PackageStatus.ACTIVE
    access_types: list[PackageAccessType] = Field(
        default_factory=lambda: [PackageAccessType(v) for v in ALL_PACKAGE_ACCESS_TYPES]
    )

    @field_validator("access_types")
    @classmethod
    def _access(cls, value: list[PackageAccessType] | None) -> list[PackageAccessType] | None:
        return _normalise_access_types(value)

    @model_validator(mode="after")
    def _units(self) -> Self:
        self._apply_units()
        return self


class PackageUpdate(_PackageUnits):
    """Partial update. A field left out is unchanged; `null` clears an
    optional limit (unlimited data, no speed cap, no expiry)."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: Notes | None = None
    price_tzs: Money | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    duration_minutes: int | None = Field(default=None, gt=0)
    bytes_limit: int | None = Field(default=None, gt=0)
    download_speed_kbps: int | None = Field(default=None, gt=0)
    upload_speed_kbps: int | None = Field(default=None, gt=0)
    device_limit: int | None = Field(default=None, gt=0)
    simultaneous_sessions: int | None = Field(default=None, gt=0, le=100)
    activation_type: PackageActivationType | None = None
    status: PackageStatus | None = None
    access_types: list[PackageAccessType] | None = None

    @field_validator("access_types")
    @classmethod
    def _access(cls, value: list[PackageAccessType] | None) -> list[PackageAccessType] | None:
        return _normalise_access_types(value)

    @model_validator(mode="after")
    def _units(self) -> Self:
        self._apply_units()
        return self

    def changes(self) -> dict[str, object]:
        """Only the fields the caller actually sent, after unit
        conversion. Fields that may not be cleared are dropped when null."""
        sent = set(self.model_fields_set)
        for human, raw in (
            ("validity", "duration_minutes"),
            ("download_speed", "download_speed_kbps"),
            ("upload_speed", "upload_speed_kbps"),
        ):
            if human in sent:
                sent.discard(human)
                sent.add(raw)
        not_nullable = {
            "name",
            "price_tzs",
            "device_limit",
            "simultaneous_sessions",
            "activation_type",
            "status",
            "access_types",
        }
        out: dict[str, object] = {}
        for key in sent:
            value = getattr(self, key)
            if value is None and key in not_nullable:
                continue
            out[key] = value
        return out


class SubscriptionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    customer_id: UUID
    package_id: UUID
    voucher_id: UUID | None
    status: str
    activated_at: datetime | None
    expires_at: datetime | None
    bytes_used: int
    created_at: datetime
    updated_at: datetime


class SubscriptionCreate(BaseModel):
    customer_id: UUID
    package_id: UUID
