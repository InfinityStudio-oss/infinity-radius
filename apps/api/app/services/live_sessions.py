"""Unified live sessions (hotspot + PPPoE) read from the tenant's own routers
through the Network Agent, then joined to customers, subscriptions and
PPPoE accounts — every lookup pinned to the caller's tenant.

Hotspot logins use the customer's phone as the RADIUS username (see
captive activation), so a hotspot row maps to a customer by phone. PPPoE
rows map by the account username. Anything the router doesn't identify
stays unknown rather than guessed.
"""

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import SubscriptionStatus
from app.core.errors import ConflictError, NotFoundError
from app.integrations.network_agent.client import (
    NetworkAgentClient,
    NetworkAgentError,
    NetworkAgentNotConfiguredError,
)
from app.models.network import Customer, Location, Package, PppoeAccount, Router, Subscription
from app.schemas.live_sessions import (
    UnifiedLiveSessions,
    UnifiedSessionRow,
    UnifiedSessionSummary,
)
from app.services.access_points import network_agent_configured
from app.services.audit import write_audit_log

_UNIT_SECONDS = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}
_UNITS = re.compile(r"(\d+)([wdhms])")
_CLOCK = re.compile(r"^(?:(\d+)d)?(\d{1,2}):(\d{2}):(\d{2})$")


def parse_uptime(value: str | None) -> int | None:
    """RouterOS uptime ("1w2d3h4m5s", or "1d02:03:04") to seconds; None if
    the router sent nothing or something we don't recognise."""
    if not value:
        return None
    text = value.strip()
    clock = _CLOCK.match(text)
    if clock:
        days, h, m, s = clock.groups()
        return int(days or 0) * 86400 + int(h) * 3600 + int(m) * 60 + int(s)
    parts = _UNITS.findall(text)
    if not parts or "".join(n + u for n, u in parts) != text:
        return None
    return sum(int(n) * _UNIT_SECONDS[u] for n, u in parts)


def _name(customer: Customer | None) -> str | None:
    if customer is None:
        return None
    return " ".join(p for p in (customer.first_name, customer.last_name) if p) or None


