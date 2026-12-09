import type { ReactNode } from "react";
import {
  Crown,
  Activity,
  BarChart3,
  Banknote,
  BookOpenCheck,
  Building2,
  Cable,
  CreditCard,
  FileSpreadsheet,
  HandCoins,
  HeartPulse,
  History,
  Layers,
  LayoutDashboard,
  MessageSquare,
  MonitorSmartphone,
  Network,
  LifeBuoy,
  Package,
  Radio,
  RadioTower,
  Receipt,
  Router,
  Scale,
  ScrollText,
  Send,
  ServerCog,
  Settings,
  Stethoscope,
  Ticket,
  UserCog,
  UserRoundCheck,
  UsersRound,
  BellRing,
  Wallet,
  Wifi,
  WifiCog,
} from "lucide-react";

/**
 * Role groups mirroring apps/api/app/core/roles.py. Used ONLY to hide UI a
 * role can't use — the API enforces every one of these independently.
 */
export const STAFF = ["TENANT_OWNER", "TENANT_ADMIN", "ACCOUNTANT", "NETWORK_TECHNICIAN", "CUSTOMER_CARE", "CASHIER"];
export const FRONTLINE = ["TENANT_OWNER", "TENANT_ADMIN", "CUSTOMER_CARE", "CASHIER"];
export const FINANCE = ["TENANT_OWNER", "TENANT_ADMIN", "ACCOUNTANT"];
export const MANAGEMENT = ["TENANT_OWNER", "TENANT_ADMIN"];
export const NETWORK = ["TENANT_OWNER", "TENANT_ADMIN", "NETWORK_TECHNICIAN"];

export interface NavItem {
  /** Key under nav.items.* */
  key: string;
  href: string;
  icon: ReactNode;
  exact?: boolean;
  roles?: readonly string[];
}

export interface NavSection {
  /** Key under nav.sections.* */
  key: string;
  items: NavItem[];
}

export function canSee(item: { roles?: readonly string[] }, roles: readonly string[] | null): boolean {
  if (!item.roles || roles === null) return true;
  return item.roles.some((role) => roles.includes(role));
}

export const TENANT_NAV: NavSection[] = [
  {
    key: "overview",
    items: [{ key: "dashboard", href: "/dashboard", icon: <LayoutDashboard />, exact: true }],
  },
  {
    key: "customers",
    items: [
      { key: "customers", href: "/dashboard/customers", icon: <UsersRound /> },
      { key: "activeUsers", href: "/dashboard/online-users", icon: <UserRoundCheck /> },
      { key: "subscriptions", href: "/dashboard/billing/subscriptions", icon: <Activity /> },
    ],
  },
  {
    key: "billing",
    items: [
      { key: "packages", href: "/dashboard/billing/packages", icon: <Package /> },
      { key: "vouchers", href: "/dashboard/billing/vouchers", icon: <Ticket /> },
      { key: "payments", href: "/dashboard/finance/payments", icon: <Receipt />, roles: FRONTLINE },
      { key: "collections", href: "/dashboard/finance/collections", icon: <HandCoins />, roles: FRONTLINE },
      { key: "wallet", href: "/dashboard/finance/wallet", icon: <Wallet />, roles: FINANCE },
      { key: "withdrawals", href: "/dashboard/finance/payouts", icon: <Banknote />, roles: FINANCE },
    ],
  },
  // Network & Access: overview, then devices, access services, the
  // customer-facing portal and diagnostics — one existing page per item.
  {
    key: "network",
    items: [{ key: "networkOverview", href: "/dashboard/network", icon: <Network />, exact: true }],
  },
  {
    key: "devices",
    items: [
      { key: "routers", href: "/dashboard/network/routers", icon: <Router /> },
      { key: "accessPoints", href: "/dashboard/network/access-points", icon: <Wifi /> },
      { key: "tpLink", href: "/dashboard/network/tp-link", icon: <RadioTower /> },
    ],
  },
  {
    key: "accessServices",
    items: [
      { key: "hotspotSites", href: "/dashboard/network/hotspot-sites", icon: <Radio /> },
      { key: "pppoeUsers", href: "/dashboard/network/pppoe", icon: <Cable />, roles: [...NETWORK, "CUSTOMER_CARE"] },
      { key: "radiusUsers", href: "/dashboard/network/radius-users", icon: <WifiCog /> },
      { key: "liveSessions", href: "/dashboard/network/sessions", icon: <Activity /> },
    ],
  },
  {
    key: "experience",
    items: [
      {
        key: "captivePortal",
        href: "/dashboard/experience/captive-portal",
        icon: <MonitorSmartphone />,
        roles: [...MANAGEMENT, "NETWORK_TECHNICIAN"],
      },
    ],
  },
  {
    key: "networkDiagnostics",
    items: [{ key: "networkHealth", href: "/dashboard/network/diagnostics", icon: <Stethoscope /> }],
  },
  {
    key: "communications",
    items: [
      { key: "sms", href: "/dashboard/communications/sms", icon: <MessageSquare />, roles: [...MANAGEMENT, "CUSTOMER_CARE"] },
    ],
  },
  {
    key: "insights",
    items: [{ key: "reports", href: "/dashboard/management/reports", icon: <BarChart3 />, roles: FINANCE }],
  },
  {
    key: "paymentInfrastructure",
    items: [
      { key: "paymentGateways", href: "/dashboard/payments/gateways", icon: <CreditCard />, roles: FINANCE },
      { key: "settlements", href: "/dashboard/finance/settlement-logs", icon: <FileSpreadsheet />, roles: FINANCE },
      { key: "ledger", href: "/dashboard/finance/ledger", icon: <BookOpenCheck />, roles: FINANCE },
      { key: "reconciliation", href: "/dashboard/finance/reconciliation", icon: <Scale />, roles: FINANCE },
    ],
  },
  {
    key: "system",
    items: [
      { key: "team", href: "/dashboard/management/staff", icon: <UserCog />, roles: MANAGEMENT },
      { key: "platformSubscription", href: "/dashboard/account/subscription", icon: <Crown />, roles: MANAGEMENT },
      { key: "settings", href: "/dashboard/management/settings", icon: <Settings /> },
      { key: "help", href: "/dashboard/management/support", icon: <LifeBuoy /> },
    ],
  },
];

