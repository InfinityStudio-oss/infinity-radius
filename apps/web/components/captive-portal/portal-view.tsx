"use client";

/**
 * The customer-facing WiFi portal, as a pure presentational component.
 *
 * Rendered by BOTH the live portal (app/captive-portal/page.tsx) and the
 * Captive Portal Studio preview, so what an operator previews is exactly
 * what customers get. It owns no network calls: every action is a callback
 * and every outcome arrives as a prop. Layout responds to its own width
 * (container queries), not the viewport, so the studio's Mobile / Tablet /
 * Desktop frames show the real breakpoints.
 */

import { useId, useRef, type CSSProperties, type ReactNode } from "react";
import {
  CheckCircle2,
  Clock,
  Gauge,
  Loader2,
  Mail,
  MessageCircle,
  Phone,
  ShieldCheck,
  Smartphone,
  Ticket,
  Wifi,
  XCircle,
} from "lucide-react";
import {
  accentOf,
  onAccent,
  TEMPLATE_TOKENS,
  visiblePackages,
  type PublicPortalConfig,
} from "@/lib/captive-portal/portal-config";
import {
  computeBadges,
  formatDataLabel,
  formatPrice,
  formatSpeedLabel,
  formatValidity,
  type PortalPackage,
} from "@/lib/captive-portal/plans";
import { fill, PORTAL_COPY, type PortalCopy, type PortalLanguage } from "@/lib/captive-portal/portal-i18n";

export type PortalEntry = "plans" | "voucher";

/** Outcome screens. "connected" is only ever passed once the API reports
 *  access ACTIVE — never on payment success alone. */
export type PortalOutcome =
  | { kind: "waiting" }
  | { kind: "under-review"; message?: string | null }
  | { kind: "activating" }
  | { kind: "connected"; expiresAt: string | null; receipt: string | null; canStartBrowsing: boolean }
  | { kind: "activation-failed"; message?: string | null }
  | { kind: "voucher-activation-failed" }
  | { kind: "failed"; message?: string | null }
  | { kind: "unavailable"; message?: string | null }
  | { kind: "rate-limited" }
  | { kind: "session-expired" };

export interface ActiveConnection {
  packageName: string | null;
  expiresAt: string | null;
}

export interface CustomerDetails {
  firstName: string;
  lastName: string;
  email: string;
}

export interface PortalViewProps {
  config: PublicPortalConfig;
  packages: readonly PortalPackage[] | null;
  packagesError?: boolean;
  language: PortalLanguage;
  onLanguageChange?: (language: PortalLanguage) => void;
  siteName?: string | null;
  entry: PortalEntry;
  onEntryChange: (entry: PortalEntry) => void;
  selectedId: string | null;
  onSelect: (id: string) => void;
  phone: string;
  onPhoneChange: (value: string) => void;
  phoneError?: string | null;
  /** Asked only when config.requires_customer_details (Snippe). */
  customer?: CustomerDetails;
  onCustomerChange?: (field: keyof CustomerDetails, value: string) => void;
  customerError?: string | null;
  voucherCode: string;
  onVoucherCodeChange: (value: string) => void;
  voucherError?: string | null;
  submitting?: boolean;
  onPay: () => void;
  onRedeem: () => void;
  outcome: PortalOutcome | null;
  outcomeSummary?: { packageName: string | null; amount: string | null; phoneMasked: string | null } | null;
  onRetry?: () => void;
  onStartBrowsing?: () => void;
  activeConnection?: ActiveConnection | null;
  /** Hidden router login form, rendered inside the connected screen. */
  loginSlot?: ReactNode;
  preview?: boolean;
}

export function formatPortalDateTime(iso: string | null | undefined, language: PortalLanguage): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return new Intl.DateTimeFormat(language === "sw" ? "sw-TZ" : "en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Africa/Dar_es_Salaam",
  }).format(date);
}

function waLink(number: string): string {
  return `https://wa.me/${number.replace(/\D/g, "")}`;
}

