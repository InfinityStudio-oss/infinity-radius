"""The contract every wireless-controller adapter implements.

An adapter is the ONLY code allowed to talk to a vendor controller, and it
only ever returns data the controller itself reported. Nothing above this
layer may infer device status from the existence of a database row.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol


class ControllerCapability(StrEnum):
    VERIFY = "verify_controller"
    LIST_SITES = "list_sites"
    LIST_ACCESS_POINTS = "list_access_points"
    AP_STATUS = "get_ap_status"
    LIST_CLIENTS = "list_clients"


class Availability(StrEnum):
    """What a tenant is told about an integration. Never "supported"
    unless the adapter has been built from official documentation AND
    verified against a real controller."""

    SUPPORTED = "supported"
    SETUP_REQUIRED = "setup_required"
    COMING_SOON = "coming_soon"


class ControllerNotAvailableError(RuntimeError):
    """The integration exists only as architecture — no call was made."""


@dataclass(frozen=True)
class ControllerSite:
    external_id: str
    name: str


@dataclass(frozen=True)
class ControllerAccessPoint:
    external_id: str
    name: str
    mac_address: str
    model: str | None
    ip_address: str | None
    online: bool
    client_count: int | None
    last_seen_at: datetime | None


@dataclass(frozen=True)
class ControllerClient:
    mac_address: str
    ip_address: str | None
    access_point_external_id: str | None
    connected_since: datetime | None


@dataclass(frozen=True)
class ControllerCredentials:
    """Held in memory only for the duration of one call — see
    app/payment_gateways/credentials.py for how such secrets are sealed at
    rest when an integration that needs them goes live."""

    base_url: str
    controller_id: str
    client_id: str
    client_secret: str


class ControllerAdapter(Protocol):
    vendor: str
    availability: Availability
    capabilities: frozenset[ControllerCapability]

    async def verify_controller(self, credentials: ControllerCredentials) -> bool: ...

    async def list_sites(self, credentials: ControllerCredentials) -> list[ControllerSite]: ...

    async def list_access_points(
        self, credentials: ControllerCredentials, *, site_id: str
    ) -> list[ControllerAccessPoint]: ...

    async def get_ap_status(
        self, credentials: ControllerCredentials, *, site_id: str, ap_id: str
    ) -> ControllerAccessPoint: ...

    async def list_clients(
        self, credentials: ControllerCredentials, *, site_id: str
    ) -> list[ControllerClient]: ...
