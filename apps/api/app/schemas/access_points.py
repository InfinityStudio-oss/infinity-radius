"""Access point request/response shapes.

Note what a tenant can NOT send: status, last_seen_at, client_count,
sync_state, status_source, external_id. Those are written only by an
authoritative source (controller sync / Network Agent), so they are not
fields on the write models at all.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Vendor = Literal["mikrotik", "tp_link_omada", "other"]
ManagementType = Literal["router_managed", "controller_managed", "standalone"]


class AccessPointCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    vendor: Vendor
    management_type: ManagementType
    model: str | None = Field(default=None, max_length=80)
    mac_address: str | None = Field(default=None, max_length=32)
    ip_address: str | None = Field(default=None, max_length=64)
    location_id: UUID | None = None
    router_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=500)


class AccessPointUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=80)
    model: str | None = Field(default=None, max_length=80)
    mac_address: str | None = Field(default=None, max_length=32)
    ip_address: str | None = Field(default=None, max_length=64)
    location_id: UUID | None = None
    router_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=500)


class AccessPointRead(BaseModel):
    id: UUID
    name: str
    vendor: str
    model: str | None
    management_type: str
    mac_address: str | None
    ip_address: str | None
    location_id: UUID | None
    location_name: str | None
    router_id: UUID | None
    router_name: str | None
    # Linked router's RADIUS readiness, derived from its own row.
    radius_state: Literal["configured", "not_configured", "no_router"]
    status: str
    status_source: str | None
    last_seen_at: datetime | None
    client_count: int | None
    sync_state: str
    notes: str | None
    created_at: datetime


class AccessPointSummary(BaseModel):
    total: int
    online: int
    offline: int
    unknown: int
    # None when no access point has reported a client count — "no data",
    # not zero clients.
    active_clients: int | None
    pending_sync: int


class VendorSupportRead(BaseModel):
    vendor: str
    name: str
    inventory: str
    live_status: str
    live_status_source: str | None
    note: str


class AccessPointOverview(BaseModel):
    summary: AccessPointSummary
    items: list[AccessPointRead]
    vendors: list[VendorSupportRead]
    can_manage: bool
