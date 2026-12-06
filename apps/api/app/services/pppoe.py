"""PPPoE subscriber management.

Path of an authentication:
    subscriber CPE --PPPoE--> tenant's MikroTik (PPPoE server)
        --RADIUS over the WireGuard tunnel--> FreeRADIUS on the Network VPS
The MikroTik is never exposed to the internet; Railway reaches it (for
live sessions and disconnects) only through the signed Network Agent.

RADIUS rows are written through app/services/radius_provisioning.py (agent
in production, a local database in development). Each account is pinned
to its own router's WireGuard address and to PPP (see the agent's
/radius/pppoe-user), so usernames are globally unique and one tenant's
NAS cannot authenticate another tenant's subscriber.

Honesty rules:
  * the account records what RADIUS actually holds (radius_sync_status):
    synced only after a transport confirmed the write; setup_required
    when no transport exists; failed (with a short reason) otherwise;
  * an account is ACTIVE only once synced;
  * disconnect reports what the router said, and is refused (not faked)
    when no Network Agent is configured;
  * live sessions come from the router only; nothing is estimated.

Passwords are encrypted at rest (app.core.crypto) only so RADIUS can be
re-synced. They are returned to staff exactly once (create / reset),
never logged, never put in an audit entry, and never sent by SMS.
"""

import csv
import io
import ipaddress
import re
import secrets
import string
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.enums import PackageAccessType
from app.core.errors import ConflictError, DomainValidationError, NotFoundError
from app.integrations.network_agent.client import (
    NetworkAgentClient,
    NetworkAgentError,
    NetworkAgentNotConfiguredError,
)
from app.models.network import Customer, Package, PppoeAccount, Router
from app.services.audit import write_audit_log
from app.services.packages import require_access_type
from app.services.radius_provisioning import (
    RadiusUnavailableError,
    describe_transport,
    provision_pppoe_access,
    revoke_access,
)

logger = structlog.get_logger("services.pppoe")

# Starts with a letter, so it can never collide with a hotspot username
# (hotspot RADIUS usernames are 255XXXXXXXXX phone numbers).
USERNAME_PATTERN = re.compile(r"^[a-z][a-z0-9._-]{2,31}$")
STATUSES = ("PENDING", "ACTIVE", "SUSPENDED", "EXPIRED", "DISABLED")
_PASSWORD_ALPHABET = "".join(c for c in string.ascii_letters + string.digits if c not in "0O1lI")
_GRANTING = ("PENDING", "ACTIVE")


def generate_password(length: int = 12) -> str:
    return "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(length))


def _validate_password(password: str) -> str:
    if not 8 <= len(password) <= 64:
        raise DomainValidationError("Passwords are 8–64 characters")
    if any(ch.isspace() for ch in password) or not password.isprintable():
        raise DomainValidationError("Passwords cannot contain spaces or control characters")
    return password


def _nas_ip(router: Router) -> str | None:
    raw = (router.wireguard_tunnel_ip or "").split("/")[0].strip()
    try:
        return str(ipaddress.IPv4Address(raw)) if raw else None
    except ValueError:
        return None


def effective_status(account: PppoeAccount, now: datetime | None = None) -> str:
    """ACTIVE past its expiry reads as EXPIRED even before the sweep runs."""
    now = now or datetime.now(UTC)
    if account.status == "ACTIVE" and account.expires_at is not None and account.expires_at <= now:
        return "EXPIRED"
    return account.status


@dataclass
class AccountView:
    account: PppoeAccount
    customer_name: str
    customer_phone: str
    package_name: str
    router_name: str


@dataclass
class SetupStatus:
    transport: str  # network_agent | direct_database | unavailable
    can_provision: bool
    can_query_routers: bool


def setup_status() -> SetupStatus:
    transport = describe_transport()
    return SetupStatus(
        transport=transport,
        can_provision=transport != "unavailable",
        can_query_routers=transport == "network_agent",
    )


