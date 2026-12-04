"""Router overview/detail and live-session shapes for the Network area."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

ConfigState = Literal["configured", "not_configured"]
AgentState = Literal["not_configured", "setup_required", "provisioned"]


class RouterOverviewRow(BaseModel):
    id: UUID
    name: str
    model: str | None
    # The RouterOS version, when the Network Agent has reported one.
    firmware_version: str | None
    location_id: UUID | None
    location_name: str | None
    management_ip: str | None
    # online | offline | degraded | unknown — written only by the Network Agent.
    status: str
    last_seen_at: datetime | None
    provisioning_status: str
    # None = no RADIUS accounting data exists to count from.
    active_sessions: int | None
    radius_state: ConfigState
    hotspot_state: ConfigState
    network_agent_state: AgentState
    access_point_count: int


class RouterFleetSummary(BaseModel):
    total: int
    online: int
    offline: int
    unknown: int
    setup_incomplete: int
    network_agent_configured: bool
    accounting_connected: bool


class RouterOverview(BaseModel):
    summary: RouterFleetSummary
    items: list[RouterOverviewRow]


class RouterActivity(BaseModel):
    action: str
    created_at: datetime
    metadata: dict[str, Any] | None


class RouterDetail(BaseModel):
    router: RouterOverviewRow
    serial_number: str | None
    mac_address: str | None
    hotspot_network_cidr: str | None
    hotspot_gateway_ip: str | None
    hotspot_dns_servers: str | None
    wireguard_tunnel_ip: str | None
    wireguard_public_key: str | None
    created_at: datetime
    customers_served: int
    accounting_connected: bool
    activity: list[RouterActivity]


SessionState = Literal["active", "closed"]


class LiveSessionRow(BaseModel):
    id: UUID
    state: str
    customer_id: UUID | None
    customer_name: str | None
    customer_phone: str | None
    username: str | None
    package_name: str | None
    router_id: UUID | None
    router_name: str | None
    site_name: str | None
    ip_address: str | None
    mac_address: str | None
    started_at: datetime | None
    ended_at: datetime | None
    duration_seconds: int | None
    bytes_in: int
    bytes_out: int
    bytes_total: int


class LiveSessionSummary(BaseModel):
    active: int
    closed: int
    # False until RADIUS accounting has written a single row for this
    # tenant — the UI then says "not connected" instead of showing zeros.
    accounting_connected: bool
    data_source: str


class LiveSessionPage(BaseModel):
    summary: LiveSessionSummary
    items: list[LiveSessionRow]
    total: int
    page: int
    page_size: int
