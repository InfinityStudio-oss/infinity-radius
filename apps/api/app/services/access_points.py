"""Access points — the WiFi devices customers associate with.

Tenants manage the inventory (name, vendor, model, MAC, IP, site, router
link). Status, last-seen, client count and sync state are NEVER set here:
a new device is `unknown` / `setup_required`, and only an authoritative
source (a verified controller sync or the Network Agent) may change them.
Neither source exists for access points today, so this module never
reports one as online.
"""

import ipaddress
import re
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ConflictError, DomainValidationError, NotFoundError
from app.models.experience import AccessPoint
from app.models.network import Location, Router
from app.network_controllers.catalog import ALLOWED_MANAGEMENT, vendor_catalog
from app.schemas.access_points import (
    AccessPointCreate,
    AccessPointOverview,
    AccessPointRead,
    AccessPointSetupGuide,
    AccessPointSummary,
    AccessPointUpdate,
    SetupAuthentication,
    SetupCheck,
    SetupUplink,
    VendorSupportRead,
)
from app.services.audit import write_audit_log
from app.services.router_provisioning import HOTSPOT_BRIDGE, RADIUS_ACCT_PORT, RADIUS_AUTH_PORT

_MAC = re.compile(r"^[0-9A-F]{12}$")
# Characters allowed inside a quoted RouterOS comment we generate.
_COMMENT_UNSAFE = re.compile(r"[^A-Za-z0-9 ._-]")


def normalize_mac(raw: str | None) -> str | None:
    """AA:BB:CC:DD:EE:FF from any common notation, or None."""
    if raw is None or not raw.strip():
        return None
    hex_only = re.sub(r"[^0-9A-Fa-f]", "", raw).upper()
    if not _MAC.match(hex_only):
        raise DomainValidationError("Enter a valid MAC address, e.g. AA:BB:CC:DD:EE:FF")
    return ":".join(hex_only[i : i + 2] for i in range(0, 12, 2))


