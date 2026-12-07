from fastapi import APIRouter

from app.api.v1.access_points import router as access_points_router
from app.api.v1.admin_diagnostics import router as admin_diagnostics_router
from app.api.v1.admin_tenants import router as admin_tenants_router
from app.api.v1.admin_withdrawals import router as admin_withdrawals_router
from app.api.v1.ai import public_router as ai_public_router
from app.api.v1.ai import router as ai_router
from app.api.v1.audit import router as audit_router
from app.api.v1.auth import router as auth_router
from app.api.v1.captive_studio import router as captive_studio_router
from app.api.v1.collections import router as collections_router
from app.api.v1.customers import router as customers_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.internal_collections import router as internal_collections_router
from app.api.v1.internal_diagnostics import router as internal_diagnostics_router
from app.api.v1.internal_disbursements import router as internal_disbursements_router
from app.api.v1.internal_platform_sms import router as internal_platform_sms_router
from app.api.v1.internal_platform_subscriptions import (
    router as internal_platform_subscriptions_router,
)
from app.api.v1.locations import router as locations_router
from app.api.v1.onboarding import router as onboarding_router
from app.api.v1.packages import router as packages_router
from app.api.v1.payment_gateways import (
    provider_webhook_router as provider_gateway_webhook_router,
)
from app.api.v1.payment_gateways import router as payment_gateways_router
from app.api.v1.payment_gateways import webhook_router as gateway_webhook_router
from app.api.v1.payments import router as payments_router
from app.api.v1.payouts import router as payouts_router
from app.api.v1.platform_sms import router as platform_sms_router
from app.api.v1.platform_sms import webhook_router as platform_sms_webhook_router
from app.api.v1.platform_subscription import admin_router as platform_subscription_admin_router
from app.api.v1.platform_subscription import router as platform_subscription_router
from app.api.v1.pppoe import internal_router as pppoe_internal_router
from app.api.v1.pppoe import router as pppoe_router
from app.api.v1.public import router as public_router
from app.api.v1.reports import router as reports_router
from app.api.v1.routers_module import router as network_routers_router
from app.api.v1.sessions import router as sessions_router
from app.api.v1.sms import router as sms_router
from app.api.v1.sms_gateways import admin_router as sms_admin_router
from app.api.v1.sms_gateways import router as sms_gateways_router
from app.api.v1.sms_gateways import webhook_router as sms_webhook_router
from app.api.v1.subscriptions import router as subscriptions_router
from app.api.v1.super_admin import router as super_admin_router
from app.api.v1.system import router as system_router
from app.api.v1.tenant import router as tenant_router
from app.api.v1.tenants import router as tenants_router
from app.api.v1.vouchers import router as vouchers_router
from app.api.v1.wallet import router as wallet_router
from app.api.v1.webhooks import router as webhooks_router
from app.api.v1.workspace import router as workspace_router

api_router = APIRouter()

