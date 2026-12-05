"use client";

import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Banknote, HandCoins, Menu, MoreHorizontal, PanelLeftClose, PanelLeftOpen, Receipt, Router, Search, Settings, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@infinity-radius/ui";
import { LanguageSwitch, ThemeToggle } from "@/components/preferences/preference-controls";
import { usePreferences } from "@/components/providers/preferences-provider";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { CommandPalette, type PaletteAction } from "./command-palette";
import { ADMIN_NAV, FINANCE, FRONTLINE, NETWORK, TENANT_NAV, canSee, type NavItem, type NavSection } from "./nav-config";
import { Popover, TOPBAR_ICON_BUTTON } from "./popover";
import { AppLauncher, NotificationsMenu, ProfileMenu, WhatsNewMenu } from "./topbar-menus";
import { AI_PORTAL_ID, InfinityAI } from "@/components/ai/infinity-ai";

type Variant = "tenant" | "admin";

const CONFIG: Record<
  Variant,
  {
    nav: NavSection[];
    home: string;
    settings: string;
    help: string;
    scope: string;
    launcher: string[];
    actions: PaletteAction[];
  }
> = {
  tenant: {
    nav: TENANT_NAV,
    home: "/dashboard",
    settings: "/dashboard/management/settings",
    help: "/dashboard/management/support",
    scope: "tenant-scope",
    launcher: ["customers", "payments", "packages", "vouchers", "routers", "paymentGateways", "withdrawals", "reports", "settings"],
    actions: [
      { id: "collect", labelKey: "collectPayment", icon: <HandCoins size={16} />, href: "/dashboard/finance/collections", roles: FRONTLINE },
      { id: "withdraw", labelKey: "requestWithdrawal", icon: <Banknote size={16} />, href: "/dashboard/finance/payouts", roles: FINANCE },
      { id: "router", labelKey: "addRouter", icon: <Router size={16} />, href: "/dashboard/network/routers/add", roles: NETWORK },
      { id: "payments", labelKey: "viewPayments", icon: <Receipt size={16} />, href: "/dashboard/finance/payments", roles: FRONTLINE },
      { id: "settings", labelKey: "openSettings", icon: <Settings size={16} />, href: "/dashboard/management/settings" },
    ],
  },
  admin: {
    nav: ADMIN_NAV,
    home: "/super-admin",
    settings: "/super-admin/operations/settings",
    help: "/support",
    scope: "super-admin-scope",
    launcher: ["tenants", "paymentInfrastructure", "auditLogs", "reconciliation", "disbursements", "systemHealth"],
    actions: [{ id: "settings", labelKey: "openSettings", icon: <Settings size={16} />, href: "/super-admin/operations/settings" }],
  },
};

function isActive(pathname: string, item: NavItem): boolean {
  if (item.exact) return pathname === item.href;
  return pathname === item.href || pathname.startsWith(`${item.href}/`);
}

