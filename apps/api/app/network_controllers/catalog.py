"""Which access-point vendors Infinity Billing can work with, stated
honestly. `inventory` means a tenant can record the device; `live_status`
says where real online/offline and client data would come from, and
whether that source exists today."""

from dataclasses import dataclass

from app.network_controllers.base import Availability
from app.network_controllers.omada import OmadaControllerAdapter

VENDORS = ("mikrotik", "tp_link_omada", "other")
MANAGEMENT_TYPES = ("router_managed", "controller_managed", "standalone")

# Which management types make sense for which vendor.
ALLOWED_MANAGEMENT = {
    "mikrotik": ("router_managed", "standalone"),
    "tp_link_omada": ("controller_managed", "standalone"),
    "other": ("standalone",),
}


@dataclass(frozen=True)
class VendorSupport:
    vendor: str
    name: str
    inventory: Availability
    live_status: Availability
    live_status_source: str | None
    note: str


def vendor_catalog(*, network_agent_configured: bool) -> list[VendorSupport]:
    return [
        VendorSupport(
            vendor="mikrotik",
            name="MikroTik",
            inventory=Availability.SUPPORTED,
            # The Network Agent reaches MikroTik devices over WireGuard. Until
            # it is deployed, no live status exists to show.
            live_status=(
                Availability.SUPPORTED if network_agent_configured else Availability.SETUP_REQUIRED
            ),
            live_status_source="network_agent",
            note="Record MikroTik wireless devices and link them to the hotspot router.",
        ),
        VendorSupport(
            vendor="tp_link_omada",
            name="TP-Link Omada EAP",
            inventory=Availability.SUPPORTED,
            live_status=OmadaControllerAdapter.availability,
            live_status_source="omada_controller",
            note="Controller sync (sites, EAPs, clients) is coming soon.",
        ),
        VendorSupport(
            vendor="other",
            name="Other vendor",
            inventory=Availability.SUPPORTED,
            live_status=Availability.COMING_SOON,
            live_status_source=None,
            note="Inventory only. Live monitoring for other vendors is not available.",
        ),
    ]
