"""Unified live sessions: what tenant routers report right now, through the
Network Agent. Nothing here is estimated: traffic is null when the router
does not report it (PPPoE), and the whole view is `setup_required` when
there is no agent to ask."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

AccessType = Literal["hotspot", "pppoe"]


class UnifiedSessionRow(BaseModel):
    # "<access_type>:<router_id>:<router session id>" — stable for the UI.
    id: str
    access_type: AccessType
    router_id: UUID
    router_name: str
    site_name: str | None
    # The router's own id for the session (RouterOS .id), used to disconnect.
    session_id: str
    username: str
    customer_id: UUID | None
    customer_name: str | None
    customer_phone: str | None
    package_name: str | None
    # Hotspot: the customer's live subscription. PPPoE: the account.
    subscription_id: UUID | None
    subscription_status: str | None
    pppoe_account_id: UUID | None
    expires_at: datetime | None
    ip_address: str | None
    mac_address: str | None
    uptime: str | None
    started_at: datetime | None
    duration_seconds: int | None
    bytes_in: int | None
    bytes_out: int | None


class UnifiedSessionSummary(BaseModel):
    total: int
    hotspot: int
    pppoe: int


class UnifiedLiveSessions(BaseModel):
    # ok | setup_required
    state: Literal["ok", "setup_required"]
    # What is missing when state is setup_required.
    missing: list[Literal["network_agent", "routers"]]
    can_disconnect: bool
    unreachable_routers: list[str]
    fetched_at: datetime
    summary: UnifiedSessionSummary
    items: list[UnifiedSessionRow]


class HotspotDisconnectRequest(BaseModel):
    router_id: UUID
    # RouterOS internal ids look like "*1A".
    session_id: str = Field(pattern=r"^\*[0-9A-Fa-f]{1,16}$")


class DisconnectOutcome(BaseModel):
    disconnected: bool
    detail: str | None
