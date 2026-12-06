"use client";

import { useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { CheckCircle2, ChevronRight, FlaskConical, Hourglass, Plug, Search } from "lucide-react";
import { cn } from "@infinity-radius/ui";
import { isConnectable, type ProviderDef, type TenantGateway } from "@/lib/payment-gateways";
import { ProviderLogo } from "./provider-logo";

/** Localized description/note for a catalog provider, falling back to the
 * API's English text for any provider without a translation. */
export function useProviderText() {
  const t = useTranslations("gateways.catalog.providers");
  return (provider: Pick<ProviderDef, "key" | "description" | "status_note">) => ({
    description: t.has(`${provider.key}.description`) ? t(`${provider.key}.description`) : provider.description,
    note: provider.status_note
      ? t.has(`${provider.key}.note`)
        ? t(`${provider.key}.note`)
        : provider.status_note
      : null,
  });
}

export type CatalogFilter = "all" | "available" | "connected" | "beta" | "coming_soon";
const FILTERS: CatalogFilter[] = ["all", "available", "connected", "beta", "coming_soon"];

export function AvailabilityBadge({ availability }: { availability: ProviderDef["availability"] | "connected" }) {
  const t = useTranslations("gateways.catalog");
  if (availability === "connected") {
    return (
      <span className="bg-primary/10 text-primary inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold">
        <Plug size={12} aria-hidden="true" />
        {t("connectedTag")}
      </span>
    );
  }
  const style =
    availability === "available"
      ? "bg-success/10 text-success"
      : availability === "beta"
        ? "bg-warning/10 text-warning"
        : "bg-surface-container-high text-on-surface-variant";
  const Icon = availability === "available" ? CheckCircle2 : availability === "beta" ? FlaskConical : Hourglass;
  return (
    <span className={cn("inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold", style)}>
      <Icon size={12} aria-hidden="true" />
      {t(`availability.${availability}`)}
    </span>
  );
}

export const MAX_CARD_CHIPS = 3;

/** "TZ · TZS · Sandbox / Production" — one compact line. */
export function useProviderMeta() {
  const t = useTranslations("gateways.catalog");
  return (provider: Pick<ProviderDef, "countries" | "currencies" | "environments">) =>
    [
      provider.countries.join(", "),
      provider.currencies.join(", "),
      provider.environments.map((e) => (t.has(`env.${e}`) ? t(`env.${e}`) : e)).join(" / "),
    ]
      .filter(Boolean)
      .join(" · ");
}

interface ProviderCatalogProps {
  providers: ProviderDef[];
  gateways: TenantGateway[];
  canManage: boolean;
  storageAvailable: boolean;
  onConnect: (provider: ProviderDef) => void;
  onManage: (provider: ProviderDef) => void;
  /** A manager clicked a connectable provider while connecting is switched
   * off platform-wide: the page explains why instead of doing nothing. */
  onUnavailable: () => void;
  /** Briefly ring the connectable cards (after "Connect a gateway"). */
  highlight?: boolean;
}

type CardMode = "connect" | "manage" | "view" | "coming_soon" | "unavailable" | "locked";

function cardMode(provider: ProviderDef, connected: boolean, canManage: boolean, storageAvailable: boolean): CardMode {
  if (connected) return canManage ? "manage" : "view";
  if (!isConnectable(provider)) return "coming_soon";
  if (!canManage) return "locked";
  return storageAvailable ? "connect" : "unavailable";
}

/**
 * The closed provider catalog from GET /payment-gateways/providers — no
 * provider is invented client-side. Cards are deliberately small: logo,
 * name, one badge, one meta line and at most three capability chips. The
 * whole card is the control — Connect opens the connect drawer, a
 * connected provider opens Manage, and Coming soon opens nothing. All
 * detail (description, webhooks, docs, website) lives in the drawer.
 */
export function ProviderCatalog({
  providers,
  gateways,
  canManage,
  storageAvailable,
  onConnect,
  onManage,
  onUnavailable,
  highlight = false,
}: ProviderCatalogProps) {
  const t = useTranslations("gateways.catalog");
  const tc = useTranslations("gateways.card.capabilities");
  const text = useProviderText();
  const meta = useProviderMeta();
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<CatalogFilter>("all");
  const connected = useMemo(() => new Set(gateways.map((g) => g.provider)), [gateways]);

  const visible = providers.filter((p) => {
    const q = query.trim().toLowerCase();
    if (q && !`${p.name} ${text(p).description}`.toLowerCase().includes(q)) return false;
    if (filter === "available") return isConnectable(p);
    if (filter === "connected") return connected.has(p.key);
    if (filter === "beta") return p.availability === "beta";
    if (filter === "coming_soon") return p.availability === "coming_soon";
    return true;
  });

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <label className="relative block w-full sm:max-w-xs">
          <span className="sr-only">{t("searchLabel")}</span>
          <Search size={16} className="text-on-surface-variant pointer-events-none absolute left-3 top-1/2 -translate-y-1/2" aria-hidden="true" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("searchPlaceholder")}
            className="border-outline-variant bg-surface text-on-surface focus-visible:ring-primary h-9 w-full rounded-lg border pl-9 pr-3 text-sm outline-none focus-visible:ring-2"
          />
        </label>
        <div role="radiogroup" aria-label={t("filterLabel")} className="flex flex-wrap gap-1.5">
          {FILTERS.map((value) => (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={filter === value}
              onClick={() => setFilter(value)}
              className={cn(
                "focus-visible:ring-primary h-8 rounded-full border px-3 text-xs font-semibold outline-none transition-colors focus-visible:ring-2",
                filter === value
                  ? "border-primary bg-primary/10 text-on-surface"
                  : "border-outline-variant text-on-surface-variant hover:text-on-surface",
              )}
            >
              {t(`filters.${value}`)}
            </button>
          ))}
        </div>
      </div>

      {visible.length === 0 ? (
        <p className="text-on-surface-variant border-outline-variant/60 rounded-2xl border border-dashed p-6 text-center text-sm" role="status">
          {query ? t("noMatch", { query }) : t("emptyFilter")}
        </p>
      ) : (
        <ul className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3" aria-label={t("listLabel")}>
          {visible.map((provider) => {
            const isConnected = connected.has(provider.key);
            const mode = cardMode(provider, isConnected, canManage, storageAvailable);
            const interactive = mode === "connect" || mode === "manage" || mode === "view";
            // Unavailable stays focusable and clickable (to explain why),
            // but is announced and styled as disabled.
            const focusable = interactive || mode === "unavailable";
            const chips = provider.capabilities.slice(0, MAX_CARD_CHIPS);
            const extra = provider.capabilities.length - chips.length;
            const label = {
              connect: t("cardConnect", { name: provider.name }),
              manage: t("cardManage", { name: provider.name }),
              view: t("cardView", { name: provider.name }),
              coming_soon: t("cardComingSoon", { name: provider.name }),
              unavailable: t("cardLocked", { name: provider.name }),
              locked: t("cardLocked", { name: provider.name }),
            }[mode];

            const content = (
              <>
                <span className="flex items-center gap-3">
                  <ProviderLogo provider={provider} />
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center justify-between gap-2">
                      <span className="text-on-surface truncate font-semibold">{provider.name}</span>
                      <AvailabilityBadge availability={isConnected ? "connected" : provider.availability} />
                    </span>
                    <span className="text-on-surface-variant mt-0.5 block truncate text-xs">{meta(provider)}</span>
                  </span>
                </span>
                {chips.length > 0 && (
                  <span className="mt-auto flex flex-wrap items-center gap-1.5 pt-3" aria-hidden="true">
                    {chips.map((c) => (
                      <span key={c} className="bg-surface-container-high text-on-surface-variant rounded-full px-2 py-0.5 text-[11px]">
                        {tc.has(c) ? tc(c) : c}
                      </span>
                    ))}
                    {extra > 0 && (
                      <span className="text-on-surface-variant rounded-full px-1 text-[11px] font-semibold" title={t("moreCapabilitiesLabel", { count: extra })}>
                        {t("moreCapabilities", { count: extra })}
                      </span>
                    )}
                  </span>
                )}
                {interactive && (
                  <ChevronRight
                    size={16}
                    aria-hidden="true"
                    className="text-on-surface-variant absolute bottom-3 right-3 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
                  />
                )}
              </>
            );

            const base =
              "group relative flex h-full min-h-[148px] w-full flex-col rounded-2xl border p-4 text-left compact:min-h-[116px] compact:p-3";
            return (
              <li key={provider.key} aria-label={provider.name} data-mode={mode} className="h-full">
                {focusable ? (
                  <button
                    type="button"
                    aria-label={label}
                    aria-disabled={mode === "unavailable" ? "true" : undefined}
                    onClick={() =>
                      mode === "connect" ? onConnect(provider) : mode === "unavailable" ? onUnavailable() : onManage(provider)
                    }
                    className={cn(
                      base,
                      "focus-visible:ring-primary outline-none transition-[color,background-color,border-color,box-shadow] focus-visible:ring-2 focus-visible:ring-offset-2",
                      mode === "unavailable"
                        ? "bg-surface-container-low/60 border-outline-variant/40 cursor-not-allowed opacity-80"
                        : "bg-surface-container-low border-outline-variant/60 hover:border-primary/50 hover:bg-surface-container cursor-pointer",
                      highlight && mode === "connect" && "border-primary ring-primary/50 ring-2",
                    )}
                  >
                    {content}
                  </button>
                ) : (
                  <div
                    role="group"
                    aria-label={label}
                    aria-disabled="true"
                    className={cn(base, "bg-surface-container-low/60 border-outline-variant/40 cursor-not-allowed opacity-80")}
                  >
                    {content}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
