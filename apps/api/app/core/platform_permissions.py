"""Explicit Platform Admin permissions for Infinity Billing's own
subscription business.

Unlike tenant RBAC (role groups in app.core.roles), these are checked
against the seeded `role_permissions` catalog in the database, so a narrower
platform staff role can later be granted, say, view-only access by data
alone. Today all six are granted to SUPER_ADMIN (migration e2a4c6e8f0b1).

A user with a tenant is never a platform user, whatever the catalog says.
"""

from collections.abc import Awaitable, Callable
from enum import StrEnum

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, get_current_user
from app.db.session import get_db
from app.models.tenancy import Permission, ProfileRole, RolePermission


class PlatformPermission(StrEnum):
    SUBSCRIPTIONS_VIEW = "platform_subscriptions.view"
    SUBSCRIPTIONS_MANAGE = "platform_subscriptions.manage"
    SUBSCRIPTIONS_OVERRIDE = "platform_subscriptions.override"
    PLANS_VIEW = "platform_plans.view"
    PLANS_MANAGE = "platform_plans.manage"
    PAYMENTS_VIEW = "platform_subscription_payments.view"


async def platform_permissions_of(db: AsyncSession, user: AuthenticatedUser) -> frozenset[str]:
    if user.tenant_id is not None:
        return frozenset()
    codes = (
        await db.execute(
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .join(ProfileRole, ProfileRole.role_id == RolePermission.role_id)
            .where(
                ProfileRole.profile_id == user.id,
                ProfileRole.tenant_id.is_(None),
                Permission.code.in_([p.value for p in PlatformPermission]),
            )
        )
    ).scalars()
    return frozenset(codes)


def require_platform_permission(
    permission: PlatformPermission,
) -> Callable[..., Awaitable[AuthenticatedUser]]:
    async def _check(
        user: AuthenticatedUser = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> AuthenticatedUser:
        if permission.value not in await platform_permissions_of(db, user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions"
            )
        return user

    return _check
