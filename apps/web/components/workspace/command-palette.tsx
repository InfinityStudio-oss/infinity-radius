"use client";

import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, Languages, Loader2, Search, SunMoon } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn, formatMoney } from "@infinity-radius/ui";
import { usePreferences } from "@/components/providers/preferences-provider";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { canSee, type NavItem, type NavSection } from "./nav-config";

export interface PaletteAction {
  id: string;
  /** Key under topbar.palette.* */
  labelKey: string;
  icon: ReactNode;
  href?: string;
  roles?: readonly string[];
}

interface SearchHit {
  type: "customer" | "payment" | "voucher" | "router" | "package";
  id: string;
  title: string;
  subtitle: string | null;
  status: string | null;
  amount: string | null;
  currency: string | null;
}

const HIT_HREF: Record<SearchHit["type"], string> = {
  customer: "/dashboard/customers",
  payment: "/dashboard/finance/payments",
  voucher: "/dashboard/billing/vouchers",
  router: "/dashboard/network/routers",
  package: "/dashboard/billing/packages",
};

interface Option {
  id: string;
  group: "actions" | "goTo" | "results";
  label: string;
  detail?: string;
  icon: ReactNode;
  run: () => void;
}

function useDebounced(value: string, delay: number): string {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const handle = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(handle);
  }, [value, delay]);
  return debounced;
}

