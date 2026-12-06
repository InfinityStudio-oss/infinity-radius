"""Captive Portal Studio — the tenant's draft/publish workflow for the WiFi
login and purchase page their customers see.

DRAFT vs PUBLISHED. The studio only ever writes `draft_config`. Hotspot
customers only ever see `published_config`. `publish()` is the one place
the two meet: it re-validates the draft against the tenant's CURRENT
packages and logos, copies it, bumps `version` and records who did it.

Prices are never part of a config. The portal shows packages straight
from the packages table at request time, and the payment flow reads the
price from the package row again (app/services/captive_portal.py), so no
studio setting can change what a customer is charged.
"""

import hashlib
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import DomainValidationError, NotFoundError
from app.core.images import ImageValidationError, inspect_logo
from app.models.experience import CaptivePortalConfig, CaptivePortalLogo
from app.models.network import Package
from app.models.tenancy import Profile, Tenant
from app.payment_gateways.routing import (
    CollectionRoute,
    GatewayUnavailableError,
    gateway_requires_customer_details,
    resolve_collection_gateway,
)
from app.schemas.captive_studio import (
    LogoUploadResult,
    PortalConfig,
    PublicPortalBranding,
    PublicPortalConfig,
    StudioPackageRead,
    StudioPaymentRoute,
    StudioState,
)
from app.services.audit import write_audit_log
from app.services.packages import PackageService

LOGO_PATH = "/api/v1/public/captive-portal/logos/{logo_id}"


def logo_path(logo_id: UUID) -> str:
    return LOGO_PATH.format(logo_id=logo_id)


async def describe_payment_route(db: AsyncSession, *, tenant_id: UUID) -> StudioPaymentRoute:
    """Whether a captive purchase could start right now, and through what.

    Mirrors the gate order in CaptivePortalService.initiate_payment exactly
    (kill switches, then routing with NO fallback) without creating
    anything — tests/test_captive_studio.py asserts the two agree. Used so
    the portal never offers a purchase button that would only fail, and
    never names a provider the tenant is not actually routed through.
    """
    settings = get_settings()
    selcom_open = bool(
        settings.selcom_collection_enabled and settings.selcom_collection_production_enabled
    )
    if not selcom_open and not settings.tenant_gateway_collections_enabled:
        return StudioPaymentRoute(
            state="unavailable", route=None, provider_label=None, reason="collections_disabled"
        )
    try:
        resolved = await resolve_collection_gateway(db, tenant_id=tenant_id)
    except GatewayUnavailableError:
        return StudioPaymentRoute(
            state="unavailable", route=None, provider_label=None, reason="gateway_unavailable"
        )
    if resolved.route is CollectionRoute.TENANT_GATEWAY and resolved.gateway is not None:
        return StudioPaymentRoute(
            state="available",
            route=CollectionRoute.TENANT_GATEWAY.value,
            provider_label=resolved.gateway.display_name,
            requires_customer_details=gateway_requires_customer_details(resolved.gateway),
        )
    if not selcom_open:
        return StudioPaymentRoute(
            state="unavailable",
            route=None,
            provider_label=None,
            reason="infinity_gateway_disabled",
        )
    return StudioPaymentRoute(
        state="available", route=CollectionRoute.INFINITY_BILLING.value, provider_label=None
    )


def _default_config(tenant: Tenant) -> PortalConfig:
    """What a tenant starts from: their existing branding, nothing invented."""
    # Each attempt drops a legacy value that doesn't validate (a non-#RRGGBB
    # colour, a name with angle brackets) rather than inventing a substitute.
    candidates: list[dict[str, Any]] = [
        {"business_name": tenant.name[:60], "accent_color": tenant.brand_color},
        {"business_name": tenant.name[:60]},
        {},
    ]
    for branding in candidates:
        try:
            return PortalConfig.model_validate({"branding": branding})
        except ValueError:
            continue
    return PortalConfig()  # pragma: no cover — the empty candidate always validates


def _dump(config: PortalConfig) -> dict[str, Any]:
    return config.model_dump(mode="json")