class PppoeService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # --- lookups ------------------------------------------------------------

    async def _account(self, tenant_id: UUID, account_id: UUID) -> PppoeAccount:
        row = (
            await self.db.execute(
                select(PppoeAccount).where(
                    PppoeAccount.id == account_id, PppoeAccount.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("PPPoE account not found")
        return row

    async def _owned(self, model: Any, tenant_id: UUID, row_id: UUID, label: str) -> Any:
        row = (
            await self.db.execute(
                select(model).where(model.id == row_id, model.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if row is None:
            # Never reveal that another tenant's row exists.
            raise DomainValidationError(f"{label} not found")
        return row

    async def view(self, tenant_id: UUID, account_id: UUID) -> AccountView:
        views, _ = await self.list(tenant_id=tenant_id, account_id=account_id)
        if not views:
            raise NotFoundError("PPPoE account not found")
        return views[0]

    async def list(
        self,
        *,
        tenant_id: UUID,
        search: str | None = None,
        status: str | None = None,
        router_id: UUID | None = None,
        page: int = 1,
        page_size: int = 25,
        account_id: UUID | None = None,
    ) -> tuple[list[AccountView], int]:
        stmt = (
            select(PppoeAccount, Customer, Package, Router)
            .join(Customer, Customer.id == PppoeAccount.customer_id)
            .join(Package, Package.id == PppoeAccount.package_id)
            .join(Router, Router.id == PppoeAccount.router_id)
            .where(
                PppoeAccount.tenant_id == tenant_id,
                Customer.tenant_id == tenant_id,
                Package.tenant_id == tenant_id,
                Router.tenant_id == tenant_id,
            )
        )
        if account_id is not None:
            stmt = stmt.where(PppoeAccount.id == account_id)
        if router_id is not None:
            stmt = stmt.where(PppoeAccount.router_id == router_id)
        now = datetime.now(UTC)
        if status == "EXPIRED":
            stmt = stmt.where(
                or_(
                    PppoeAccount.status == "EXPIRED",
                    (PppoeAccount.status == "ACTIVE") & (PppoeAccount.expires_at <= now),
                )
            )
        elif status == "ACTIVE":
            stmt = stmt.where(
                PppoeAccount.status == "ACTIVE",
                or_(PppoeAccount.expires_at.is_(None), PppoeAccount.expires_at > now),
            )
        elif status:
            stmt = stmt.where(PppoeAccount.status == status)
        if search:
            like = f"%{search.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    PppoeAccount.username.ilike(like),
                    func.lower(func.coalesce(Customer.first_name, "")).like(like),
                    func.lower(func.coalesce(Customer.last_name, "")).like(like),
                    Customer.phone.like(like),
                    func.lower(Customer.customer_number).like(like),
                )
            )
        total = (
            await self.db.execute(select(func.count()).select_from(stmt.subquery()))
        ).scalar_one()
        rows = (
            await self.db.execute(
                stmt.order_by(PppoeAccount.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        views = [
            AccountView(
                account=acc,
                customer_name=" ".join(p for p in (cust.first_name, cust.last_name) if p)
                or cust.customer_number,
                customer_phone=cust.phone,
                package_name=pkg.name,
                router_name=rtr.name,
            )
            for acc, cust, pkg, rtr in rows
        ]
        return views, int(total)

    # --- RADIUS sync ----------------------------------------------------------

    async def _sync(self, account: PppoeAccount) -> None:
        """Makes RADIUS match the account. Records exactly what happened."""
        grant = account.status in _GRANTING and effective_status(account) != "EXPIRED"
        try:
            if grant:
                router = (
                    await self.db.execute(select(Router).where(Router.id == account.router_id))
                ).scalar_one()
                package = (
                    await self.db.execute(select(Package).where(Package.id == account.package_id))
                ).scalar_one()
                nas_ip = _nas_ip(router)
                if nas_ip is None:
                    account.radius_sync_status = "setup_required"
                    account.radius_sync_error = "router_tunnel_missing"
                    await self.db.flush()
                    return
                await provision_pppoe_access(
                    username=account.username,
                    package_id=package.id,
                    password=decrypt_secret(account.password_encrypted),
                    nas_source_ip=nas_ip,
                    expires_epoch=(
                        int(account.expires_at.timestamp()) if account.expires_at else None
                    ),
                    download_speed_kbps=package.download_speed_kbps,
                    upload_speed_kbps=package.upload_speed_kbps,
                    # Identical to hotspot activation, so syncing the
                    # shared package group never changes hotspot limits.
                    session_timeout_seconds=(
                        package.duration_minutes * 60 if package.duration_minutes else None
                    ),
                    simultaneous_sessions=package.simultaneous_sessions,
                )
            else:
                await revoke_access(username=account.username)
        except RadiusUnavailableError as exc:
            if describe_transport() == "unavailable":
                account.radius_sync_status = "setup_required"
                account.radius_sync_error = "radius_not_configured"
            else:
                account.radius_sync_status = "failed"
                account.radius_sync_error = "radius_unreachable"
            logger.warning(
                "pppoe.radius_sync_failed",
                account_id=str(account.id),
                transport=describe_transport(),
                error=type(exc).__name__,
            )
            await self.db.flush()
            return
        account.radius_sync_status = "synced"
        account.radius_sync_error = None
        account.radius_synced_at = datetime.now(UTC)
        if grant and account.status == "PENDING":
            account.status = "ACTIVE"
        await self.db.flush()

    async def resync(self, *, tenant_id: UUID, actor_id: UUID, account_id: UUID) -> PppoeAccount:
        account = await self._account(tenant_id, account_id)
        await self._sync(account)
        await self._audit(tenant_id, actor_id, "pppoe.radius_resynced", account)
        return account

    # --- create / update --------------------------------------------------------

    async def create(
        self,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        customer_id: UUID,
        package_id: UUID,
        router_id: UUID,
        username: str,
        password: str | None,
        expires_at: datetime | None,
        notes: str | None,
    ) -> tuple[PppoeAccount, str]:
        """Returns the account and its plaintext password — the only time
        the password leaves the server unprompted."""
        await self._owned(Customer, tenant_id, customer_id, "Customer")
        package: Package = await self._owned(Package, tenant_id, package_id, "Package")
        require_access_type(package, PackageAccessType.PPPOE)
        await self._owned(Router, tenant_id, router_id, "Router")
        clean = username.strip().lower()
        if not USERNAME_PATTERN.match(clean):
            raise DomainValidationError(
                "Usernames are 3–32 characters: lowercase letters, numbers, dots, dashes or "
                "underscores, starting with a letter"
            )
        taken = (
            await self.db.execute(select(PppoeAccount.id).where(PppoeAccount.username == clean))
        ).scalar_one_or_none()
        if taken is not None:
            # Usernames are global (RADIUS has no tenant column); the
            # message does not say which tenant holds it.
            raise ConflictError("This username is already taken. Choose another.")
        plain = _validate_password(password) if password else generate_password()
        if expires_at is None and package.duration_minutes:
            expires_at = datetime.now(UTC) + timedelta(minutes=package.duration_minutes)
        if expires_at is not None and expires_at.tzinfo is None:
            raise DomainValidationError("Expiry must include a time zone")

        account = PppoeAccount(
            tenant_id=tenant_id,
            customer_id=customer_id,
            package_id=package_id,
            router_id=router_id,
            username=clean,
            password_encrypted=encrypt_secret(plain),
            status="PENDING",
            radius_sync_status="pending",
            expires_at=expires_at,
            notes=(notes or "").strip()[:500] or None,
            password_changed_at=datetime.now(UTC),
            created_by=actor_id,
        )
        self.db.add(account)
        await self.db.flush()
        await self._sync(account)
        await self._audit(tenant_id, actor_id, "pppoe.account_created", account)
        return account, plain

    async def update(
        self,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        account_id: UUID,
        package_id: UUID | None,
        router_id: UUID | None,
        expires_at: datetime | None,
        clear_expiry: bool,
        notes: str | None,
    ) -> PppoeAccount:
        account = await self._account(tenant_id, account_id)
        changed: list[str] = []
        if package_id is not None and package_id != account.package_id:
            new_package: Package = await self._owned(Package, tenant_id, package_id, "Package")
            require_access_type(new_package, PackageAccessType.PPPOE)
            account.package_id = package_id
            changed.append("package")
        if router_id is not None and router_id != account.router_id:
            await self._owned(Router, tenant_id, router_id, "Router")
            account.router_id = router_id
            changed.append("router")
        if clear_expiry:
            account.expires_at = None
            changed.append("expiry")
        elif expires_at is not None:
            if expires_at.tzinfo is None:
                raise DomainValidationError("Expiry must include a time zone")
            account.expires_at = expires_at
            if account.status == "EXPIRED" and expires_at > datetime.now(UTC):
                account.status = "ACTIVE"
            changed.append("expiry")
        if notes is not None:
            account.notes = notes.strip()[:500] or None
            changed.append("notes")
        await self.db.flush()
        if set(changed) - {"notes"}:
            await self._sync(account)
        await self._audit(tenant_id, actor_id, "pppoe.account_updated", account, fields=changed)
        return account

    # --- lifecycle --------------------------------------------------------------

    async def suspend(
        self, *, tenant_id: UUID, actor_id: UUID, account_id: UUID, reason: str | None
    ) -> PppoeAccount:
        account = await self._account(tenant_id, account_id)
        if account.status == "DISABLED":
            raise ConflictError("This account is disabled")
        account.status = "SUSPENDED"
        account.suspended_reason = (reason or "").strip()[:200] or None
        await self.db.flush()
        await self._sync(account)
        await self._audit(tenant_id, actor_id, "pppoe.account_suspended", account)
        return account

    async def reactivate(
        self, *, tenant_id: UUID, actor_id: UUID, account_id: UUID
    ) -> PppoeAccount:
        account = await self._account(tenant_id, account_id)
        if account.expires_at is not None and account.expires_at <= datetime.now(UTC):
            raise ConflictError("This account has expired: renew it instead")
        # PENDING until RADIUS confirms the rows are back; _sync promotes it.
        account.status = "PENDING"
        account.suspended_reason = None
        await self.db.flush()
        await self._sync(account)
        await self._audit(tenant_id, actor_id, "pppoe.account_reactivated", account)
        return account

    async def renew(self, *, tenant_id: UUID, actor_id: UUID, account_id: UUID) -> PppoeAccount:
        """Extends by one period of the account's package, from now or from
        the current expiry, whichever is later."""
        account = await self._account(tenant_id, account_id)
        if account.status == "DISABLED":
            raise ConflictError("This account is disabled")
        package = (
            await self.db.execute(select(Package).where(Package.id == account.package_id))
        ).scalar_one()
        if not package.duration_minutes:
            raise ConflictError("This package has no duration, so there is nothing to renew")
        now = datetime.now(UTC)
        base = account.expires_at if account.expires_at and account.expires_at > now else now
        account.expires_at = base + timedelta(minutes=package.duration_minutes)
        if account.status in ("EXPIRED", "ACTIVE"):
            account.status = "PENDING"
        await self.db.flush()
        await self._sync(account)
        await self._audit(tenant_id, actor_id, "pppoe.account_renewed", account)
        return account

    async def disable(self, *, tenant_id: UUID, actor_id: UUID, account_id: UUID) -> PppoeAccount:
        account = await self._account(tenant_id, account_id)
        account.status = "DISABLED"
        await self.db.flush()
        await self._sync(account)
        await self._audit(tenant_id, actor_id, "pppoe.account_disabled", account)
        return account

    async def reset_password(
        self, *, tenant_id: UUID, actor_id: UUID, account_id: UUID, password: str | None
    ) -> tuple[PppoeAccount, str]:
        account = await self._account(tenant_id, account_id)
        plain = _validate_password(password) if password else generate_password()
        account.password_encrypted = encrypt_secret(plain)
        account.password_changed_at = datetime.now(UTC)
        await self.db.flush()
        await self._sync(account)
        # The audit entry records THAT it changed — never the value.
        await self._audit(tenant_id, actor_id, "pppoe.password_reset", account)
        return account, plain

    async def disconnect(
        self, *, tenant_id: UUID, actor_id: UUID, account_id: UUID
    ) -> dict[str, Any]:
        account = await self._account(tenant_id, account_id)
        if not setup_status().can_query_routers:
            raise ConflictError(
                "Setup required: disconnecting needs the Network Agent, which is not "
                "configured on this deployment"
            )
        try:
            async with NetworkAgentClient() as client:
                result = await client.disconnect_ppp_user(
                    router_id=account.router_id, username=account.username
                )
        except (NetworkAgentError, NetworkAgentNotConfiguredError) as exc:
            raise ConflictError(
                "The router could not be reached through the Network Agent"
            ) from exc
        await self._audit(
            tenant_id,
            actor_id,
            "pppoe.session_disconnected",
            account,
            disconnected=result.disconnected,
        )
        return {"disconnected": result.disconnected, "detail": result.detail}

    # --- live sessions ------------------------------------------------------------

    async def live_sessions(self, *, tenant_id: UUID) -> dict[str, Any]:
        """Active PPP sessions read from this tenant's routers, filtered to
        this tenant's own usernames. Nothing is cached or estimated."""
        status = setup_status()
        if not status.can_query_routers:
            return {"state": "setup_required", "sessions": [], "unreachable_routers": []}
        accounts = (
            await self.db.execute(
                select(PppoeAccount.id, PppoeAccount.username, PppoeAccount.router_id).where(
                    PppoeAccount.tenant_id == tenant_id
                )
            )
        ).all()
        if not accounts:
            return {"state": "ok", "sessions": [], "unreachable_routers": []}
        by_router: dict[UUID, dict[str, UUID]] = {}
        for acc_id, username, router_id in accounts:
            by_router.setdefault(router_id, {})[username] = acc_id
        sessions: list[dict[str, Any]] = []
        unreachable: list[str] = []
        try:
            async with NetworkAgentClient() as client:
                for router_id, users in by_router.items():
                    try:
                        rows = await client.get_active_ppp_sessions(router_id=router_id)
                    except NetworkAgentError:
                        unreachable.append(str(router_id))
                        continue
                    for row in rows:
                        if row.user in users:
                            sessions.append(
                                {
                                    "account_id": users[row.user],
                                    "username": row.user,
                                    "router_id": router_id,
                                    "address": row.address,
                                    "caller_id": row.caller_id,
                                    "uptime": row.uptime,
                                }
                            )
        except NetworkAgentNotConfiguredError:
            return {"state": "setup_required", "sessions": [], "unreachable_routers": []}
        return {"state": "ok", "sessions": sessions, "unreachable_routers": unreachable}

    # --- expiry sweep ----------------------------------------------------------------

    async def expire_due(self, *, limit: int = 500) -> dict[str, int]:
        """Marks ACTIVE accounts past expiry EXPIRED and removes their RADIUS
        rows. Safe to run repeatedly (internal route, cron)."""
        now = datetime.now(UTC)
        due = list(
            (
                await self.db.execute(
                    select(PppoeAccount)
                    .where(
                        PppoeAccount.status.in_(_GRANTING),
                        PppoeAccount.expires_at.is_not(None),
                        PppoeAccount.expires_at <= now,
                    )
                    .limit(limit)
                )
            ).scalars()
        )
        revoked = 0
        for account in due:
            account.status = "EXPIRED"
            await self.db.flush()
            await self._sync(account)
            if account.radius_sync_status == "synced":
                revoked += 1
            await self._audit(account.tenant_id, None, "pppoe.account_expired", account)
        return {"expired": len(due), "revoked": revoked}

    # --- export -------------------------------------------------------------------------

    async def export_csv(
        self, *, tenant_id: UUID, search: str | None, status: str | None, router_id: UUID | None
    ) -> str:
        views, _ = await self.list(
            tenant_id=tenant_id,
            search=search,
            status=status,
            router_id=router_id,
            page=1,
            page_size=10_000,
        )
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(
            ["username", "customer", "phone", "package", "router", "status", "expires_at", "radius"]
        )
        for v in views:
            writer.writerow(
                [
                    _safe_cell(v.account.username),
                    _safe_cell(v.customer_name),
                    _safe_cell(v.customer_phone),
                    _safe_cell(v.package_name),
                    _safe_cell(v.router_name),
                    effective_status(v.account),
                    v.account.expires_at.isoformat() if v.account.expires_at else "",
                    v.account.radius_sync_status,
                ]
            )
        return out.getvalue()

    async def _audit(
        self,
        tenant_id: UUID,
        actor_id: UUID | None,
        action: str,
        account: PppoeAccount,
        **extra: Any,
    ) -> None:
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action=action,
            target_type="pppoe_account",
            target_id=account.id,
            metadata={
                "username": account.username,
                "status": account.status,
                "radius": account.radius_sync_status,
                **extra,
            },
        )


def _safe_cell(value: str) -> str:
    """Neutralizes spreadsheet formula injection in exported text."""
    return f"'{value}" if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value
