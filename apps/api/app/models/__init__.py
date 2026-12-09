"""SQLAlchemy models. Importing this package registers every table on
Base.metadata — required by alembic/env.py for autogenerate and by
scripts that need the full schema (e.g. `Base.metadata.create_all`).
"""

from app.models.ai import (
    AIActionProposal,
    AIConversation,
    AIKnowledgeEntry,
    AIMessage,
    AITenantSettings,
    AIUsageEvent,
)
from app.models.audit import AuditLog
from app.models.experience import (
    AccessPoint,
    CaptivePortalConfig,
    CaptivePortalLogo,
    SmsMessage,
    SmsSettings,
    SmsTemplate,
    TenantSmsGateway,
)
from app.models.finance import (
    LedgerEntry,
    PaymentWebhook,
    SettlementLog,
    TenantWallet,
    Transaction,
    Withdrawal,
    WithdrawalDestination,
)
from app.models.network import (
    Customer,
    CustomerDevice,
    Location,
    OfflineVoucher,
    Package,
    PppoeAccount,
    Router,
    Subscription,
    UserSession,
    VoucherBatch,
)
from app.models.onboarding import (
    EmailEvent,
    TenantFeatureFlags,
    TenantSettings,
    TenantVerification,
)
from app.models.payment_gateways import TenantPaymentGateway, TenantPaymentPreference
from app.models.platform_sms import PlatformSmsNotification, PlatformSmsSettings
from app.models.platform_subscription import (
    PlatformSubscription,
    PlatformSubscriptionAdjustment,
    PlatformSubscriptionNotice,
    PlatformSubscriptionPayment,
    PlatformSubscriptionPlan,
    PlatformSubscriptionPlanVersion,
)
from app.models.tenancy import (
    Permission,
    Profile,
    ProfileRole,
    Role,
    RolePermission,
    Tenant,
)

__all__ = [
    "PlatformSmsNotification",
    "PlatformSmsSettings",
    "PlatformSubscription",
    "PlatformSubscriptionAdjustment",
    "PlatformSubscriptionNotice",
    "PlatformSubscriptionPayment",
    "PlatformSubscriptionPlan",
    "PlatformSubscriptionPlanVersion",
    "AccessPoint",
    "CaptivePortalConfig",
    "CaptivePortalLogo",
    "SmsMessage",
    "SmsSettings",
    "SmsTemplate",
    "TenantSmsGateway",
    "AIActionProposal",
    "AIConversation",
    "AIKnowledgeEntry",
    "AIMessage",
    "AITenantSettings",
    "AIUsageEvent",
    "AuditLog",
    "Customer",
    "CustomerDevice",
    "EmailEvent",
    "LedgerEntry",
    "Location",
    "OfflineVoucher",
    "Package",
    "PppoeAccount",
    "PaymentWebhook",
    "Permission",
    "Profile",
    "ProfileRole",
    "Role",
    "RolePermission",
    "Router",
    "SettlementLog",
    "Subscription",
    "Tenant",
    "TenantFeatureFlags",
    "TenantPaymentGateway",
    "TenantPaymentPreference",
    "TenantSettings",
    "TenantVerification",
    "TenantWallet",
    "Transaction",
    "UserSession",
    "VoucherBatch",
    "Withdrawal",
    "WithdrawalDestination",
]

# Registers the global filter that hides platform subscription payments
# from tenant-facing Transaction queries. Imported last: it needs Transaction.
import app.db.platform_billing_scope  # noqa: E402, F401