def normalize_ip(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    try:
        return str(ipaddress.ip_address(raw.strip()))
    except ValueError as exc:
        raise DomainValidationError("Enter a valid IP address") from exc


def network_agent_configured() -> bool:
    settings = get_settings()
    return bool(settings.network_agent_base_url and settings.network_agent_api_key)


class AccessPointService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _check_links(
        self, *, tenant_id: UUID, location_id: UUID | None, router_id: UUID | None
    ) -> None:
        if location_id is not None:
            found = (
                await self.db.execute(
                    select(Location.id).where(
                        Location.id == location_id, Location.tenant_id == tenant_id
                    )
                )
            ).scalar_one_or_none()
            if found is None:
                raise DomainValidationError("location_id does not belong to this tenant")
        if router_id is not None:
            found = (
                await self.db.execute(
                    select(Router.id).where(Router.id == router_id, Router.tenant_id == tenant_id)
                )
            ).scalar_one_or_none()
            if found is None:
                raise DomainValidationError("router_id does not belong to this tenant")

    async def _get(self, *, tenant_id: UUID, ap_id: UUID) -> AccessPoint:
        ap = (
            await self.db.execute(
                select(AccessPoint).where(
                    AccessPoint.id == ap_id, AccessPoint.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if ap is None:
            raise NotFoundError("Access point not found")
        return ap

    async def overview(
        self,
        *,
        tenant_id: UUID,
        can_manage: bool,
        search: str | None = None,
        vendor: str | None = None,
        status: str | None = None,
        router_id: UUID | None = None,
        location_id: UUID | None = None,
    ) -> AccessPointOverview:
        all_rows = await self._rows(tenant_id=tenant_id)
        # KPIs always cover the tenant's whole fleet, not the filtered view.
        summary = AccessPointSummary(
            total=len(all_rows),
            online=sum(1 for r in all_rows if r[0].status == "online"),
            offline=sum(1 for r in all_rows if r[0].status == "offline"),
            unknown=sum(1 for r in all_rows if r[0].status == "unknown"),
            active_clients=(
                sum(r[0].client_count or 0 for r in all_rows if r[0].status == "online")
                if any(r[0].client_count is not None for r in all_rows)
                else None
            ),
            pending_sync=sum(1 for r in all_rows if r[0].sync_state != "synced"),
        )
        items = await self._rows(
            tenant_id=tenant_id,
            search=search,
            vendor=vendor,
            status=status,
            router_id=router_id,
            location_id=location_id,
        )
        return AccessPointOverview(
            summary=summary,
            items=[self._read(*row) for row in items],
            vendors=[
                VendorSupportRead(
                    vendor=v.vendor,
                    name=v.name,
                    inventory=v.inventory.value,
                    live_status=v.live_status.value,
                    live_status_source=v.live_status_source,
                    note=v.note,
                )
                for v in vendor_catalog(network_agent_configured=network_agent_configured())
            ],
            can_manage=can_manage,
        )

    async def _rows(
        self,
        *,
        tenant_id: UUID,
        search: str | None = None,
        vendor: str | None = None,
        status: str | None = None,
        router_id: UUID | None = None,
        location_id: UUID | None = None,
    ) -> list[Any]:
        stmt = (
            select(AccessPoint, Location.name, Router.name, Router.radius_secret_encrypted)
            .outerjoin(
                Location,
                (Location.id == AccessPoint.location_id) & (Location.tenant_id == tenant_id),
            )
            .outerjoin(
                Router, (Router.id == AccessPoint.router_id) & (Router.tenant_id == tenant_id)
            )
            .where(AccessPoint.tenant_id == tenant_id)
            .order_by(AccessPoint.name)
        )
        if search:
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    AccessPoint.name.ilike(pattern),
                    AccessPoint.mac_address.ilike(pattern),
                    AccessPoint.ip_address.ilike(pattern),
                    AccessPoint.model.ilike(pattern),
                )
            )
        if vendor:
            stmt = stmt.where(AccessPoint.vendor == vendor)
        if status:
            stmt = stmt.where(AccessPoint.status == status)
        if router_id:
            stmt = stmt.where(AccessPoint.router_id == router_id)
        if location_id:
            stmt = stmt.where(AccessPoint.location_id == location_id)
        return list((await self.db.execute(stmt)).all())

    @staticmethod
    def _read(
        ap: AccessPoint,
        location_name: str | None,
        router_name: str | None,
        radius_secret: str | None,
    ) -> AccessPointRead:
        if ap.router_id is None:
            radius_state = "no_router"
        else:
            radius_state = "configured" if radius_secret else "not_configured"
        return AccessPointRead(
            id=ap.id,
            name=ap.name,
            vendor=ap.vendor,
            model=ap.model,
            management_type=ap.management_type,
            mac_address=ap.mac_address,
            ip_address=ap.ip_address,
            location_id=ap.location_id,
            location_name=location_name,
            router_id=ap.router_id,
            router_name=router_name,
            radius_state=radius_state,
            status=ap.status,
            status_source=ap.status_source,
            last_seen_at=ap.last_seen_at,
            client_count=ap.client_count,
            sync_state=ap.sync_state,
            notes=ap.notes,
            created_at=ap.created_at,
        )

    async def get(self, *, tenant_id: UUID, ap_id: UUID) -> AccessPointRead:
        await self._get(tenant_id=tenant_id, ap_id=ap_id)
        rows = [r for r in await self._rows(tenant_id=tenant_id) if r[0].id == ap_id]
        return self._read(*rows[0])

    async def create(
        self, *, tenant_id: UUID, actor_id: UUID, payload: AccessPointCreate
    ) -> AccessPointRead:
        if payload.management_type not in ALLOWED_MANAGEMENT[payload.vendor]:
            raise DomainValidationError(
                f"{payload.management_type} is not a valid management type for {payload.vendor}"
            )
        if payload.management_type == "router_managed" and payload.router_id is None:
            raise DomainValidationError("Choose the router that manages this access point")
        await self._check_links(
            tenant_id=tenant_id, location_id=payload.location_id, router_id=payload.router_id
        )
        ap = AccessPoint(
            tenant_id=tenant_id,
            name=payload.name.strip(),
            vendor=payload.vendor,
            management_type=payload.management_type,
            model=(payload.model or "").strip() or None,
            mac_address=normalize_mac(payload.mac_address),
            ip_address=normalize_ip(payload.ip_address),
            location_id=payload.location_id,
            router_id=payload.router_id,
            notes=(payload.notes or "").strip() or None,
            # Never inferred: a row is not proof the device is on.
            status="unknown",
            sync_state="setup_required",
        )
        self.db.add(ap)
        try:
            await self.db.flush()
        except IntegrityError as exc:
            raise ConflictError("An access point with this MAC address already exists") from exc
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="access_point.created",
            target_type="access_point",
            target_id=ap.id,
            metadata={"vendor": ap.vendor},
        )
        return await self.get(tenant_id=tenant_id, ap_id=ap.id)

    async def update(
        self, *, tenant_id: UUID, actor_id: UUID, ap_id: UUID, payload: AccessPointUpdate
    ) -> AccessPointRead:
        ap = await self._get(tenant_id=tenant_id, ap_id=ap_id)
        fields = payload.model_dump(exclude_unset=True)
        await self._check_links(
            tenant_id=tenant_id,
            location_id=fields.get("location_id"),
            router_id=fields.get("router_id"),
        )
        if "name" in fields and fields["name"] is not None:
            ap.name = fields["name"].strip()
        if "model" in fields:
            ap.model = (fields["model"] or "").strip() or None
        if "mac_address" in fields:
            ap.mac_address = normalize_mac(fields["mac_address"])
        if "ip_address" in fields:
            ap.ip_address = normalize_ip(fields["ip_address"])
        if "location_id" in fields:
            ap.location_id = fields["location_id"]
        if "router_id" in fields:
            if fields["router_id"] is None and ap.management_type == "router_managed":
                raise DomainValidationError("A router-managed access point needs a router")
            ap.router_id = fields["router_id"]
        if "notes" in fields:
            ap.notes = (fields["notes"] or "").strip() or None
        try:
            await self.db.flush()
        except IntegrityError as exc:
            raise ConflictError("An access point with this MAC address already exists") from exc
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="access_point.updated",
            target_type="access_point",
            target_id=ap.id,
            metadata={"fields": sorted(fields)},
        )
        return await self.get(tenant_id=tenant_id, ap_id=ap.id)

    async def delete(self, *, tenant_id: UUID, actor_id: UUID, ap_id: UUID) -> None:
        ap = await self._get(tenant_id=tenant_id, ap_id=ap_id)
        await self.db.delete(ap)
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="access_point.deleted",
            target_type="access_point",
            target_id=ap_id,
        )

    async def setup_guide(self, *, tenant_id: UUID, ap_id: UUID) -> AccessPointSetupGuide:
        """How to connect this AP, built only from real, non-secret data.

        In Infinity Billing the MikroTik router is the NAS: the AP bridges
        WiFi clients into the router's hotspot network, the router shows the
        captive portal and asks FreeRADIUS (over WireGuard) to authenticate.
        So the AP gets network settings, never the RADIUS shared secret.
        """
        ap = await self._get(tenant_id=tenant_id, ap_id=ap_id)
        router: Router | None = None
        if ap.router_id is not None:
            router = (
                await self.db.execute(
                    select(Router).where(Router.id == ap.router_id, Router.tenant_id == tenant_id)
                )
            ).scalar_one_or_none()

        hotspot_ok = bool(router and router.hotspot_network_cidr and router.hotspot_gateway_ip)
        radius_ok = bool(router and router.radius_secret_encrypted)
        checks = [
            SetupCheck(key="router_linked", ok=router is not None, blocking=True),
            SetupCheck(key="router_hotspot", ok=hotspot_ok, blocking=True),
            SetupCheck(key="router_radius", ok=radius_ok, blocking=True),
            SetupCheck(key="network_agent", ok=network_agent_configured(), blocking=True),
            SetupCheck(key="mac_recorded", ok=ap.mac_address is not None, blocking=False),
        ]

        settings = get_settings()
        domains = [
            d for d in (settings.public_captive_portal_domain, settings.public_api_domain) if d
        ]
        portal_url = (
            f"https://{settings.public_captive_portal_domain}/captive-portal"
            if settings.public_captive_portal_domain
            else None
        )

        commands: str | None = None
        if router is not None and hotspot_ok and ap.mac_address:
            label = _COMMENT_UNSAFE.sub("", ap.name)[:60].strip() or "access point"
            # The AP itself sits behind the hotspot; without a bypass the
            # hotspot would capture its own management traffic.
            commands = (
                f"/ip/hotspot/ip-binding add mac-address={ap.mac_address} "
                f'type=bypassed comment="Infinity Billing AP: {label}"'
            )

        return AccessPointSetupGuide(
            access_point_id=ap.id,
            name=ap.name,
            vendor=ap.vendor,
            management_type=ap.management_type,
            mac_address=ap.mac_address,
            ready=all(c.ok for c in checks if c.blocking),
            checks=checks,
            uplink=(
                SetupUplink(
                    router_id=router.id,
                    router_name=router.name,
                    bridge_interface=HOTSPOT_BRIDGE,
                    client_network=router.hotspot_network_cidr,
                    gateway_ip=router.hotspot_gateway_ip,
                    dns_servers=router.hotspot_dns_servers,
                )
                if router is not None
                else None
            ),
            authentication=SetupAuthentication(
                nas_router_name=router.name if router else None,
                nas_address=router.wireguard_tunnel_ip if router else None,
                auth_port=RADIUS_AUTH_PORT,
                accounting_port=RADIUS_ACCT_PORT,
                shared_secret="configured" if radius_ok else "not_configured",
            ),
            captive_portal_url=portal_url,
            walled_garden_domains=domains,
            router_commands=commands,
        )