class LiveSessionsService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _routers(self, tenant_id: UUID) -> list[tuple[Router, str | None]]:
        """Only routers with a WireGuard tunnel: the agent cannot reach any other."""
        rows = (
            await self.db.execute(
                select(Router, Location.name)
                .outerjoin(
                    Location,
                    (Location.id == Router.location_id) & (Location.tenant_id == tenant_id),
                )
                .where(Router.tenant_id == tenant_id, Router.wireguard_tunnel_ip.is_not(None))
                .order_by(Router.name)
            )
        ).all()
        return [(r, site) for r, site in rows]

    async def live(
        self,
        *,
        tenant_id: UUID,
        can_manage: bool,
        access_type: str | None = None,
        router_id: UUID | None = None,
        search: str | None = None,
    ) -> UnifiedLiveSessions:
        now = datetime.now(UTC)
        empty = UnifiedSessionSummary(total=0, hotspot=0, pppoe=0)
        routers = await self._routers(tenant_id)
        missing: list[Any] = []
        if not network_agent_configured():
            missing.append("network_agent")
        if not routers:
            missing.append("routers")
        if missing:
            return UnifiedLiveSessions(
                state="setup_required",
                missing=missing,
                can_disconnect=False,
                unreachable_routers=[],
                fetched_at=now,
                summary=empty,
                items=[],
            )
        if router_id is not None:
            routers = [(r, s) for r, s in routers if r.id == router_id]

        hotspot_raw: list[tuple[Router, str | None, Any]] = []
        ppp_raw: list[tuple[Router, str | None, Any]] = []
        unreachable: list[str] = []
        try:
            async with NetworkAgentClient() as client:
                for router, site in routers:
                    try:
                        if access_type in (None, "hotspot"):
                            for hs in await client.get_active_hotspot_sessions(
                                router_id=router.id
                            ):
                                hotspot_raw.append((router, site, hs))
                        if access_type in (None, "pppoe"):
                            for ppp in await client.get_active_ppp_sessions(router_id=router.id):
                                ppp_raw.append((router, site, ppp))
                    except NetworkAgentError:
                        unreachable.append(router.name)
        except NetworkAgentNotConfiguredError:
            return UnifiedLiveSessions(
                state="setup_required",
                missing=["network_agent"],
                can_disconnect=False,
                unreachable_routers=[],
                fetched_at=now,
                summary=empty,
                items=[],
            )

        items = await self._hotspot_rows(tenant_id, hotspot_raw, now)
        items += await self._ppp_rows(tenant_id, ppp_raw, now)
        if search and search.strip():
            needle = search.strip().lower()
            items = [
                i
                for i in items
                if any(
                    needle in (v or "").lower()
                    for v in (
                        i.username,
                        i.customer_name,
                        i.customer_phone,
                        i.ip_address,
                        i.mac_address,
                        i.package_name,
                    )
                )
            ]
        items.sort(key=lambda i: i.started_at or now, reverse=True)
        return UnifiedLiveSessions(
            state="ok",
            missing=[],
            can_disconnect=can_manage,
            unreachable_routers=unreachable,
            fetched_at=now,
            summary=UnifiedSessionSummary(
                total=len(items),
                hotspot=sum(1 for i in items if i.access_type == "hotspot"),
                pppoe=sum(1 for i in items if i.access_type == "pppoe"),
            ),
            items=items,
        )

    async def _hotspot_rows(
        self, tenant_id: UUID, raw: list[tuple[Router, str | None, Any]], now: datetime
    ) -> list[UnifiedSessionRow]:
        users = {row.user for _, _, row in raw if row.user}
        customers: dict[str, Customer] = {}
        if users:
            for c in (
                await self.db.execute(
                    select(Customer).where(
                        Customer.tenant_id == tenant_id, Customer.phone.in_(users)
                    )
                )
            ).scalars():
                customers[c.phone] = c
        subs: dict[UUID, tuple[Subscription, str]] = {}
        if customers:
            ids = [c.id for c in customers.values()]
            rows = (
                await self.db.execute(
                    select(Subscription, Package.name)
                    .join(
                        Package,
                        (Package.id == Subscription.package_id) & (Package.tenant_id == tenant_id),
                    )
                    .where(
                        Subscription.tenant_id == tenant_id,
                        Subscription.customer_id.in_(ids),
                        Subscription.status == SubscriptionStatus.ACTIVE,
                    )
                    .order_by(Subscription.activated_at.desc().nulls_last())
                )
            ).all()
            for sub, pkg in rows:
                subs.setdefault(sub.customer_id, (sub, pkg))  # newest first
        out = []
        for router, site, row in raw:
            customer = customers.get(row.user)
            sub_pkg = subs.get(customer.id) if customer else None
            seconds = parse_uptime(row.uptime)
            out.append(
                UnifiedSessionRow(
                    id=f"hotspot:{router.id}:{row.session_id}",
                    access_type="hotspot",
                    router_id=router.id,
                    router_name=router.name,
                    site_name=site,
                    session_id=row.session_id,
                    username=row.user,
                    customer_id=customer.id if customer else None,
                    customer_name=_name(customer),
                    customer_phone=customer.phone if customer else None,
                    package_name=sub_pkg[1] if sub_pkg else None,
                    subscription_id=sub_pkg[0].id if sub_pkg else None,
                    subscription_status=sub_pkg[0].status if sub_pkg else None,
                    pppoe_account_id=None,
                    expires_at=sub_pkg[0].expires_at if sub_pkg else None,
                    ip_address=row.address,
                    mac_address=row.mac_address,
                    uptime=row.uptime,
                    started_at=now - timedelta(seconds=seconds) if seconds is not None else None,
                    duration_seconds=seconds,
                    bytes_in=int(row.bytes_in) if row.bytes_in is not None else None,
                    bytes_out=int(row.bytes_out) if row.bytes_out is not None else None,
                )
            )
        return out

    async def _ppp_rows(
        self, tenant_id: UUID, raw: list[tuple[Router, str | None, Any]], now: datetime
    ) -> list[UnifiedSessionRow]:
        users = {row.user for _, _, row in raw if row.user}
        accounts: dict[str, tuple[PppoeAccount, Customer, str]] = {}
        if users:
            rows = (
                await self.db.execute(
                    select(PppoeAccount, Customer, Package.name)
                    .join(
                        Customer,
                        (Customer.id == PppoeAccount.customer_id)
                        & (Customer.tenant_id == tenant_id),
                    )
                    .join(
                        Package,
                        (Package.id == PppoeAccount.package_id) & (Package.tenant_id == tenant_id),
                    )
                    .where(PppoeAccount.tenant_id == tenant_id, PppoeAccount.username.in_(users))
                )
            ).all()
            accounts = {a.username: (a, c, p) for a, c, p in rows}
        out = []
        for router, site, row in raw:
            # Accounts are looked up only within this tenant (usernames are
            # global in RADIUS), so another tenant's user stays anonymous.
            found = accounts.get(row.user)
            account, customer, package = found if found else (None, None, None)
            seconds = parse_uptime(row.uptime)
            out.append(
                UnifiedSessionRow(
                    id=f"pppoe:{router.id}:{row.session_id}",
                    access_type="pppoe",
                    router_id=router.id,
                    router_name=router.name,
                    site_name=site,
                    session_id=row.session_id,
                    username=row.user,
                    customer_id=customer.id if customer else None,
                    customer_name=_name(customer),
                    customer_phone=customer.phone if customer else None,
                    package_name=package,
                    subscription_id=None,
                    subscription_status=account.status if account else None,
                    pppoe_account_id=account.id if account else None,
                    expires_at=account.expires_at if account else None,
                    ip_address=row.address,
                    mac_address=row.caller_id,
                    uptime=row.uptime,
                    started_at=now - timedelta(seconds=seconds) if seconds is not None else None,
                    duration_seconds=seconds,
                    bytes_in=None,
                    bytes_out=None,
                )
            )
        return out

    async def disconnect_hotspot(
        self, *, tenant_id: UUID, actor_id: UUID, router_id: UUID, session_id: str
    ) -> dict[str, Any]:
        router = (
            await self.db.execute(
                select(Router).where(Router.id == router_id, Router.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if router is None:
            raise NotFoundError("Router not found")
        if not network_agent_configured():
            raise ConflictError("Network control unavailable: the Network Agent is not configured")
        try:
            async with NetworkAgentClient() as client:
                result = await client.disconnect_hotspot_user(
                    router_id=router.id, session_id=session_id
                )
        except (NetworkAgentError, NetworkAgentNotConfiguredError) as exc:
            raise ConflictError(
                "The router could not be reached through the Network Agent"
            ) from exc
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="hotspot.session_disconnected",
            target_type="router",
            target_id=router.id,
            metadata={"session_id": session_id, "disconnected": result.disconnected},
        )
        return {"disconnected": result.disconnected, "detail": result.detail}
