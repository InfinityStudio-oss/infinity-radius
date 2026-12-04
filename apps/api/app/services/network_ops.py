"""Router overview/detail and live sessions — read-only views composed from
real rows. Nothing here writes, and nothing infers liveness:

* router `status` is whatever the Network Agent last reported (default
  "unknown");
* RADIUS / hotspot "configured" means the router's own provisioning
  columns are filled in — the facts the Add Router wizard writes;
* session counts and traffic come only from `user_sessions`, which is
  written by RADIUS accounting. Until that has produced a row for this
  tenant, `accounting_connected` is False and counts are reported as None
  ("no data"), never as zero.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.models.audit import AuditLog
from app.models.experience import AccessPoint
from app.models.network import (
    Customer,
    CustomerDevice,
    Location,
    Package,
    Router,
    Subscription,
    UserSession,
)
from app.schemas.network_ops import (
    LiveSessionPage,
    LiveSessionRow,
    LiveSessionSummary,
    RouterActivity,
    RouterDetail,
    RouterFleetSummary,
    RouterOverview,
    RouterOverviewRow,
)
from app.services.access_points import network_agent_configured

DATA_SOURCE = "radius_accounting"


async def accounting_connected(db: AsyncSession, *, tenant_id: UUID) -> bool:
    found = (
        await db.execute(
            select(UserSession.id).where(UserSession.tenant_id == tenant_id).limit(1)
        )
    ).scalar_one_or_none()
    return found is not None


class RouterOverviewService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _rows(self, *, tenant_id: UUID, router_id: UUID | None = None) -> list[Any]:
        active_sessions = (
            select(UserSession.router_id, func.count().label("n"))
            .where(UserSession.tenant_id == tenant_id, UserSession.status == "active")
            .group_by(UserSession.router_id)
            .subquery()
        )
        aps = (
            select(AccessPoint.router_id, func.count().label("n"))
            .where(AccessPoint.tenant_id == tenant_id)
            .group_by(AccessPoint.router_id)
            .subquery()
        )
        stmt = (
            select(Router, Location.name, active_sessions.c.n, aps.c.n)
            .outerjoin(
                Location, and_(Location.id == Router.location_id, Location.tenant_id == tenant_id)
            )
            .outerjoin(active_sessions, active_sessions.c.router_id == Router.id)
            .outerjoin(aps, aps.c.router_id == Router.id)
            .where(Router.tenant_id == tenant_id)
            .order_by(Router.name)
        )
        if router_id is not None:
            stmt = stmt.where(Router.id == router_id)
        return list((await self.db.execute(stmt)).all())

    @staticmethod
    def _row(
        router: Router,
        location_name: str | None,
        sessions: int | None,
        ap_count: int | None,
        *,
        agent: bool,
        accounting: bool,
    ) -> RouterOverviewRow:
        if not agent:
            agent_state = "not_configured"
        elif router.wireguard_public_key:
            agent_state = "provisioned"
        else:
            agent_state = "setup_required"
        return RouterOverviewRow(
            id=router.id,
            name=router.name,
            model=router.model,
            firmware_version=router.firmware_version,
            location_id=router.location_id,
            location_name=location_name,
            management_ip=router.management_ip,
            status=router.status,
            last_seen_at=router.last_seen_at,
            provisioning_status=router.provisioning_status,
            active_sessions=(sessions or 0) if accounting else None,
            radius_state="configured" if router.radius_secret_encrypted else "not_configured",
            hotspot_state=(
                "configured"
                if router.hotspot_network_cidr and router.hotspot_gateway_ip
                else "not_configured"
            ),
            network_agent_state=agent_state,
            access_point_count=ap_count or 0,
        )

    async def overview(self, *, tenant_id: UUID) -> RouterOverview:
        agent = network_agent_configured()
        accounting = await accounting_connected(self.db, tenant_id=tenant_id)
        items = [
            self._row(*row, agent=agent, accounting=accounting)
            for row in await self._rows(tenant_id=tenant_id)
        ]
        return RouterOverview(
            summary=RouterFleetSummary(
                total=len(items),
                online=sum(1 for r in items if r.status == "online"),
                offline=sum(1 for r in items if r.status == "offline"),
                unknown=sum(1 for r in items if r.status not in ("online", "offline")),
                setup_incomplete=sum(1 for r in items if r.provisioning_status != "completed"),
                network_agent_configured=agent,
                accounting_connected=accounting,
            ),
            items=items,
        )

    async def detail(self, *, tenant_id: UUID, router_id: UUID) -> RouterDetail:
        rows = await self._rows(tenant_id=tenant_id, router_id=router_id)
        if not rows:
            raise NotFoundError("Router not found")
        router = rows[0][0]
        accounting = await accounting_connected(self.db, tenant_id=tenant_id)
        customers_served = (
            await self.db.execute(
                select(func.count(func.distinct(UserSession.customer_id))).where(
                    UserSession.tenant_id == tenant_id, UserSession.router_id == router_id
                )
            )
        ).scalar_one()
        activity = (
            await self.db.execute(
                select(AuditLog)
                .where(
                    AuditLog.tenant_id == tenant_id,
                    AuditLog.target_type == "router",
                    AuditLog.target_id == router_id,
                )
                .order_by(AuditLog.created_at.desc())
                .limit(25)
            )
        ).scalars()
        return RouterDetail(
            router=self._row(*rows[0], agent=network_agent_configured(), accounting=accounting),
            serial_number=router.serial_number,
            mac_address=router.mac_address,
            hotspot_network_cidr=router.hotspot_network_cidr,
            hotspot_gateway_ip=router.hotspot_gateway_ip,
            hotspot_dns_servers=router.hotspot_dns_servers,
            wireguard_tunnel_ip=router.wireguard_tunnel_ip,
            wireguard_public_key=router.wireguard_public_key,
            created_at=router.created_at,
            customers_served=int(customers_served),
            accounting_connected=accounting,
            activity=[
                RouterActivity(action=a.action, created_at=a.created_at, metadata=a.log_metadata)
                for a in activity
            ],
        )


class LiveSessionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def _query(self, *, tenant_id: UUID) -> Select[Any]:
        # Every join is pinned to the same tenant, so a foreign key that
        # somehow pointed across tenants could never pull the other
        # tenant's customer, package or router into this view.
        return (
            select(
                UserSession,
                Customer,
                Package.name,
                Router.name,
                Location.name,
                CustomerDevice.mac_address,
            )
            .outerjoin(
                Customer,
                and_(Customer.id == UserSession.customer_id, Customer.tenant_id == tenant_id),
            )
            .outerjoin(
                Subscription,
                and_(
                    Subscription.id == UserSession.subscription_id,
                    Subscription.tenant_id == tenant_id,
                ),
            )
            .outerjoin(
                Package, and_(Package.id == Subscription.package_id, Package.tenant_id == tenant_id)
            )
            .outerjoin(
                Router, and_(Router.id == UserSession.router_id, Router.tenant_id == tenant_id)
            )
            .outerjoin(
                Location, and_(Location.id == Router.location_id, Location.tenant_id == tenant_id)
            )
            .outerjoin(
                CustomerDevice,
                and_(
                    CustomerDevice.id == UserSession.device_id,
                    CustomerDevice.tenant_id == tenant_id,
                ),
            )
            .where(UserSession.tenant_id == tenant_id)
        )

    async def list(
        self,
        *,
        tenant_id: UUID,
        state: str | None = None,
        router_id: UUID | None = None,
        location_id: UUID | None = None,
        package_id: UUID | None = None,
        customer_id: UUID | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> LiveSessionPage:
        stmt = self._query(tenant_id=tenant_id)
        if state in ("active", "closed"):
            stmt = stmt.where(UserSession.status == state)
        if router_id:
            stmt = stmt.where(UserSession.router_id == router_id)
        if location_id:
            stmt = stmt.where(Router.location_id == location_id)
        if package_id:
            stmt = stmt.where(Subscription.package_id == package_id)
        if customer_id:
            stmt = stmt.where(UserSession.customer_id == customer_id)
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    Customer.phone.ilike(pattern),
                    Customer.username.ilike(pattern),
                    Customer.first_name.ilike(pattern),
                    Customer.last_name.ilike(pattern),
                    CustomerDevice.mac_address.ilike(pattern),
                    UserSession.ip_address.ilike(pattern),
                    UserSession.session_identifier.ilike(pattern),
                )
            )

        total = (
            await self.db.execute(select(func.count()).select_from(stmt.subquery()))
        ).scalar_one()
        page = max(page, 1)
        page_size = min(max(page_size, 1), 100)
        rows = (
            await self.db.execute(
                stmt.order_by(
                    UserSession.started_at.desc().nulls_last(), UserSession.created_at.desc()
                )
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()

        counts: dict[str, int] = {
            status: int(n)
            for status, n in (
                await self.db.execute(
                    select(UserSession.status, func.count())
                    .where(UserSession.tenant_id == tenant_id)
                    .group_by(UserSession.status)
                )
            ).all()
        }
        now = datetime.now(UTC)
        return LiveSessionPage(
            summary=LiveSessionSummary(
                active=int(counts.get("active", 0)),
                closed=int(counts.get("closed", 0)),
                accounting_connected=bool(counts),
                data_source=DATA_SOURCE,
            ),
            items=[self._row(*row, now=now) for row in rows],
            total=int(total),
            page=page,
            page_size=page_size,
        )

    @staticmethod
    def _row(
        session: UserSession,
        customer: Customer | None,
        package_name: str | None,
        router_name: str | None,
        site_name: str | None,
        mac: str | None,
        *,
        now: datetime,
    ) -> LiveSessionRow:
        duration = None
        if session.started_at is not None:
            end = session.ended_at or (now if session.status == "active" else None)
            if end is not None:
                duration = max(int((end - session.started_at).total_seconds()), 0)
        name = None
        if customer is not None:
            name = " ".join(p for p in (customer.first_name, customer.last_name) if p) or None
        return LiveSessionRow(
            id=session.id,
            state=session.status,
            customer_id=session.customer_id,
            customer_name=name,
            customer_phone=customer.phone if customer else None,
            username=customer.username if customer else None,
            package_name=package_name,
            router_id=session.router_id,
            router_name=router_name,
            site_name=site_name,
            ip_address=session.ip_address,
            mac_address=mac,
            started_at=session.started_at,
            ended_at=session.ended_at,
            duration_seconds=duration,
            bytes_in=session.bytes_in,
            bytes_out=session.bytes_out,
            bytes_total=session.bytes_in + session.bytes_out,
        )
