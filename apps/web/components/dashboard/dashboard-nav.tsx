import {
  Activity,
  BarChart3,
  Banknote,
  BookOpenCheck,
  CreditCard,
  FileSpreadsheet,
  HandCoins,
  LayoutDashboard,
  LifeBuoy,
  Package,
  Radio,
  Receipt,
  Router,
  Scale,
  Settings,
  Stethoscope,
  Ticket,
  UserCog,
  UserRoundCheck,
  UsersRound,
  Wallet,
  Wifi,
} from "lucide-react";
import type { ReactNode } from "react";
import type { SidebarNavItem, SidebarNavSection } from "@infinity-radius/ui";

export const DASHBOARD_TOP_ITEMS: SidebarNavItem[] = [];

export const ROUTERS_HREF = "/dashboard/network/routers";
export const PAYMENT_GATEWAYS_HREF = "/dashboard/payments/gateways";

/**
 * Tenant console navigation, grouped the way an ISP operator works.
 * Every href is a real route in this app — modules with no backend yet
 * (leads, invoices, expenses, equipment, network map, incidents, outages)
 * are deliberately absent rather than linked to empty shells.
 */
export const DASHBOARD_SECTIONS: SidebarNavSection[] = [
  {
    title: "Overview",
    items: [{ label: "Dashboard", href: "/dashboard", icon: <LayoutDashboard />, exact: true }],
  },
  {
    title: "Customers",
    items: [
      { label: "Customers", href: "/dashboard/customers", icon: <UsersRound /> },
      { label: "Active Users", href: "/dashboard/online-users", icon: <UserRoundCheck /> },
      { label: "Subscriptions", href: "/dashboard/billing/subscriptions", icon: <Activity /> },
    ],
  },
  {
    title: "Billing",
    items: [
      { label: "Packages", href: "/dashboard/billing/packages", icon: <Package /> },
      { label: "Vouchers", href: "/dashboard/billing/vouchers", icon: <Ticket /> },
      { label: "Payments", href: "/dashboard/finance/payments", icon: <Receipt /> },
      { label: "Collections", href: "/dashboard/finance/collections", icon: <HandCoins /> },
      { label: "Wallet", href: "/dashboard/finance/wallet", icon: <Wallet /> },
      { label: "Withdrawals", href: "/dashboard/finance/payouts", icon: <Banknote /> },
    ],
  },
  {
    title: "Network",
    items: [
      { label: "MikroTik Routers", href: ROUTERS_HREF, icon: <Router /> },
      { label: "Hotspot Sites", href: "/dashboard/network/hotspot-sites", icon: <Radio /> },
      { label: "RADIUS Users", href: "/dashboard/network/radius-users", icon: <Wifi /> },
      { label: "Sessions", href: "/dashboard/network/sessions", icon: <Activity /> },
      { label: "Diagnostics", href: "/dashboard/network/diagnostics", icon: <Stethoscope /> },
    ],
  },
  {
    title: "Payment Infrastructure",
    items: [
      { label: "Payment Gateways", href: PAYMENT_GATEWAYS_HREF, icon: <CreditCard /> },
      { label: "Settlements", href: "/dashboard/finance/settlement-logs", icon: <FileSpreadsheet /> },
      { label: "Ledger", href: "/dashboard/finance/ledger", icon: <BookOpenCheck /> },
      { label: "Reconciliation", href: "/dashboard/finance/reconciliation", icon: <Scale /> },
    ],
  },
  {
    title: "System",
    items: [
      { label: "Team & Roles", href: "/dashboard/management/staff", icon: <UserCog /> },
      { label: "Reports", href: "/dashboard/management/reports", icon: <BarChart3 /> },
      { label: "Settings", href: "/dashboard/management/settings", icon: <Settings /> },
      { label: "Help", href: "/dashboard/management/support", icon: <LifeBuoy /> },
    ],
  },
];

/**
 * Same sections, with a real "X/Y Online" badge injected onto the routers
 * item — pass `undefined` (the default, while the count hasn't loaded) to
 * render the plain, badge-less item rather than a placeholder.
 */
export function dashboardSectionsWithRoutersBadge(badge?: ReactNode): SidebarNavSection[] {
  if (!badge) return DASHBOARD_SECTIONS;
  return DASHBOARD_SECTIONS.map((section) => ({
    ...section,
    items: section.items.map((item) => (item.href === ROUTERS_HREF ? { ...item, badge } : item)),
  }));
}
