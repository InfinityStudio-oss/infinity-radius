"use client";

import { useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { BookOpen, CheckCircle2, ExternalLink, FlaskConical, Hourglass, Plug, Search, Webhook } from "lucide-react";
import { cn } from "@infinity-radius/ui";
import { isConnectable, type ProviderDef, type TenantGateway } from "@/lib/payment-gateways";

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

export type CatalogFilter = "all" | "available" | "connected" | "coming_soon";
const FILTERS: CatalogFilter[] = ["all", "available", "connected", "coming_soon"];

export function ProviderMonogram({ provider, size = "md" }: { provider: Pick<ProviderDef, "monogram" | "name">; size?: "sm" | "md" }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "bg-primary/10 text-primary flex shrink-0 items-center justify-center rounded-xl font-bold tracking-tight",
        size === "md" ? "h-10 w-10 text-sm" : "h-8 w-8 text-xs",
      )}
    >
      {provider.monogram || provider.name.slice(0, 2).toUpperCase()}
    </span>
  );
}

export function AvailabilityBadge({ availability }: { availability: ProviderDef["availability"] }) {
  const t = useTranslations("gateways.catalog");
  const style =
    availability === "available"
      ? "bg-success/10 text-success"
      : availability === "beta"
        ? "bg-warning/10 text-warning"
        : "bg-surface-container-high text-on-surface-variant";
  const Icon = availability === "available" ? CheckCircle2 : availability === "beta" ? FlaskConical : Hourglass;
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold", style)}>
      <Icon size={12} aria-hidden="true" />
      {t(`availability.${availability}`)}
    </span>
  );
}

interface ProviderCatalogProps {
  providers: ProviderDef[];
  gateways: TenantGateway[];
  canManage: boolean;
  storageAvailable: boolean;
  onConnect: (provider: ProviderDef) => void;
}

/**
 * The closed provider catalog from GET /payment-gateways/providers — no
 * provider is invented client-side. Search matches name and description;
 * "Available" means connectable (available or beta).
 */
export function ProviderCatalog({ providers, gateways, canManage, storageAvailable, onConnect }: ProviderCatalogProps) {
  const t = useTranslations("gateways.catalog");
  const tc = useTranslations("gateways.card.capabilities");
  const text = useProviderText();
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<CatalogFilter>("all");
  const connected = useMemo(() => new Set(gateways.map((g) => g.provider)), [gateways]);

  const visible = providers.filter((p) => {
    const q = query.trim().toLowerCase();
    if (q && !`${p.name} ${text(p).description}`.toLowerCase().includes(q)) return false;
    if (filter === "available") return isConnectable(p);
    if (filter === "connected") return connected.has(p.key);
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
        <ul className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3" aria-label={t("listLabel")}>
          {visible.map((provider) => {
            const isConnected = connected.has(provider.key);
            const connectable = isConnectable(provider);
            return (
              <li
                key={provider.key}
                className="bg-surface-container-low border-outline-variant/60 flex flex-col rounded-2xl border p-4"
                aria-label={provider.name}
              >
                <div className="flex items-start gap-3">
                  <ProviderMonogram provider={provider} />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-on-surface font-semibold">{provider.name}</h3>
                      <AvailabilityBadge availability={provider.availability} />
                      {isConnected && (
                        <span className="text-primary inline-flex items-center gap-1 text-[11px] font-semibold">
                          <Plug size={12} aria-hidden="true" /> {t("connectedTag")}
                        </span>
                      )}
                    </div>
                    <p className="text-on-surface-variant mt-1 text-xs">
                      {provider.countries.join(", ")} · {provider.currencies.join(", ")}
                      {provider.environments.length > 0 && (
                        <>
                          {" · "}
                          {provider.environments.map((e) => t(`env.${e}`)).join(" / ")}
                        </>
                      )}
                    </p>
                  </div>
                </div>

                <p className="text-on-surface-variant mt-3 text-sm leading-relaxed">{text(provider).description}</p>

                {provider.capabilities.length > 0 && (
                  <ul className="mt-3 flex flex-wrap gap-1.5" aria-label={t("capabilitiesLabel")}>
                    {provider.capabilities.map((c) => (
                      <li key={c} className="bg-surface-container-high text-on-surface-variant rounded-full px-2 py-0.5 text-[11px]">
                        {tc.has(c) ? tc(c) : c}
                      </li>
                    ))}
                  </ul>
                )}

                {connectable && (
                  <p className="text-on-surface-variant mt-2 flex items-center gap-1.5 text-xs">
                    <Webhook size={13} aria-hidden="true" /> {t(`webhook.${provider.webhook_support}`)}
                  </p>
                )}

                {text(provider).note && (
                  <p className="bg-surface-container text-on-surface-variant mt-3 rounded-lg px-3 py-2 text-xs leading-relaxed">
                    {text(provider).note}
                  </p>
                )}

                <div className="mt-auto flex flex-wrap items-center gap-3 pt-4">
                  {connectable && canManage && !isConnected && (
                    <button
                      type="button"
                      disabled={!storageAvailable}
                      onClick={() => onConnect(provider)}
                      className="bg-primary text-on-primary focus-visible:ring-primary inline-flex h-9 items-center gap-1.5 rounded-lg px-3 text-sm font-semibold outline-none focus-visible:ring-2 focus-visible:ring-offset-2 disabled:opacity-50"
                    >
                      <Plug size={14} aria-hidden="true" /> {t("connect")}
                    </button>
                  )}
                  {provider.documentation_url && (
                    <a
                      href={provider.documentation_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-primary inline-flex items-center gap-1 text-xs font-semibold hover:underline"
                    >
                      <BookOpen size={13} aria-hidden="true" /> {t("docs")}
                      <ExternalLink size={11} aria-hidden="true" />
                    </a>
                  )}
                  {provider.website && (
                    <a
                      href={provider.website}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-on-surface-variant hover:text-on-surface inline-flex items-center gap-1 text-xs font-semibold"
                    >
                      {t("website")}
                      <ExternalLink size={11} aria-hidden="true" />
                    </a>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