export function PortalView(props: PortalViewProps) {
  const {
    config,
    language,
    entry,
    outcome,
    preview = false,
  } = props;
  const copy = PORTAL_COPY[language];
  const tokens = TEMPLATE_TOKENS[config.template];
  const accent = accentOf(config);
  const accentText = onAccent(accent);
  const checkoutRef = useRef<HTMLDivElement>(null);
  const phoneInputId = useId();

  const style = {
    "--p-bg": tokens.bg,
    "--p-surface": tokens.surface,
    "--p-alt": tokens.surfaceAlt,
    "--p-text": tokens.text,
    "--p-muted": tokens.muted,
    "--p-border": tokens.border,
    "--p-accent": accent,
    "--p-on-accent": accentText,
    "--p-radius": tokens.radius,
    colorScheme: tokens.dark ? "dark" : "light",
  } as CSSProperties;

  const shown = props.packages ? visiblePackages(props.packages, config.packages) : null;
  const selected = shown?.find((p) => p.id === props.selectedId) ?? null;
  const voucherOnly = !config.payments_enabled && config.voucher_enabled;
  const effectiveEntry: PortalEntry = voucherOnly ? "voucher" : entry;

  function focusCheckout() {
    checkoutRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
    const input = document.getElementById(phoneInputId);
    if (input instanceof HTMLInputElement) input.focus({ preventScroll: true });
  }

  const header = (
    <header
      className="relative overflow-hidden px-5 pb-6 pt-5"
      style={
        tokens.hero === "none"
          ? undefined
          : {
              background:
                tokens.hero === "band"
                  ? `linear-gradient(135deg, ${accent} 0%, color-mix(in srgb, ${accent} 70%, #000) 100%)`
                  : `radial-gradient(120% 90% at 0% 0%, color-mix(in srgb, ${accent} 85%, #fff) 0%, ${accent} 45%, color-mix(in srgb, ${accent} 55%, #000) 100%)`,
              color: accentText,
            }
      }
    >
      {tokens.hero === "wave" && (
        <svg
          aria-hidden
          viewBox="0 0 400 40"
          preserveAspectRatio="none"
          className="absolute inset-x-0 bottom-0 h-6 w-full"
          style={{ color: tokens.bg }}
        >
          <path d="M0 40V22C60 6 120 2 200 16s140 18 200 2v22z" fill="currentColor" />
        </svg>
      )}
      <div className="relative mx-auto flex max-w-5xl items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          {config.branding.logo_url ? (
            // eslint-disable-next-line @next/next/no-img-element -- validated raster served by our API
            <img
              src={config.branding.logo_url}
              alt={config.branding.business_name}
              className="h-10 w-auto max-w-[9rem] rounded-md object-contain"
            />
          ) : (
            <span
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full"
              style={
                tokens.hero === "none"
                  ? { background: accent, color: accentText }
                  : { background: "rgba(255,255,255,0.18)" }
              }
            >
              <Wifi size={20} aria-hidden />
            </span>
          )}
          <div className="min-w-0">
            <p className="truncate text-base font-bold leading-tight">{config.branding.business_name}</p>
            {config.show_site_name && props.siteName && (
              <p className="truncate text-xs opacity-80">
                {copy.site}: {props.siteName}
              </p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-2">
          {preview && (
            <span className="rounded-full border border-current px-2 py-0.5 text-[0.65rem] font-semibold uppercase tracking-wide opacity-80">
              {copy.previewBadge}
            </span>
          )}
          {config.language.allow_switch && props.onLanguageChange && (
            <div
              role="group"
              aria-label={copy.language}
              className="flex overflow-hidden rounded-full border border-current/30 text-xs font-semibold"
            >
              {(["en", "sw"] as const).map((lang) => (
                <button
                  key={lang}
                  type="button"
                  aria-pressed={language === lang}
                  onClick={() => props.onLanguageChange?.(lang)}
                  className="px-2.5 py-1 uppercase transition-opacity"
                  style={language === lang ? { background: "rgba(127,127,127,0.25)" } : { opacity: 0.7 }}
                >
                  {lang}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
      <div className="relative mx-auto mt-5 max-w-5xl pb-2">
        <h1 className="text-2xl font-extrabold tracking-tight @3xl:text-3xl">{copy.connectToWifi}</h1>
        <p className="mt-1 max-w-xl text-sm opacity-85">
          {config.branding.welcome_message || copy.welcomeFallback}
        </p>
      </div>
    </header>
  );

  const activeBanner = props.activeConnection && !outcome && (
    <div className="flex items-start gap-3 rounded-[var(--p-radius)] border border-[var(--p-border)] bg-[var(--p-surface)] p-4">
      <CheckCircle2 size={20} className="mt-0.5 shrink-0 text-emerald-600" aria-hidden />
      <div className="text-sm">
        <p className="font-semibold">{copy.activeConnection}</p>
        <p className="text-[var(--p-muted)]">
          {props.activeConnection.packageName}
          {props.activeConnection.expiresAt &&
            ` · ${copy.activeUntil} ${formatPortalDateTime(props.activeConnection.expiresAt, language)}`}
        </p>
        <p className="mt-1 text-xs text-[var(--p-muted)]">{copy.buyAnother}</p>
      </div>
    </div>
  );

  const entryTabs = config.voucher_enabled && config.payments_enabled && (
    <div
      role="tablist"
      className="grid grid-cols-2 gap-1 rounded-full border border-[var(--p-border)] bg-[var(--p-alt)] p-1 text-sm font-semibold"
    >
      {(["plans", "voucher"] as const).map((key) => (
        <button
          key={key}
          type="button"
          role="tab"
          aria-selected={effectiveEntry === key}
          onClick={() => props.onEntryChange(key)}
          className="flex items-center justify-center gap-1.5 rounded-full px-3 py-2 transition-colors"
          style={
            effectiveEntry === key
              ? { background: "var(--p-surface)", boxShadow: "0 1px 3px rgba(0,0,0,0.12)" }
              : { color: "var(--p-muted)" }
          }
        >
          {key === "plans" ? <Wifi size={15} aria-hidden /> : <Ticket size={15} aria-hidden />}
          {key === "plans" ? copy.buyPackage : copy.useVoucher}
        </button>
      ))}
    </div>
  );

  return (
    <div
      className="@container min-h-full w-full bg-[var(--p-bg)] text-[var(--p-text)]"
      style={style}
      lang={language}
    >
      {header}
      <main className="mx-auto flex max-w-5xl flex-col gap-4 px-4 pb-28 pt-4 @3xl:pb-10">
        {outcome ? (
          <OutcomePanel {...props} copy={copy} />
        ) : (
          <>
            {activeBanner}
            {entryTabs}
            {effectiveEntry === "voucher" ? (
              <VoucherPanel {...props} copy={copy} />
            ) : (
              <div className="grid gap-4 @3xl:grid-cols-[minmax(0,1fr)_20rem] @3xl:items-start">
                <section
                  aria-labelledby="portal-plans-heading"
                  className={tokens.lead === "quick" ? "order-2 @3xl:order-1" : ""}
                >
                  <h2 id="portal-plans-heading" className="mb-3 text-base font-bold">
                    {copy.choosePackage}
                  </h2>
                  <PlanList {...props} packages={shown} copy={copy} />
                </section>
                <div
                  ref={checkoutRef}
                  className={`@3xl:sticky @3xl:top-4 ${tokens.lead === "quick" ? "order-1 @3xl:order-2" : ""}`}
                >
                  <CheckoutPanel {...props} copy={copy} selected={selected} phoneInputId={phoneInputId} />
                </div>
              </div>
            )}
            <SupportFooter config={config} copy={copy} />
          </>
        )}
      </main>

      {/* Mobile sticky CTA: summarises the choice and takes the customer to
          the checkout panel. Hidden on wide layouts, where the summary is
          already pinned beside the plans. */}
      {!outcome && effectiveEntry === "plans" && config.payments_enabled && selected && (
        <div className="sticky bottom-0 z-10 border-t border-[var(--p-border)] bg-[var(--p-surface)]/95 px-4 py-3 backdrop-blur @3xl:hidden">
          <div className="mx-auto flex max-w-5xl items-center justify-between gap-3">
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold">{selected.name}</p>
              <p className="text-xs text-[var(--p-muted)]">{formatValidity(selected.duration_minutes, copy)}</p>
            </div>
            <button
              type="button"
              onClick={focusCheckout}
              className="shrink-0 rounded-full px-5 py-2.5 text-sm font-bold"
              style={{ background: accent, color: accentText }}
            >
              {copy.continue} · {formatPrice(selected.price_tzs)}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function PlanList({
  config,
  packages,
  packagesError,
  selectedId,
  onSelect,
  copy,
}: PortalViewProps & { packages: PortalPackage[] | null; copy: PortalCopy }) {
  if (packagesError) {
    return <p className="rounded-[var(--p-radius)] bg-[var(--p-alt)] p-4 text-sm">{copy.genericError}</p>;
  }
  if (!packages) {
    return (
      <div className="grid gap-3 @md:grid-cols-2" aria-busy>
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="h-24 animate-pulse rounded-[var(--p-radius)] bg-[var(--p-alt)]" />
        ))}
      </div>
    );
  }
  if (packages.length === 0) {
    return <p className="rounded-[var(--p-radius)] bg-[var(--p-alt)] p-4 text-sm">{copy.noPackages}</p>;
  }

  const badges = computeBadges(packages, config.packages.featured_package_id);
  const layout = config.packages.layout;
  const grid =
    layout === "list"
      ? "flex flex-col gap-2"
      : layout === "compact"
        ? "grid grid-cols-2 gap-2 @lg:grid-cols-3"
        : "grid gap-3 @md:grid-cols-2";

  return (
    <div role="radiogroup" aria-label={copy.choosePackage} className={grid}>
      {packages.map((p) => {
        const isSelected = p.id === selectedId;
        const badge = badges[p.id];
        const speed = config.packages.show_speed ? formatSpeedLabel(p.download_speed_kbps) : null;
        const tags = [
          badge?.popular ? copy.popular : null,
          badge?.bestValue ? copy.bestValue : null,
          badge?.savePercent ? fill(copy.save, { percent: badge.savePercent }) : null,
        ].filter(Boolean) as string[];
        return (
          <button
            key={p.id}
            type="button"
            role="radio"
            aria-checked={isSelected}
            onClick={() => onSelect(p.id)}
            className={`relative flex text-left transition-shadow ${
              layout === "list" ? "items-center justify-between gap-3 p-3" : "flex-col gap-2 p-4"
            } rounded-[var(--p-radius)] border bg-[var(--p-surface)]`}
            style={{
              borderColor: isSelected ? "var(--p-accent)" : "var(--p-border)",
              boxShadow: isSelected ? "0 0 0 2px var(--p-accent)" : undefined,
            }}
          >
            <div className="min-w-0">
              {tags.length > 0 && (
                <div className="mb-1.5 flex flex-wrap gap-1">
                  {tags.map((tag) => (
                    <span
                      key={tag}
                      className="rounded-full px-2 py-0.5 text-[0.65rem] font-bold uppercase tracking-wide"
                      style={{
                        background: "color-mix(in srgb, var(--p-accent) 14%, transparent)",
                        color: "var(--p-accent)",
                      }}
                    >
                      {tag}
                    </span>
                  ))}
                </div>
              )}
              <p className="truncate font-semibold">{p.name}</p>
              <p className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-[var(--p-muted)]">
                <span className="inline-flex items-center gap-1">
                  <Clock size={12} aria-hidden /> {formatValidity(p.duration_minutes, copy)}
                </span>
                {speed && (
                  <span className="inline-flex items-center gap-1">
                    <Gauge size={12} aria-hidden /> {fill(copy.upTo, { speed })}
                  </span>
                )}
                {layout !== "compact" && <span>{formatDataLabel(p.bytes_limit, copy)}</span>}
              </p>
              {config.packages.show_description && p.description && layout !== "compact" && (
                <p className="mt-1 line-clamp-2 text-xs text-[var(--p-muted)]">{p.description}</p>
              )}
            </div>
            <p className={`shrink-0 font-extrabold ${layout === "list" ? "text-base" : "text-lg"}`}>
              {formatPrice(p.price_tzs)}
            </p>
          </button>
        );
      })}
    </div>
  );
}

function CheckoutPanel({
  config,
  selected,
  phone,
  onPhoneChange,
  phoneError,
  customer,
  onCustomerChange,
  customerError,
  submitting,
  onPay,
  copy,
  phoneInputId,
}: PortalViewProps & { selected: PortalPackage | null; copy: PortalCopy; phoneInputId: string }) {
  const accentButton = { background: "var(--p-accent)", color: "var(--p-on-accent)" };
  return (
    <section
      aria-label={copy.orderSummary}
      className="rounded-[var(--p-radius)] border border-[var(--p-border)] bg-[var(--p-surface)] p-4"
    >
      <h2 className="text-base font-bold">{copy.orderSummary}</h2>
      {!config.payments_enabled ? (
        <p className="mt-3 text-sm text-[var(--p-muted)]">{copy.unavailable}</p>
      ) : !selected ? (
        <p className="mt-3 text-sm text-[var(--p-muted)]">{copy.selectAPackage}</p>
      ) : (
        <form
          className="mt-3 flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            onPay();
          }}
        >
          <dl className="flex flex-col gap-1.5 text-sm">
            <Row label={copy.package} value={selected.name} />
            <Row label={copy.validity} value={formatValidity(selected.duration_minutes, copy)} />
            {formatSpeedLabel(selected.download_speed_kbps) && (
              <Row label={copy.speed} value={formatSpeedLabel(selected.download_speed_kbps) as string} />
            )}
            <Row label={copy.data} value={formatDataLabel(selected.bytes_limit, copy)} />
            <Row
              label={copy.devices}
              value={selected.device_limit === 1 ? copy.oneDevice : fill(copy.manyDevices, { n: selected.device_limit })}
            />
            <Row
              label={copy.paymentMethod}
              value={config.payment_provider_label ?? copy.mobileMoney}
            />
            <div className="mt-1 flex items-center justify-between border-t border-[var(--p-border)] pt-2">
              <dt className="font-semibold">{copy.total}</dt>
              <dd className="text-lg font-extrabold">{formatPrice(selected.price_tzs)}</dd>
            </div>
          </dl>
          {config.requires_customer_details && (
            <CustomerDetailsFields
              copy={copy}
              customer={customer ?? { firstName: "", lastName: "", email: "" }}
              onChange={onCustomerChange}
              error={customerError ?? null}
            />
          )}
          <div>
            <label htmlFor={phoneInputId} className="text-sm font-semibold">
              {copy.phoneNumber}
            </label>
            <div className="mt-1 flex items-center gap-2 rounded-xl border border-[var(--p-border)] bg-[var(--p-alt)] px-3 py-2.5 focus-within:border-[var(--p-accent)]">
              <Smartphone size={16} className="text-[var(--p-muted)]" aria-hidden />
              <input
                id={phoneInputId}
                inputMode="tel"
                autoComplete="tel"
                maxLength={16}
                value={phone}
                onChange={(event) => onPhoneChange(event.target.value)}
                placeholder="0712 345 678"
                aria-invalid={Boolean(phoneError)}
                aria-describedby={`${phoneInputId}-hint`}
                className="w-full bg-transparent font-mono text-sm tracking-wide outline-none placeholder:text-[var(--p-muted)]"
              />
            </div>
            <p id={`${phoneInputId}-hint`} className={`mt-1 text-xs ${phoneError ? "text-red-600" : "text-[var(--p-muted)]"}`}>
              {phoneError ?? copy.phoneHint}
            </p>
          </div>
          <button
            type="submit"
            disabled={submitting}
            className="flex items-center justify-center gap-2 rounded-full px-4 py-3 text-sm font-bold disabled:opacity-60"
            style={accentButton}
          >
            {submitting && <Loader2 size={16} className="animate-spin" aria-hidden />}
            {copy.payNow} · {formatPrice(selected.price_tzs)}
          </button>
          <p className="flex items-center justify-center gap-1 text-xs text-[var(--p-muted)]">
            <ShieldCheck size={13} aria-hidden /> {copy.secure}
          </p>
        </form>
      )}
    </section>
  );
}

function CustomerDetailsFields({
  copy,
  customer,
  onChange,
  error,
}: {
  copy: PortalCopy;
  customer: CustomerDetails;
  onChange?: (field: keyof CustomerDetails, value: string) => void;
  error: string | null;
}) {
  const id = useId();
  const fields: { key: keyof CustomerDetails; label: string; type: string; autoComplete: string }[] = [
    { key: "firstName", label: copy.firstName, type: "text", autoComplete: "given-name" },
    { key: "lastName", label: copy.lastName, type: "text", autoComplete: "family-name" },
    { key: "email", label: copy.email, type: "email", autoComplete: "email" },
  ];
  return (
    <fieldset className="flex flex-col gap-2" aria-describedby={`${id}-hint`}>
      <div className="grid grid-cols-2 gap-2">
        {fields.map((field) => (
          <div key={field.key} className={field.key === "email" ? "col-span-2" : undefined}>
            <label htmlFor={`${id}-${field.key}`} className="text-sm font-semibold">
              {field.label}
            </label>
            <input
              id={`${id}-${field.key}`}
              type={field.type}
              autoComplete={field.autoComplete}
              maxLength={field.key === "email" ? 254 : 100}
              value={customer[field.key]}
              onChange={(event) => onChange?.(field.key, event.target.value)}
              aria-invalid={Boolean(error)}
              className="mt-1 w-full rounded-xl border border-[var(--p-border)] bg-[var(--p-alt)] px-3 py-2.5 text-sm outline-none focus:border-[var(--p-accent)]"
            />
          </div>
        ))}
      </div>
      <p id={`${id}-hint`} className={`text-xs ${error ? "text-red-600" : "text-[var(--p-muted)]"}`}>
        {error ?? copy.customerDetailsHint}
      </p>
    </fieldset>
  );
}

function VoucherPanel({
  voucherCode,
  onVoucherCodeChange,
  voucherError,
  phone,
  onPhoneChange,
  phoneError,
  submitting,
  onRedeem,
  copy,
}: PortalViewProps & { copy: PortalCopy }) {
  const codeId = useId();
  const phoneId = useId();
  return (
    <section className="mx-auto w-full max-w-md rounded-[var(--p-radius)] border border-[var(--p-border)] bg-[var(--p-surface)] p-5">
      <h2 className="flex items-center gap-2 text-base font-bold">
        <Ticket size={18} aria-hidden /> {copy.haveVoucher}
      </h2>
      <form
        className="mt-4 flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          onRedeem();
        }}
      >
        <div>
          <label htmlFor={codeId} className="text-sm font-semibold">
            {copy.voucherCode}
          </label>
          <input
            id={codeId}
            value={voucherCode}
            onChange={(event) => onVoucherCodeChange(event.target.value)}
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            maxLength={64}
            aria-invalid={Boolean(voucherError)}
            className="mt-1 w-full rounded-xl border border-[var(--p-border)] bg-[var(--p-alt)] px-3 py-2.5 font-mono text-base uppercase tracking-[0.2em] outline-none focus:border-[var(--p-accent)]"
          />
          <p className={`mt-1 text-xs ${voucherError ? "text-red-600" : "text-[var(--p-muted)]"}`}>
            {voucherError ?? copy.voucherHint}
          </p>
        </div>
        <div>
          <label htmlFor={phoneId} className="text-sm font-semibold">
            {copy.phoneNumber}
          </label>
          <input
            id={phoneId}
            inputMode="tel"
            autoComplete="tel"
            maxLength={16}
            value={phone}
            onChange={(event) => onPhoneChange(event.target.value)}
            placeholder="0712 345 678"
            aria-invalid={Boolean(phoneError)}
            className="mt-1 w-full rounded-xl border border-[var(--p-border)] bg-[var(--p-alt)] px-3 py-2.5 font-mono text-sm outline-none focus:border-[var(--p-accent)]"
          />
          {phoneError && <p className="mt-1 text-xs text-red-600">{phoneError}</p>}
        </div>
        <button
          type="submit"
          disabled={submitting || voucherCode.trim().length === 0}
          className="flex items-center justify-center gap-2 rounded-full px-4 py-3 text-sm font-bold disabled:opacity-60"
          style={{ background: "var(--p-accent)", color: "var(--p-on-accent)" }}
        >
          {submitting && <Loader2 size={16} className="animate-spin" aria-hidden />}
          {copy.connect}
        </button>
      </form>
    </section>
  );
}

function OutcomePanel({
  outcome,
  outcomeSummary,
  onRetry,
  onStartBrowsing,
  loginSlot,
  language,
  copy,
}: PortalViewProps & { copy: PortalCopy }) {
  if (!outcome) return null;
  let icon: ReactNode;
  let title: string;
  let body: ReactNode;
  let action: ReactNode = null;
  const accentButton = { background: "var(--p-accent)", color: "var(--p-on-accent)" };

  switch (outcome.kind) {
    case "waiting":
      icon = <Loader2 size={40} className="animate-spin" style={{ color: "var(--p-accent)" }} aria-hidden />;
      title = copy.waitingForPayment;
      body = copy.approvePrompt;
      break;
    case "under-review":
      icon = <ShieldCheck size={40} className="text-amber-500" aria-hidden />;
      title = copy.requiresAttention;
      body = (
        <>
          <span>{outcome.message || copy.stillConfirming}</span>
          <span className="mt-3 block rounded-xl bg-amber-500/15 px-3 py-2 font-semibold">{copy.doNotPayAgain}</span>
        </>
      );
      break;
    case "activating":
      icon = <Loader2 size={40} className="animate-spin text-emerald-600" aria-hidden />;
      title = copy.activatingAccess;
      body = copy.activatingBody;
      break;
    case "connected": {
      const expires = formatPortalDateTime(outcome.expiresAt, language);
      icon = <CheckCircle2 size={44} className="text-emerald-600" aria-hidden />;
      title = copy.connected;
      body = (
        <>
          <span>{copy.connectedBody}</span>
          <span className="mt-2 block text-[var(--p-muted)]">
            {copy.expires}: {expires ?? copy.noTimeLimit}
          </span>
          {outcome.receipt && (
            <span className="mt-1 block font-mono text-xs text-[var(--p-muted)]">
              {copy.receipt}: {outcome.receipt}
            </span>
          )}
        </>
      );
      if (outcome.canStartBrowsing && onStartBrowsing) {
        action = (
          <button type="button" onClick={onStartBrowsing} className="rounded-full px-6 py-3 text-sm font-bold" style={accentButton}>
            {copy.startBrowsing}
          </button>
        );
      }
      break;
    }
    case "activation-failed":
      icon = <ShieldCheck size={40} className="text-amber-500" aria-hidden />;
      title = copy.paymentReceived;
      body = copy.activationFailedBody;
      break;
    case "voucher-activation-failed":
      icon = <ShieldCheck size={40} className="text-amber-500" aria-hidden />;
      title = copy.requiresAttention;
      body = copy.voucherActivationFailed;
      action = onRetry && (
        <button type="button" onClick={onRetry} className="rounded-full border border-[var(--p-border)] px-5 py-2.5 text-sm font-semibold">
          {copy.back}
        </button>
      );
      break;
    case "failed":
      icon = <XCircle size={40} className="text-red-600" aria-hidden />;
      title = copy.paymentFailed;
      body = copy.paymentFailedBody;
      action = onRetry && (
        <button type="button" onClick={onRetry} className="rounded-full px-6 py-3 text-sm font-bold" style={accentButton}>
          {copy.tryAgain}
        </button>
      );
      break;
    case "rate-limited":
    case "session-expired":
    case "unavailable":
      icon = <XCircle size={40} className="text-red-600" aria-hidden />;
      title = outcome.kind === "unavailable" ? copy.paymentFailed : copy.requiresAttention;
      body =
        outcome.kind === "rate-limited"
          ? copy.rateLimited
          : outcome.kind === "session-expired"
            ? copy.sessionExpired
            : copy.unavailable;
      action = onRetry && (
        <button type="button" onClick={onRetry} className="rounded-full border border-[var(--p-border)] px-5 py-2.5 text-sm font-semibold">
          {copy.back}
        </button>
      );
      break;
  }

  return (
    <section
      role="status"
      aria-live="polite"
      className="mx-auto flex w-full max-w-md flex-col items-center gap-3 rounded-[var(--p-radius)] border border-[var(--p-border)] bg-[var(--p-surface)] px-5 py-8 text-center"
    >
      {icon}
      <h2 className="text-xl font-bold">{title}</h2>
      <p className="text-sm">{body}</p>
      {outcomeSummary?.packageName && (
        <p className="font-mono text-xs text-[var(--p-muted)]">
          {outcomeSummary.packageName}
          {outcomeSummary.amount ? ` · ${formatPrice(outcomeSummary.amount)}` : ""}
          {outcomeSummary.phoneMasked ? ` · ${outcomeSummary.phoneMasked}` : ""}
        </p>
      )}
      {action}
      {loginSlot}
    </section>
  );
}

function SupportFooter({ config, copy }: { config: PublicPortalConfig; copy: PortalCopy }) {
  const { support } = config;
  const links: { href: string; label: string; icon: ReactNode }[] = [];
  if (support.phone) links.push({ href: `tel:+${support.phone}`, label: copy.call, icon: <Phone size={14} aria-hidden /> });
  if (support.whatsapp)
    links.push({ href: waLink(support.whatsapp), label: copy.whatsapp, icon: <MessageCircle size={14} aria-hidden /> });
  if (support.email) links.push({ href: `mailto:${support.email}`, label: copy.email, icon: <Mail size={14} aria-hidden /> });

  return (
    <footer className="mt-2 flex flex-col items-center gap-3 text-center text-xs text-[var(--p-muted)]">
      {links.length > 0 && (
        <div className="flex flex-col items-center gap-2">
          <span className="font-semibold">{copy.needHelp}</span>
          <div className="flex flex-wrap justify-center gap-2">
            {links.map((link) => (
              <a
                key={link.label}
                href={link.href}
                target={link.href.startsWith("http") ? "_blank" : undefined}
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-full border border-[var(--p-border)] bg-[var(--p-surface)] px-3 py-1.5 font-semibold text-[var(--p-text)]"
              >
                {link.icon}
                {link.label}
              </a>
            ))}
          </div>
        </div>
      )}
      {config.branding.footer_text && <p>{config.branding.footer_text}</p>}
      {(support.terms_url || support.privacy_url) && (
        <div className="flex gap-3">
          {support.terms_url && (
            <a href={support.terms_url} target="_blank" rel="noopener noreferrer" className="underline">
              {copy.terms}
            </a>
          )}
          {support.privacy_url && (
            <a href={support.privacy_url} target="_blank" rel="noopener noreferrer" className="underline">
              {copy.privacy}
            </a>
          )}
        </div>
      )}
    </footer>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <dt className="text-[var(--p-muted)]">{label}</dt>
      <dd className="truncate text-right font-semibold">{value}</dd>
    </div>
  );
}
