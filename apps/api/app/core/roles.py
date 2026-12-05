"""RBAC role codes. Mirrors the immutable rows seeded into `public.roles`
by the initial migration — this module is the single source of truth for
role code strings used in Python; the seed migration must stay in sync.
"""

from enum import StrEnum


class Role(StrEnum):
    SUPER_ADMIN = "SUPER_ADMIN"
    TENANT_OWNER = "TENANT_OWNER"
    TENANT_ADMIN = "TENANT_ADMIN"
    ACCOUNTANT = "ACCOUNTANT"
    NETWORK_TECHNICIAN = "NETWORK_TECHNICIAN"
    CUSTOMER_CARE = "CUSTOMER_CARE"
    CASHIER = "CASHIER"
    # Prepared for the customer-portal auth phase; not yet reachable via
    # Supabase Auth login (customers are not FastAPI/dashboard users today).
    CUSTOMER = "CUSTOMER"


# Every staff role that operates within a single tenant's dashboard —
# i.e. every role except the platform-wide SUPER_ADMIN and the
# not-yet-authenticated CUSTOMER.
TENANT_STAFF_ROLES = (
    Role.TENANT_OWNER,
    Role.TENANT_ADMIN,
    Role.ACCOUNTANT,
    Role.NETWORK_TECHNICIAN,
    Role.CUSTOMER_CARE,
    Role.CASHIER,
)

# Role groups mirroring the ROLE_PERMISSIONS seeded by the rbac_seed_data
# migration — used to build per-endpoint RBAC dependencies without
# re-deriving the same tuples in every router module.
MANAGEMENT_ROLES = (Role.TENANT_OWNER, Role.TENANT_ADMIN)
FINANCE_ROLES = (Role.TENANT_OWNER, Role.TENANT_ADMIN, Role.ACCOUNTANT)
FRONTLINE_ROLES = (Role.TENANT_OWNER, Role.TENANT_ADMIN, Role.CUSTOMER_CARE, Role.CASHIER)
NETWORK_ROLES = (Role.TENANT_OWNER, Role.TENANT_ADMIN, Role.NETWORK_TECHNICIAN)

# Payment gateways (app/api/v1/payment_gateways.py). Conceptual permissions
# map onto the existing role groups rather than a parallel permission system:
#   gateway.view                                   -> GATEWAY_VIEW_ROLES
#   gateway.configure / rotate_credentials /
#   disconnect / set_default                       -> GATEWAY_MANAGE_ROLES
# Only the tenant owner and admins may touch credentials or routing; an
# accountant can see which gateways exist (never their secrets).
GATEWAY_VIEW_ROLES = FINANCE_ROLES
GATEWAY_MANAGE_ROLES = MANAGEMENT_ROLES

# SMS (app/api/v1/sms.py, sms_gateways.py). Same approach:
#   sms.view              -> SMS_VIEW_ROLES   (overview, templates, delivery log)
#   sms.configure         -> SMS_CONFIGURE_ROLES (connect/replace/disable/
#                            disconnect a provider, set default, settings)
#   sms.send              -> SMS_SEND_ROLES   (manual notices, test SMS)
#   sms.templates.manage  -> SMS_TEMPLATE_ROLES
# Provider credentials are write-only for everyone, owners included.
SMS_VIEW_ROLES = (*MANAGEMENT_ROLES, Role.CUSTOMER_CARE)
SMS_CONFIGURE_ROLES = MANAGEMENT_ROLES
SMS_SEND_ROLES = MANAGEMENT_ROLES
SMS_TEMPLATE_ROLES = MANAGEMENT_ROLES

# PPPoE (app/api/v1/pppoe.py):
#   pppoe.view                     -> PPPOE_VIEW_ROLES
#   pppoe.create / pppoe.update    -> PPPOE_MANAGE_ROLES
#   pppoe.suspend                  -> PPPOE_MANAGE_ROLES
#   pppoe.disconnect               -> PPPOE_MANAGE_ROLES
#   pppoe.reset_password           -> PPPOE_MANAGE_ROLES
# Customer care can look a subscriber up (never the password); network
# technicians operate accounts alongside owners/admins.
PPPOE_VIEW_ROLES = (*NETWORK_ROLES, Role.CUSTOMER_CARE)
PPPOE_MANAGE_ROLES = NETWORK_ROLES
