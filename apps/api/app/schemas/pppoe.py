"""PPPoE shapes. No read model carries a password; the plaintext appears
only in PppoeCredentialReveal, returned once by create and reset."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

PppoeStatus = Literal["PENDING", "ACTIVE", "SUSPENDED", "EXPIRED", "DISABLED"]


class PppoeAccountRead(BaseModel):
    id: UUID
    username: str
    customer_id: UUID
    customer_name: str
    customer_phone: str
    package_id: UUID
    package_name: str
    router_id: UUID
    router_name: str
    # Stored status; ACTIVE past expiry is reported as EXPIRED here.
    status: str
    radius_sync_status: str
    radius_sync_error: str | None
    radius_synced_at: datetime | None
    expires_at: datetime | None
    suspended_reason: str | None
    notes: str | None
    password_changed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class PppoeCredentialReveal(BaseModel):
    """Shown to staff ONCE. Not retrievable again; reset to get a new one."""

    account: PppoeAccountRead
    password: str


class PppoeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: UUID
    package_id: UUID
    router_id: UUID
    username: str = Field(min_length=3, max_length=32)
    # Omit to generate a strong one.
    password: str | None = Field(default=None, min_length=8, max_length=64)
    expires_at: AwareDatetime | None = None
    notes: str | None = Field(default=None, max_length=500)
    # Sends the pppoe_account_created SMS (username + package, NEVER the
    # password) through the tenant's own SMS gateway.
    send_sms: bool = False


class PppoeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package_id: UUID | None = None
    router_id: UUID | None = None
    expires_at: AwareDatetime | None = None
    clear_expiry: bool = False
    notes: str | None = Field(default=None, max_length=500)


class PppoeSuspend(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=200)


class PppoePasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str | None = Field(default=None, min_length=8, max_length=64)


class PppoeDisconnectResult(BaseModel):
    disconnected: bool
    detail: str | None


class PppoeLiveSession(BaseModel):
    account_id: UUID
    username: str
    router_id: UUID
    address: str | None
    caller_id: str | None
    uptime: str | None


class PppoeLiveSessions(BaseModel):
    # ok | setup_required
    state: str
    sessions: list[PppoeLiveSession]
    unreachable_routers: list[str]


class PppoeSetupRead(BaseModel):
    transport: str
    can_provision: bool
    can_query_routers: bool
    can_manage: bool