export function CommandPalette({
  open,
  onOpenChange,
  sections,
  actions,
  roles,
  searchEnabled,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  sections: NavSection[];
  actions: PaletteAction[];
  roles: readonly string[] | null;
  searchEnabled: boolean;
}) {
  const t = useTranslations("topbar");
  const tNav = useTranslations("nav.items");
  const tStatus = useTranslations("status");
  const router = useRouter();
  const { locale, setLocale, resolvedTheme, setTheme } = usePreferences();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listId = useId();

  const term = useDebounced(query.trim(), 250);
  const searching = searchEnabled && term.length >= 2;
  const search = useApiQuery<{ data: { hits: SearchHit[] } }>(
    searching ? `/api/v1/workspace/search?q=${encodeURIComponent(term)}` : null,
  );

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  function close() {
    onOpenChange(false);
    setQuery("");
    setActive(0);
  }

  function go(href: string) {
    close();
    router.push(href);
  }

  function statusLabel(hit: SearchHit): string | null {
    if (!hit.status) return null;
    if (hit.type === "payment" && tStatus.has(`collection.${hit.status}`)) return tStatus(`collection.${hit.status}`);
    const key = `generic.${hit.status.toLowerCase()}`;
    return tStatus.has(key) ? tStatus(key) : hit.status;
  }

  const options = useMemo<Option[]>(() => {
    const needle = query.trim().toLowerCase();
    const matches = (label: string) => !needle || label.toLowerCase().includes(needle);

    const actionOptions: Option[] = actions
      .filter((a) => canSee(a, roles))
      .map((a) => ({ id: `action:${a.id}`, group: "actions" as const, label: t(`palette.${a.labelKey}`), icon: a.icon, run: () => a.href && go(a.href) }));
    actionOptions.push(
      {
        id: "action:language",
        group: "actions",
        label: t("palette.switchLanguage"),
        icon: <Languages size={16} />,
        run: () => {
          close();
          setLocale(locale === "en" ? "sw" : "en");
        },
      },
      {
        id: "action:theme",
        group: "actions",
        label: t("palette.toggleTheme"),
        icon: <SunMoon size={16} />,
        run: () => {
          close();
          setTheme(resolvedTheme === "dark" ? "standard" : "dark");
        },
      },
    );

    const navOptions: Option[] = sections
      .flatMap((s) => s.items)
      .filter((item: NavItem) => canSee(item, roles))
      .map((item) => ({ id: `nav:${item.href}`, group: "goTo" as const, label: tNav(item.key), icon: item.icon, run: () => go(item.href) }));

    const hitOptions: Option[] = searching
      ? (search.data?.data.hits ?? []).map((hit) => ({
          id: `hit:${hit.type}:${hit.id}`,
          group: "results" as const,
          label: hit.title,
          detail: [
            t(`searchTypes.${hit.type}`),
            hit.amount ? formatMoney(hit.amount, hit.currency ?? "TZS") : hit.subtitle,
            statusLabel(hit),
          ]
            .filter(Boolean)
            .join(" · "),
          icon: <Search size={16} />,
          run: () => go(HIT_HREF[hit.type]),
        }))
      : [];

    return [...actionOptions.filter((o) => matches(o.label)), ...navOptions.filter((o) => matches(o.label)), ...hitOptions];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, actions, sections, roles, searching, search.data, locale, resolvedTheme]);

  if (!open) return null;

  const safeActive = Math.min(active, Math.max(options.length - 1, 0));
  const activeId = options[safeActive] ? `${listId}-${safeActive}` : undefined;
  const groups: Option["group"][] = ["actions", "goTo", "results"];

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((i) => (options.length ? (i + 1) % options.length : 0));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => (options.length ? (i - 1 + options.length) % options.length : 0));
    } else if (event.key === "Enter") {
      event.preventDefault();
      options[safeActive]?.run();
    } else if (event.key === "Escape") {
      event.preventDefault();
      close();
    }
  }

  let index = -1;
  return (
    <div
      className="fixed inset-0 z-[60] flex items-start justify-center bg-black/50 px-3 pt-[12vh]"
      onMouseDown={(e) => e.target === e.currentTarget && close()}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t("palette.label")}
        className="bg-surface-container-low border-outline-variant w-full max-w-xl overflow-hidden rounded-2xl border shadow-2xl"
      >
        <div className="border-outline-variant flex items-center gap-2 border-b px-4">
          <Search size={18} className="text-on-surface-variant" aria-hidden="true" />
          <input
            ref={inputRef}
            role="combobox"
            aria-expanded="true"
            aria-controls={listId}
            aria-activedescendant={activeId}
            aria-autocomplete="list"
            aria-label={t("palette.placeholder")}
            placeholder={searchEnabled ? t("searchPlaceholder") : t("palette.placeholder")}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActive(0);
            }}
            onKeyDown={onKeyDown}
            className="text-on-surface placeholder:text-on-surface-variant h-12 flex-1 bg-transparent text-sm outline-none"
          />
          {searching && search.state === "loading" && (
            <Loader2 size={16} className="text-on-surface-variant animate-spin" aria-label={t("palette.searching")} />
          )}
          <kbd className="border-outline-variant text-on-surface-variant hidden rounded border px-1.5 py-0.5 text-[10px] sm:inline">Esc</kbd>
        </div>

        <ul id={listId} role="listbox" aria-label={t("palette.label")} className="max-h-[50vh] overflow-y-auto p-2">
          {groups.map((group) => {
            const groupOptions = options.filter((o) => o.group === group);
            if (groupOptions.length === 0) return null;
            return (
              <li key={group} role="presentation">
                <p className="text-on-surface-variant px-2.5 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wide">
                  {t(`palette.${group}`)}
                </p>
                <ul role="presentation">
                  {groupOptions.map((option) => {
                    index += 1;
                    const i = index;
                    return (
                      <li
                        key={option.id}
                        id={`${listId}-${i}`}
                        role="option"
                        aria-selected={i === safeActive}
                        onMouseEnter={() => setActive(i)}
                        onClick={() => option.run()}
                        className={cn(
                          "text-on-surface flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm [&_svg]:h-4 [&_svg]:w-4",
                          i === safeActive && "bg-surface-container-high",
                        )}
                      >
                        <span className="text-on-surface-variant">{option.icon}</span>
                        <span className="min-w-0 flex-1">
                          <span className="block truncate">{option.label}</span>
                          {option.detail && <span className="text-on-surface-variant block truncate text-xs">{option.detail}</span>}
                        </span>
                        {i === safeActive && <ArrowRight size={14} className="text-on-surface-variant" aria-hidden="true" />}
                      </li>
                    );
                  })}
                </ul>
              </li>
            );
          })}
        </ul>

        <p className="border-outline-variant text-on-surface-variant border-t px-4 py-2 text-[11px]" role="status">
          {searchEnabled && query.trim().length > 0 && query.trim().length < 2
            ? t("palette.minChars")
            : searching && search.state === "error"
              ? t("palette.searchError")
              : searching && search.state === "success" && (search.data?.data.hits.length ?? 0) === 0
                ? t("palette.noResults")
                : options.length === 0
                  ? t("palette.noResults")
                  : "↑ ↓ ↵"}
        </p>
      </div>
    </div>
  );
}