# --- Production core modules (Router -> Service -> Repository -> DB) -------
api_router.include_router(system_router, prefix="/system", tags=["system"])
api_router.include_router(auth_router, prefix="/auth", tags=["auth"])
api_router.include_router(tenants_router, prefix="/tenants", tags=["tenants"])
api_router.include_router(customers_router, prefix="/customers", tags=["customers"])
api_router.include_router(dashboard_router, prefix="/dashboard", tags=["dashboard"])
api_router.include_router(locations_router, prefix="/locations", tags=["locations"])
api_router.include_router(network_routers_router, prefix="/routers", tags=["routers"])
api_router.include_router(access_points_router, prefix="/access-points", tags=["access-points"])
api_router.include_router(packages_router, prefix="/packages", tags=["packages"])
api_router.include_router(subscriptions_router, prefix="/subscriptions", tags=["subscriptions"])
api_router.include_router(sessions_router, prefix="/sessions", tags=["sessions"])
api_router.include_router(pppoe_router, prefix="/pppoe", tags=["pppoe"])
api_router.include_router(vouchers_router, prefix="/vouchers", tags=["vouchers"])
api_router.include_router(payments_router, prefix="/payments", tags=["payments"])
api_router.include_router(collections_router, prefix="/collections", tags=["collections"])
api_router.include_router(wallet_router, prefix="/wallet", tags=["wallet"])
api_router.include_router(payouts_router, prefix="/payouts", tags=["payouts"])
api_router.include_router(
    payment_gateways_router, prefix="/payment-gateways", tags=["payment-gateways"]
)
api_router.include_router(reports_router, prefix="/reports", tags=["reports"])
api_router.include_router(sms_gateways_router, prefix="/sms/gateways", tags=["sms"])
api_router.include_router(sms_router, prefix="/sms", tags=["sms"])
api_router.include_router(sms_webhook_router, prefix="/webhooks/sms", tags=["webhooks"])
api_router.include_router(sms_admin_router, prefix="/super-admin/sms", tags=["super-admin"])
api_router.include_router(
    platform_sms_router, prefix="/super-admin/platform-sms", tags=["super-admin"]
)
api_router.include_router(platform_sms_webhook_router, prefix="/webhooks/sms", tags=["webhooks"])
api_router.include_router(
    captive_studio_router, prefix="/captive-portal/studio", tags=["captive-portal-studio"]
)
api_router.include_router(audit_router, prefix="/audit", tags=["audit"])
api_router.include_router(
    platform_subscription_router, prefix="/platform-subscription", tags=["platform-subscription"]
)
api_router.include_router(
    platform_subscription_admin_router,
    prefix="/super-admin/platform-subscriptions",
    tags=["super-admin"],
)
api_router.include_router(workspace_router, prefix="/workspace", tags=["workspace"])
api_router.include_router(ai_router, prefix="/ai", tags=["ai"])
api_router.include_router(ai_public_router, prefix="/public/ai", tags=["ai-public"])

# --- Client signup + business onboarding (unauthenticated) and the Super
# Admin approval workflow that follows it (SUPER_ADMIN-only) -----------
api_router.include_router(onboarding_router, prefix="/onboarding", tags=["onboarding"])
api_router.include_router(admin_tenants_router, prefix="/admin/tenants", tags=["admin-tenants"])
api_router.include_router(
    admin_withdrawals_router, prefix="/admin/withdrawals", tags=["admin-withdrawals"]
)
api_router.include_router(
    admin_diagnostics_router, prefix="/admin/diagnostics", tags=["admin-diagnostics"]
)

# --- Inbound payment-provider callbacks (no Supabase auth — see
# app/api/v1/webhooks.py for how authenticity is established instead) ----
api_router.include_router(webhooks_router, prefix="/webhooks", tags=["webhooks"])
# Tenant-owned gateway callbacks — authenticated by adapter signature checks.
api_router.include_router(gateway_webhook_router, prefix="/webhooks/gateways", tags=["webhooks"])
api_router.include_router(
    provider_gateway_webhook_router, prefix="/webhooks/payment-gateways", tags=["webhooks"]
)

# --- Internal service-to-service only (Celery worker -> web), HMAC-authenticated
# — never a tenant or Super Admin JWT. See app/core/internal_auth.py. ----
api_router.include_router(internal_disbursements_router, prefix="/internal", tags=["internal"])
api_router.include_router(internal_collections_router, prefix="/internal", tags=["internal"])
api_router.include_router(internal_platform_sms_router, prefix="/internal", tags=["internal"])
api_router.include_router(
    internal_platform_subscriptions_router, prefix="/internal", tags=["internal"]
)
api_router.include_router(internal_diagnostics_router, prefix="/internal", tags=["internal"])
api_router.include_router(pppoe_internal_router, prefix="/internal", tags=["internal"])

# --- Earlier-phase surfaces, kept for the dashboard shell's existing calls --
# (generic not_configured placeholders for resources not yet listed above;
# see app/api/v1/tenant.py and super_admin.py docstrings)
api_router.include_router(tenant_router, prefix="/tenant", tags=["tenant-legacy"])
api_router.include_router(super_admin_router, prefix="/super-admin", tags=["super-admin"])
api_router.include_router(public_router, prefix="/public", tags=["public"])