export const ADMIN_NAV: NavSection[] = [
  {
    key: "platform",
    items: [
      { key: "dashboard", href: "/super-admin", icon: <LayoutDashboard />, exact: true },
      { key: "tenants", href: "/super-admin/tenants", icon: <Building2 /> },
    ],
  },
  {
    key: "platformSubscriptions",
    items: [
      { key: "subscriptionsOverview", href: "/super-admin/subscriptions", icon: <Crown />, exact: true },
      { key: "subscriptionPayments", href: "/super-admin/subscriptions/payments", icon: <Receipt /> },
      { key: "subscriptionPlans", href: "/super-admin/subscriptions/plans", icon: <Layers /> },
      { key: "subscriptionRevenue", href: "/super-admin/reports/subscription-revenue", icon: <BarChart3 /> },
    ],
  },
  {
    key: "networkInfrastructure",
    items: [
      { key: "hotspotSites", href: "/super-admin/network/hotspot-sites", icon: <Radio /> },
      { key: "routers", href: "/super-admin/network/routers", icon: <Router /> },
      { key: "radius", href: "/super-admin/network/radius", icon: <RadioTower /> },
      { key: "networkAgents", href: "/super-admin/network/agents", icon: <ServerCog /> },
      { key: "systemLogs", href: "/super-admin/network/system-logs", icon: <ScrollText /> },
    ],
  },
  {
    key: "financial",
    items: [
      { key: "payments", href: "/super-admin/financial/collections", icon: <HandCoins /> },
      { key: "wallets", href: "/super-admin/financial/wallets", icon: <Wallet /> },
      { key: "disbursements", href: "/super-admin/financial/disbursements", icon: <Send /> },
      { key: "reconciliation", href: "/super-admin/financial/reconciliation", icon: <Scale /> },
      { key: "paymentInfrastructure", href: "/super-admin/financial/payment-infrastructure", icon: <CreditCard /> },
    ],
  },
  {
    key: "operations",
    items: [
      { key: "support", href: "/super-admin/operations/support", icon: <LifeBuoy /> },
      { key: "auditLogs", href: "/super-admin/operations/audit-logs", icon: <History /> },
      { key: "smsProviders", href: "/super-admin/operations/sms", icon: <MessageSquare /> },
      { key: "platformSms", href: "/super-admin/operations/platform-sms", icon: <BellRing /> },
      { key: "systemHealth", href: "/super-admin/operations/system-health", icon: <HeartPulse /> },
      { key: "settings", href: "/super-admin/operations/settings", icon: <Settings /> },
    ],
  },
];