function SidebarNav({
  sections,
  roles,
  compact,
  onNavigate,
}: {
  sections: NavSection[];
  roles: readonly string[] | null;
  compact: boolean;
  onNavigate?: () => void;
}) {
  const t = useTranslations("nav");
  const pathname = usePathname() ?? "";
  return (
    <nav aria-label={t("label")} className="flex-1 overflow-y-auto px-2 pb-6">
      {sections.map((section) => {
        const items = section.items.filter((item) => canSee(item, roles));
        if (items.length === 0) return null;
        return (
          <div key={section.key} className="pt-4">
            {compact ? (
              <hr className="border-outline-variant/40 mx-2 mb-2" aria-hidden="true" />
            ) : (
              <p className="text-on-surface-variant/70 px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider">
                {t(`sections.${section.key}`)}
              </p>
            )}
            <ul className="flex flex-col gap-0.5">
              {items.map((item) => {
                const active = isActive(pathname, item);
                const label = t(`items.${item.key}`);
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      onClick={onNavigate}
                      aria-current={active ? "page" : undefined}
                      title={compact ? label : undefined}
                      className={cn(
                        "nav-item flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 [&_svg]:h-[18px] [&_svg]:w-[18px] [&_svg]:shrink-0",
                        compact && "justify-center px-0",
                        active ? "nav-item-active font-semibold" : "text-on-surface-variant hover:text-on-surface",
                      )}
                    >
                      {item.icon}
                      <span className={compact ? "sr-only" : "truncate"}>{label}</span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
    </nav>
  );
}

export function WorkspaceShell({ variant, children }: { variant: Variant; children: ReactNode }) {
  const config = CONFIG[variant];
  const t = useTranslations("topbar");
  const { sidebar, setSidebar } = usePreferences();
  const { state, data } = useCurrentUser();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);

  const me = state === "success" ? data?.data : undefined;
  const roles = me ? me.roles : null;
  const userKey = me?.id ?? null;
  const compact = sidebar === "compact";
  const launcherModules = config.launcher
    .map((key) => config.nav.flatMap((s) => s.items).find((item) => item.key === key))
    .filter((item): item is NavItem => Boolean(item));

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  // The workspace is branded with the ISP / reseller's own business name,
  // never the platform's; Super Admin sees its role instead.
  const brandName = variant === "admin" ? t("roles.SUPER_ADMIN") : (me?.tenant_name ?? null);
  const brand = (
    <div className={cn("flex h-16 min-w-0 shrink-0 items-center px-4", compact && "lg:justify-center lg:px-0")}>
      <Link
        href={config.home}
        title={brandName ?? undefined}
        className="flex min-w-0 items-center gap-2.5 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
      >
        <span
          aria-hidden="true"
          className="bg-primary text-on-primary flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-sm font-bold"
        >
          {brandName ? initials(brandName) : ""}
        </span>
        {brandName ? (
          <span className={cn("text-on-surface truncate text-base font-semibold", compact && "lg:sr-only")}>{brandName}</span>
        ) : (
          <span aria-hidden="true" className={cn("bg-surface-container-high h-4 w-32 animate-pulse rounded", compact && "lg:hidden")} />
        )}
      </Link>
    </div>
  );

  return (
    <div className={config.scope}>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 bg-black/60 lg:hidden" aria-hidden="true" onClick={() => setMobileOpen(false)} />
      )}

      <aside
        aria-label={variant === "admin" ? t("roles.SUPER_ADMIN") : (me?.tenant_name ?? undefined)}
        className={cn(
          "app-sidebar bg-surface-container-lowest border-outline-variant/40 fixed inset-y-0 left-0 z-50 flex w-72 flex-col border-r transition-[transform,width] duration-200",
          mobileOpen ? "translate-x-0" : "-translate-x-full lg:translate-x-0",
          compact && "lg:w-[76px]",
        )}
      >
        <div className="flex items-center justify-between">
          {brand}
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            aria-label={t("closeMenu")}
            className="text-on-surface-variant mr-3 rounded-lg p-2 lg:hidden"
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>
        <SidebarNav
          sections={config.nav}
          roles={roles}
          compact={compact}
          onNavigate={() => setMobileOpen(false)}
        />
      </aside>

      <div className={cn("tenant-light bg-surface min-h-screen transition-[padding] duration-200", compact ? "lg:pl-[76px]" : "lg:pl-72")}>
        <header className="bg-surface/95 border-outline-variant sticky top-0 z-30 flex h-16 items-center gap-2 border-b px-3 backdrop-blur sm:px-5">
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            aria-label={t("openMenu")}
            className={cn(TOPBAR_ICON_BUTTON, "lg:hidden")}
          >
            <Menu size={20} aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={() => setSidebar(compact ? "expanded" : "compact")}
            aria-label={compact ? t("expandSidebar") : t("collapseSidebar")}
            title={compact ? t("expandSidebar") : t("collapseSidebar")}
            aria-pressed={compact}
            className={cn(TOPBAR_ICON_BUTTON, "hidden lg:inline-flex")}
          >
            {compact ? <PanelLeftOpen size={18} aria-hidden="true" /> : <PanelLeftClose size={18} aria-hidden="true" />}
          </button>

          <button
            type="button"
            onClick={() => setPaletteOpen(true)}
            aria-label={t("openSearch")}
            aria-keyshortcuts="Control+K Meta+K"
            className="border-outline-variant text-on-surface-variant hover:border-outline bg-surface-container-low hidden h-9 w-full max-w-md items-center gap-2 rounded-lg border px-3 text-left text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary md:flex"
          >
            <Search size={16} aria-hidden="true" />
            <span className="flex-1 truncate">{t("searchPlaceholder")}</span>
            <kbd className="border-outline-variant rounded border px-1.5 py-0.5 font-sans text-[10px]">Ctrl K</kbd>
          </button>
          <button
            type="button"
            onClick={() => setPaletteOpen(true)}
            aria-label={t("openSearch")}
            className={cn(TOPBAR_ICON_BUTTON, "md:hidden")}
          >
            <Search size={18} aria-hidden="true" />
          </button>

          <div className="ml-auto flex items-center gap-0.5 sm:gap-1">
            <div className="hidden sm:block">
              <WhatsNewMenu userKey={userKey} />
            </div>
            <div className="hidden md:block">
              <AppLauncher modules={launcherModules} roles={roles} />
            </div>
            <LanguageSwitch className="mx-1 hidden md:inline-flex" />
            <ThemeToggle className="hidden md:inline-flex" />
            <div className="md:hidden">
              <Popover label={t("more")} trigger={<MoreHorizontal size={18} aria-hidden="true" />} panelClassName="w-64">
                {() => (
                  <div className="flex flex-col gap-3 p-3">
                    <div className="flex items-center justify-between">
                      <span className="text-on-surface-variant text-xs">{t("language")}</span>
                      <LanguageSwitch />
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="text-on-surface-variant text-xs">{t("theme")}</span>
                      <ThemeToggle />
                    </div>
                    <div className="flex flex-col">
                      {launcherModules
                        .filter((m) => canSee(m, roles))
                        .map((m) => (
                          <MoreLink key={m.href} item={m} />
                        ))}
                    </div>
                  </div>
                )}
              </Popover>
            </div>
            <InfinityAI enabled={Boolean(me)} helpHref={config.help} />
            {variant === "tenant" && <NotificationsMenu userKey={userKey} enabled={Boolean(me)} />}
            <ProfileMenu
              name={me?.full_name ?? null}
              email={me?.email ?? null}
              roles={roles}
              tenantName={variant === "tenant" ? (me?.tenant_name ?? null) : null}
              settingsHref={config.settings}
              helpHref={config.help}
            />
          </div>
        </header>

        <main className="app-main p-4 sm:p-6 lg:p-8">{children}</main>
        <div id={AI_PORTAL_ID} />
      </div>

      <CommandPalette
        open={paletteOpen}
        onOpenChange={setPaletteOpen}
        sections={config.nav}
        actions={config.actions}
        roles={roles}
        searchEnabled={variant === "tenant"}
      />
    </div>
  );
}

function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  const letters = words.length > 1 ? words[0]![0]! + words[1]![0]! : (words[0] ?? "").slice(0, 2);
  return letters.toUpperCase();
}

function MoreLink({ item }: { item: NavItem }) {
  const t = useTranslations("nav.items");
  return (
    <Link
      href={item.href}
      className="text-on-surface hover:bg-surface-container-high flex items-center gap-2.5 rounded-lg px-2 py-2 text-sm [&_svg]:h-4 [&_svg]:w-4"
    >
      {item.icon}
      {t(item.key)}
    </Link>
  );
}