class CaptiveStudioService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # --- loading -------------------------------------------------------

    async def _tenant(self, tenant_id: UUID) -> Tenant:
        tenant = (
            await self.db.execute(select(Tenant).where(Tenant.id == tenant_id))
        ).scalar_one_or_none()
        if tenant is None:
            raise NotFoundError("Tenant not found")
        return tenant

    async def _row(
        self, tenant_id: UUID, *, for_update: bool = False
    ) -> CaptivePortalConfig | None:
        stmt = select(CaptivePortalConfig).where(CaptivePortalConfig.tenant_id == tenant_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def _row_or_create(self, tenant_id: UUID) -> CaptivePortalConfig:
        row = await self._row(tenant_id, for_update=True)
        if row is not None:
            return row
        tenant = await self._tenant(tenant_id)
        row = CaptivePortalConfig(tenant_id=tenant_id, draft_config=_dump(_default_config(tenant)))
        self.db.add(row)
        await self.db.flush()
        await self.db.refresh(row)
        return row

    async def _active_packages(self, tenant_id: UUID) -> list[Package]:
        return list(await PackageService(self.db).list_active_packages(tenant_id=tenant_id))

    async def _validate_references(self, *, tenant_id: UUID, config: PortalConfig) -> None:
        """Every id in a config must belong to THIS tenant — a featured
        package, a hidden package or a logo from another tenant is refused,
        never silently stored."""
        if config.branding.logo_id is not None:
            owned = (
                await self.db.execute(
                    select(CaptivePortalLogo.id).where(
                        CaptivePortalLogo.id == config.branding.logo_id,
                        CaptivePortalLogo.tenant_id == tenant_id,
                    )
                )
            ).scalar_one_or_none()
            if owned is None:
                raise DomainValidationError("That logo does not belong to this account")

        package_ids = set(config.packages.hidden_package_ids)
        if config.packages.featured_package_id is not None:
            package_ids.add(config.packages.featured_package_id)
        if package_ids:
            found = set(
                (
                    await self.db.execute(
                        select(Package.id).where(
                            Package.tenant_id == tenant_id, Package.id.in_(package_ids)
                        )
                    )
                ).scalars()
            )
            if found != package_ids:
                raise DomainValidationError("A selected package does not belong to this account")
        if (
            config.packages.featured_package_id is not None
            and config.packages.featured_package_id in config.packages.hidden_package_ids
        ):
            raise DomainValidationError("The featured package cannot also be hidden")

    # --- studio --------------------------------------------------------

    async def get_state(self, *, tenant_id: UUID, can_edit: bool) -> StudioState:
        tenant = await self._tenant(tenant_id)
        row = await self._row(tenant_id)
        draft = (
            PortalConfig.model_validate(row.draft_config)
            if row is not None and row.draft_config
            else _default_config(tenant)
        )
        published = (
            PortalConfig.model_validate(row.published_config)
            if row is not None and row.published_config is not None
            else None
        )
        published_by_name = None
        if row is not None and row.published_by is not None:
            profile = (
                await self.db.execute(select(Profile).where(Profile.id == row.published_by))
            ).scalar_one_or_none()
            if profile is not None:
                published_by_name = profile.full_name or profile.email

        packages = await self._active_packages(tenant_id)
        return StudioState(
            draft=draft,
            published=published,
            version=row.version if row is not None else 0,
            has_unpublished_changes=published is None or _dump(draft) != _dump(published),
            draft_updated_at=row.draft_updated_at if row is not None else None,
            published_at=row.published_at if row is not None else None,
            published_by_name=published_by_name,
            tenant_name=tenant.name,
            logo_url=logo_path(draft.branding.logo_id) if draft.branding.logo_id else None,
            packages=[
                StudioPackageRead.model_validate(p, from_attributes=True) for p in packages
            ],
            payment=await describe_payment_route(self.db, tenant_id=tenant_id),
            can_edit=can_edit,
        )

    async def save_draft(
        self, *, tenant_id: UUID, actor_id: UUID, config: PortalConfig
    ) -> CaptivePortalConfig:
        await self._validate_references(tenant_id=tenant_id, config=config)
        row = await self._row_or_create(tenant_id)
        row.draft_config = _dump(config)
        row.draft_updated_at = datetime.now(UTC)
        row.draft_updated_by = actor_id
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="captive_portal.draft_saved",
            target_type="captive_portal_config",
            target_id=row.id,
            metadata={"template": config.template},
        )
        return row

    async def publish(self, *, tenant_id: UUID, actor_id: UUID) -> CaptivePortalConfig:
        row = await self._row_or_create(tenant_id)
        draft = PortalConfig.model_validate(row.draft_config)
        # Re-checked at publish time: a package archived or a logo deleted
        # since the draft was saved must not reach the live portal.
        await self._validate_references(tenant_id=tenant_id, config=draft)
        row.published_config = _dump(draft)
        row.version = row.version + 1
        row.published_at = datetime.now(UTC)
        row.published_by = actor_id
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="captive_portal.published",
            target_type="captive_portal_config",
            target_id=row.id,
            metadata={"version": row.version, "template": draft.template},
        )
        return row

    async def discard_draft(self, *, tenant_id: UUID, actor_id: UUID) -> CaptivePortalConfig:
        row = await self._row(tenant_id, for_update=True)
        if row is None or row.published_config is None:
            raise DomainValidationError("There is no published portal to revert to")
        row.draft_config = dict(row.published_config)
        row.draft_updated_at = datetime.now(UTC)
        row.draft_updated_by = actor_id
        await self.db.flush()
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="captive_portal.draft_discarded",
            target_type="captive_portal_config",
            target_id=row.id,
        )
        return row

    async def upload_logo(
        self, *, tenant_id: UUID, actor_id: UUID, data: bytes
    ) -> LogoUploadResult:
        try:
            info = inspect_logo(data)
        except ImageValidationError as exc:
            raise DomainValidationError(str(exc)) from exc
        logo = CaptivePortalLogo(
            tenant_id=tenant_id,
            content_type=info.content_type,
            data=data,
            width=info.width,
            height=info.height,
            byte_size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            created_by=actor_id,
        )
        self.db.add(logo)
        await self.db.flush()
        await self.db.refresh(logo)
        await write_audit_log(
            self.db,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="captive_portal.logo_uploaded",
            target_type="captive_portal_logo",
            target_id=logo.id,
            metadata={"content_type": info.content_type, "bytes": len(data)},
        )
        return LogoUploadResult(
            logo_id=logo.id,
            url=logo_path(logo.id),
            width=info.width,
            height=info.height,
            content_type=info.content_type,
        )

    # --- public ----------------------------------------------------------

    async def get_logo(self, *, logo_id: UUID) -> CaptivePortalLogo | None:
        return (
            await self.db.execute(select(CaptivePortalLogo).where(CaptivePortalLogo.id == logo_id))
        ).scalar_one_or_none()

    async def published_config(self, *, tenant_id: UUID) -> tuple[PortalConfig, int]:
        """The live config, or — before a tenant's first publish — the
        default built from their existing branding (version 0)."""
        row = await self._row(tenant_id)
        if row is not None and row.published_config is not None:
            return PortalConfig.model_validate(row.published_config), row.version
        return _default_config(await self._tenant(tenant_id)), 0

    async def public_config(self, *, tenant_id: UUID) -> PublicPortalConfig:
        tenant = await self._tenant(tenant_id)
        config, version = await self.published_config(tenant_id=tenant_id)
        route = await describe_payment_route(self.db, tenant_id=tenant_id)
        if config.branding.logo_id is not None:
            logo_url: str | None = logo_path(config.branding.logo_id)
        else:
            # Legacy tenant-level logo, if one was ever set.
            logo_url = tenant.logo_url
        return PublicPortalConfig(
            version=version,
            template=config.template,
            branding=PublicPortalBranding(
                business_name=config.branding.business_name or tenant.name,
                logo_url=logo_url,
                accent_color=config.branding.accent_color,
                welcome_message=config.branding.welcome_message,
                footer_text=config.branding.footer_text,
            ),
            support=config.support,
            packages=config.packages,
            voucher_enabled=config.voucher.enabled,
            payments_enabled=config.payments.enabled and route.state == "available",
            payment_provider_label=route.provider_label if route.state == "available" else None,
            requires_customer_details=route.state == "available"
            and route.requires_customer_details,
            language=config.language,
            show_site_name=config.advanced.show_site_name,
        )

    async def visible_packages(self, *, tenant_id: UUID) -> list[Package]:
        """Active packages minus the ones the live config hides."""
        config, _ = await self.published_config(tenant_id=tenant_id)
        hidden = set(config.packages.hidden_package_ids)
        return [p for p in await self._active_packages(tenant_id) if p.id not in hidden]
