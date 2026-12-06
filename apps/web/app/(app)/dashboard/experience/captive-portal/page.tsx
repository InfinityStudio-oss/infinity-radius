"use client";

import { useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { Eye, ImagePlus, Loader2, Monitor, Smartphone, Tablet, X } from "lucide-react";
import {
  ConfirmationDialog,
  ErrorState,
  LoadingSkeleton,
  PageHeader,
  StatusBadge,
  cn,
} from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import { clientEnv } from "@/lib/env";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import {
  absoluteLogoUrl,
  DEFAULT_ACCENT,
  PORTAL_TEMPLATES,
  previewConfigFrom,
  TEMPLATE_TOKENS,
  type PortalConfig,
  type PortalTemplate,
} from "@/lib/captive-portal/portal-config";
import { formatPrice, type PortalPackage } from "@/lib/captive-portal/plans";
import type { PortalLanguage } from "@/lib/captive-portal/portal-i18n";
import {
  PortalPreview,
  type PreviewDevice,
  type PreviewScreen,
} from "@/components/captive-portal/portal-preview";

interface Envelope<T> {
  success: boolean;
  data: T;
}

/** Mirrors StudioState in apps/api/app/schemas/captive_studio.py. */
interface StudioState {
  draft: PortalConfig;
  published: PortalConfig | null;
  version: number;
  has_unpublished_changes: boolean;
  draft_updated_at: string | null;
  published_at: string | null;
  published_by_name: string | null;
  tenant_name: string;
  logo_url: string | null;
  packages: PortalPackage[];
  payment: {
    state: "available" | "unavailable";
    route: "infinity_billing" | "tenant_gateway" | null;
    provider_label: string | null;
    requires_customer_details?: boolean;
    reason: string | null;
  };
  can_edit: boolean;
}

const SECTIONS = ["design", "branding", "packages", "voucher", "payments", "language", "support", "advanced"] as const;
type Section = (typeof SECTIONS)[number];
const SCREENS: PreviewScreen[] = ["plans", "checkout", "voucher", "waiting", "review", "connected", "failed"];

type Notice = { tone: "success" | "error" | "info"; text: string } | null;

const inputClass =
  "bg-surface-container-low text-on-surface border-outline-variant/50 focus:border-primary w-full rounded-lg border px-3 py-2 text-sm outline-none disabled:opacity-60";

export default function CaptivePortalStudioPage() {
  const t = useTranslations("experience.studio");
  const format = useFormatter();
  const { token } = useAccessToken();
  const query = useApiQuery<Envelope<StudioState>>("/api/v1/captive-portal/studio");

  const [state, setState] = useState<StudioState | null>(null);
  const [draft, setDraft] = useState<PortalConfig | null>(null);
  const [dirty, setDirty] = useState(false);
  const [section, setSection] = useState<Section>("design");
  const [device, setDevice] = useState<PreviewDevice>("mobile");
  const [screen, setScreen] = useState<PreviewScreen>("plans");
  const [previewLanguage, setPreviewLanguage] = useState<PortalLanguage>("en");
  const [busy, setBusy] = useState<"save" | "publish" | "discard" | "logo" | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [confirm, setConfirm] = useState<"publish" | "discard" | null>(null);
  const [mobilePreview, setMobilePreview] = useState(false);
  const [pendingLogoUrl, setPendingLogoUrl] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  // Adopt server state when it first arrives (or after a refetch) — but
  // never overwrite edits the operator has not saved yet.
  const fresh = query.data?.data ?? null;
  if (fresh && fresh !== state) {
    setState(fresh);
    if (!dirty) {
      setDraft(fresh.draft);
      setPendingLogoUrl(null);
    }
  }

  if (!state || !draft) {
    if (query.state === "error") {
      return (
        <div className="flex flex-col gap-5">
          <PageHeader title={t("title")} description={t("description")} />
          <ErrorState
            title={t("loadError")}
            description={query.error?.status === 403 ? t("noAccess") : query.error?.message}
            onRetry={query.refetch}
          />
        </div>
      );
    }
    return (
      <div className="flex flex-col gap-5">
        <PageHeader title={t("title")} description={t("description")} />
        <LoadingSkeleton className="h-[32rem] w-full rounded-2xl" />
      </div>
    );
  }

  const canEdit = state.can_edit;
  const apiBase = clientEnv.NEXT_PUBLIC_API_BASE_URL;
  const logoUrl =
    draft.branding.logo_id === null
      ? null
      : (pendingLogoUrl ?? absoluteLogoUrl(state.logo_url, apiBase));
  const paymentsAvailable = state.payment.state === "available";
  const previewConfig = previewConfigFrom(draft, {
    tenantName: state.tenant_name,
    logoUrl,
    paymentsAvailable,
    providerLabel: state.payment.provider_label,
    requiresCustomerDetails: state.payment.requires_customer_details,
  });

  function update(mutate: (config: PortalConfig) => PortalConfig) {
    if (!canEdit) return;
    setDraft((current) => (current ? mutate(current) : current));
    setDirty(true);
  }

  async function perform(kind: "save" | "publish" | "discard") {
    if (!draft) return;
    setBusy(kind);
    setNotice(null);
    try {
      if (kind === "save" || (kind === "publish" && dirty)) {
        await apiMutate<Envelope<StudioState>>("/api/v1/captive-portal/studio/draft", {
          accessToken: token,
          method: "PUT",
          body: draft,
        });
      }
      if (kind === "publish") {
        await apiMutate<Envelope<StudioState>>("/api/v1/captive-portal/studio/publish", { accessToken: token });
      }
      if (kind === "discard") {
        await apiMutate<Envelope<StudioState>>("/api/v1/captive-portal/studio/discard", { accessToken: token });
      }
      setDirty(false);
      setNotice({
        tone: "success",
        text: t(kind === "save" ? "notices.saved" : kind === "publish" ? "notices.published" : "notices.discarded"),
      });
      query.refetch();
    } catch (err) {
      setNotice({ tone: "error", text: err instanceof ApiClientError ? err.message : t("notices.genericError") });
    } finally {
      setBusy(null);
      setConfirm(null);
    }
  }

  async function uploadLogo(file: File) {
    setBusy("logo");
    setNotice(null);
    try {
      // Raw bytes, not multipart: the API decides the type from the bytes
      // themselves and caps the stream at 512 KB.
      const response = await fetch(`${apiBase}/api/v1/captive-portal/studio/logo`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token ?? ""}`, "Content-Type": "application/octet-stream" },
        body: file,
      });
      const json = (await response.json().catch(() => null)) as
        | { data?: { logo_id: string; url: string }; error?: { message?: string } }
        | null;
      if (!response.ok || !json?.data) {
        throw new ApiClientError(json?.error?.message ?? t("notices.genericError"), response.status);
      }
      const uploaded = json.data;
      setPendingLogoUrl(absoluteLogoUrl(uploaded.url, apiBase));
      update((c) => ({ ...c, branding: { ...c.branding, logo_id: uploaded.logo_id } }));
      setNotice({ tone: "info", text: t("notices.logoUploaded") });
    } catch (err) {
      setNotice({ tone: "error", text: err instanceof ApiClientError ? err.message : t("notices.genericError") });
    } finally {
      setBusy(null);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  const statusChip = state.published ? (
    state.has_unpublished_changes || dirty ? (
      <StatusBadge variant="pending" label={t("status.unpublishedChanges")} />
    ) : (
      <StatusBadge variant="success" label={t("status.published", { version: state.version })} />
    )
  ) : (
    <StatusBadge variant="neutral" label={t("status.notPublished")} />
  );

  const publishedMeta = state.published_at
    ? state.published_by_name
      ? t("status.publishedMeta", {
          date: format.dateTime(new Date(state.published_at), { dateStyle: "medium", timeStyle: "short" }),
          name: state.published_by_name,
        })
      : t("status.publishedMetaNoName", {
          date: format.dateTime(new Date(state.published_at), { dateStyle: "medium", timeStyle: "short" }),
        })
    : null;

  const previewControls = (
    <div className="flex flex-wrap items-center gap-2">
      <div role="group" aria-label={t("preview.device")} className="bg-surface-container-low flex rounded-full p-1">
        {(
          [
            ["mobile", <Smartphone key="m" size={15} />],
            ["tablet", <Tablet key="t" size={15} />],
            ["desktop", <Monitor key="d" size={15} />],
          ] as const
        ).map(([key, icon]) => (
          <button
            key={key}
            type="button"
            aria-pressed={device === key}
            title={t(`preview.${key}`)}
            onClick={() => setDevice(key)}
            className={cn(
              "flex items-center gap-1 rounded-full px-3 py-1.5 text-xs font-semibold",
              device === key ? "bg-surface text-on-surface shadow-sm" : "text-on-surface-variant",
            )}
          >
            {icon}
            <span className="hidden sm:inline">{t(`preview.${key}`)}</span>
          </button>
        ))}
      </div>
      <select
        aria-label={t("preview.screen")}
        value={screen}
        onChange={(e) => setScreen(e.target.value as PreviewScreen)}
        className="bg-surface-container-low text-on-surface border-outline-variant/50 rounded-full border px-3 py-1.5 text-xs font-semibold"
      >
        {SCREENS.map((s) => (
          <option key={s} value={s}>
            {t(`preview.screens.${s}`)}
          </option>
        ))}
      </select>
      <div role="group" aria-label={t("preview.language")} className="bg-surface-container-low flex rounded-full p-1">
        {(["en", "sw"] as const).map((lang) => (
          <button
            key={lang}
            type="button"
            aria-pressed={previewLanguage === lang}
            onClick={() => setPreviewLanguage(lang)}
            className={cn(
              "rounded-full px-3 py-1.5 text-xs font-semibold uppercase",
              previewLanguage === lang ? "bg-surface text-on-surface shadow-sm" : "text-on-surface-variant",
            )}
          >
            {lang}
          </button>
        ))}
      </div>
    </div>
  );

  const preview = (
    <PortalPreview
      config={previewConfig}
      packages={state.packages}
      device={device}
      screen={screen}
      language={previewLanguage}
    />
  );

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {statusChip}
            {canEdit && (
              <>
                {state.published && (state.has_unpublished_changes || dirty) && (
                  <button
                    type="button"
                    disabled={busy !== null}
                    onClick={() => setConfirm("discard")}
                    className="text-on-surface-variant hover:text-on-surface rounded-lg px-3 py-2 text-sm font-semibold disabled:opacity-50"
                  >
                    {t("actions.discard")}
                  </button>
                )}
                <button
                  type="button"
                  disabled={busy !== null || !dirty}
                  onClick={() => void perform("save")}
                  className="border-outline-variant/60 text-on-surface rounded-lg border px-3 py-2 text-sm font-semibold disabled:opacity-50"
                >
                  {busy === "save" && <Loader2 size={14} className="mr-1 inline animate-spin" />}
                  {t("actions.saveDraft")}
                </button>
                <button
                  type="button"
                  disabled={busy !== null || (!dirty && !state.has_unpublished_changes && state.published !== null)}
                  onClick={() => setConfirm("publish")}
                  className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
                >
                  {t("actions.publish")}
                </button>
              </>
            )}
          </div>
        }
      />

      {(publishedMeta || !canEdit || dirty) && (
        <div className="text-on-surface-variant flex flex-wrap gap-x-4 gap-y-1 text-xs">
          {publishedMeta && <span>{publishedMeta}</span>}
          {dirty && <span className="text-warning font-semibold">{t("notices.unsaved")}</span>}
          {!canEdit && <span>{t("readOnly")}</span>}
        </div>
      )}

      {notice && (
        <div
          role="status"
          className={cn(
            "rounded-xl border px-4 py-3 text-sm",
            notice.tone === "success" && "border-emerald-500/30 bg-emerald-500/10 text-emerald-700",
            notice.tone === "error" && "border-red-500/30 bg-red-500/10 text-red-600",
            notice.tone === "info" && "border-primary/30 bg-primary/10 text-on-surface",
          )}
        >
          {notice.text}
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
        {/* Settings */}
        <div className="bg-surface-container-lowest border-outline-variant/30 flex flex-col rounded-2xl border">
          <div role="tablist" className="border-outline-variant/30 flex gap-1 overflow-x-auto border-b p-2">
            {SECTIONS.map((key) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={section === key}
                onClick={() => setSection(key)}
                className={cn(
                  "shrink-0 rounded-lg px-3 py-1.5 text-sm font-semibold",
                  section === key ? "bg-primary/10 text-primary" : "text-on-surface-variant hover:text-on-surface",
                )}
              >
                {t(`sections.${key}`)}
              </button>
            ))}
          </div>

          <fieldset disabled={!canEdit} className="flex flex-col gap-4 p-4">
            {section === "design" && (
              <Field label={t("fields.template")}>
                <div className="grid grid-cols-2 gap-2">
                  {PORTAL_TEMPLATES.map((template) => (
                    <TemplateCard
                      key={template}
                      template={template}
                      accent={draft.branding.accent_color ?? DEFAULT_ACCENT}
                      selected={draft.template === template}
                      name={t(`templates.${template}.name`)}
                      description={t(`templates.${template}.description`)}
                      onSelect={() => update((c) => ({ ...c, template }))}
                    />
                  ))}
                </div>
              </Field>
            )}

            {section === "branding" && (
              <>
                <Field label={t("fields.businessName")} hint={t("fields.businessNameHint")}>
                  <input
                    className={inputClass}
                    maxLength={80}
                    placeholder={state.tenant_name}
                    value={draft.branding.business_name ?? ""}
                    onChange={(e) =>
                      update((c) => ({ ...c, branding: { ...c.branding, business_name: e.target.value || null } }))
                    }
                  />
                </Field>
                <Field label={t("fields.logo")} hint={t("fields.logoHint")}>
                  <div className="flex items-center gap-3">
                    <div className="bg-surface-container-low flex h-14 w-24 items-center justify-center overflow-hidden rounded-lg">
                      {logoUrl ? (
                        // eslint-disable-next-line @next/next/no-img-element -- validated raster served by our API
                        <img src={logoUrl} alt="" className="max-h-12 max-w-[5.5rem] object-contain" />
                      ) : (
                        <ImagePlus size={20} className="text-on-surface-variant" />
                      )}
                    </div>
                    <input
                      ref={fileRef}
                      type="file"
                      accept="image/png,image/jpeg,image/webp"
                      className="hidden"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) void uploadLogo(file);
                      }}
                    />
                    <button
                      type="button"
                      onClick={() => fileRef.current?.click()}
                      disabled={busy === "logo"}
                      className="border-outline-variant/60 rounded-lg border px-3 py-1.5 text-sm font-semibold"
                    >
                      {busy === "logo" && <Loader2 size={14} className="mr-1 inline animate-spin" />}
                      {t("fields.uploadLogo")}
                    </button>
                    {draft.branding.logo_id && (
                      <button
                        type="button"
                        onClick={() => update((c) => ({ ...c, branding: { ...c.branding, logo_id: null } }))}
                        className="text-on-surface-variant text-sm font-semibold"
                      >
                        {t("fields.removeLogo")}
                      </button>
                    )}
                  </div>
                </Field>
                <Field label={t("fields.accent")} hint={t("fields.accentHint")}>
                  <div className="flex items-center gap-2">
                    <input
                      type="color"
                      aria-label={t("fields.accent")}
                      value={draft.branding.accent_color ?? DEFAULT_ACCENT}
                      onChange={(e) =>
                        update((c) => ({ ...c, branding: { ...c.branding, accent_color: e.target.value.toLowerCase() } }))
                      }
                      className="h-9 w-12 cursor-pointer rounded border-0 bg-transparent"
                    />
                    <input
                      className={cn(inputClass, "font-mono")}
                      maxLength={7}
                      value={draft.branding.accent_color ?? ""}
                      placeholder={DEFAULT_ACCENT}
                      onChange={(e) =>
                        update((c) => ({ ...c, branding: { ...c.branding, accent_color: e.target.value || null } }))
                      }
                    />
                  </div>
                </Field>
                <Field label={t("fields.welcome")}>
                  <textarea
                    className={inputClass}
                    rows={2}
                    maxLength={200}
                    value={draft.branding.welcome_message ?? ""}
                    onChange={(e) =>
                      update((c) => ({ ...c, branding: { ...c.branding, welcome_message: e.target.value || null } }))
                    }
                  />
                </Field>
                <Field label={t("fields.footer")}>
                  <input
                    className={inputClass}
                    maxLength={160}
                    value={draft.branding.footer_text ?? ""}
                    onChange={(e) =>
                      update((c) => ({ ...c, branding: { ...c.branding, footer_text: e.target.value || null } }))
                    }
                  />
                </Field>
              </>
            )}

            {section === "packages" && (
              <>
                <Field label={t("fields.layout")}>
                  <div className="flex gap-2">
                    {(["cards", "list", "compact"] as const).map((layout) => (
                      <Choice
                        key={layout}
                        selected={draft.packages.layout === layout}
                        onClick={() => update((c) => ({ ...c, packages: { ...c.packages, layout } }))}
                      >
                        {t(`fields.layout${layout[0]?.toUpperCase()}${layout.slice(1)}` as "fields.layoutCards")}
                      </Choice>
                    ))}
                  </div>
                </Field>
                <Toggle
                  label={t("fields.showSpeed")}
                  checked={draft.packages.show_speed}
                  onChange={(v) => update((c) => ({ ...c, packages: { ...c.packages, show_speed: v } }))}
                />
                <Toggle
                  label={t("fields.showDescription")}
                  checked={draft.packages.show_description}
                  onChange={(v) => update((c) => ({ ...c, packages: { ...c.packages, show_description: v } }))}
                />
                {state.packages.length === 0 ? (
                  <p className="text-on-surface-variant bg-surface-container-low rounded-lg p-3 text-sm">
                    {t("fields.noPackages")}
                  </p>
                ) : (
                  <>
                    <Field label={t("fields.featured")}>
                      <select
                        className={inputClass}
                        value={draft.packages.featured_package_id ?? ""}
                        onChange={(e) =>
                          update((c) => ({
                            ...c,
                            packages: {
                              ...c.packages,
                              featured_package_id: e.target.value || null,
                              hidden_package_ids: c.packages.hidden_package_ids.filter((id) => id !== e.target.value),
                            },
                          }))
                        }
                      >
                        <option value="">{t("fields.featuredNone")}</option>
                        {state.packages.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </select>
                    </Field>
                    <Field label={t("fields.visible")}>
                      <ul className="divide-outline-variant/30 divide-y">
                        {state.packages.map((p) => {
                          const hidden = draft.packages.hidden_package_ids.includes(p.id);
                          return (
                            <li key={p.id} className="flex items-center justify-between gap-3 py-2">
                              <span className="min-w-0 text-sm">
                                <span className="text-on-surface block truncate font-semibold">{p.name}</span>
                                <span className="text-on-surface-variant text-xs">{formatPrice(p.price_tzs)}</span>
                              </span>
                              <Switch
                                label={p.name}
                                checked={!hidden}
                                disabled={draft.packages.featured_package_id === p.id}
                                onChange={(visible) =>
                                  update((c) => ({
                                    ...c,
                                    packages: {
                                      ...c.packages,
                                      hidden_package_ids: visible
                                        ? c.packages.hidden_package_ids.filter((id) => id !== p.id)
                                        : [...c.packages.hidden_package_ids, p.id],
                                    },
                                  }))
                                }
                              />
                            </li>
                          );
                        })}
                      </ul>
                    </Field>
                  </>
                )}
              </>
            )}

            {section === "voucher" && (
              <>
                <Toggle
                  label={t("fields.voucherEnabled")}
                  checked={draft.voucher.enabled}
                  onChange={(v) => update((c) => ({ ...c, voucher: { enabled: v } }))}
                />
                <p className="text-on-surface-variant text-sm">{t("fields.voucherHint")}</p>
              </>
            )}

            {section === "payments" && (
              <>
                <Toggle
                  label={t("fields.paymentsEnabled")}
                  checked={draft.payments.enabled}
                  onChange={(v) => update((c) => ({ ...c, payments: { enabled: v } }))}
                />
                <div
                  className={cn(
                    "rounded-lg border px-3 py-2 text-sm",
                    paymentsAvailable
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-700"
                      : "border-amber-500/30 bg-amber-500/10 text-amber-700",
                  )}
                >
                  {paymentsAvailable
                    ? t("fields.paymentRouteAvailable", {
                        route:
                          state.payment.route === "infinity_billing"
                            ? t("fields.routeInfinity")
                            : (state.payment.provider_label ?? ""),
                      })
                    : state.payment.reason
                      ? t("fields.paymentRouteUnavailable", { reason: state.payment.reason })
                      : t("fields.paymentRouteUnavailableNoReason")}
                </div>
                <Link href="/dashboard/payments/gateways" className="text-primary text-sm font-semibold">
                  {t("fields.manageGateways")} →
                </Link>
              </>
            )}

            {section === "language" && (
              <>
                <Field label={t("fields.defaultLanguage")}>
                  <div className="flex flex-wrap gap-2">
                    {(["en", "sw", "auto"] as const).map((lang) => (
                      <Choice
                        key={lang}
                        selected={draft.language.default === lang}
                        onClick={() => update((c) => ({ ...c, language: { ...c.language, default: lang } }))}
                      >
                        {lang === "en" ? "English" : lang === "sw" ? "Kiswahili" : t("fields.languageAuto")}
                      </Choice>
                    ))}
                  </div>
                </Field>
                <Toggle
                  label={t("fields.allowSwitch")}
                  checked={draft.language.allow_switch}
                  onChange={(v) => update((c) => ({ ...c, language: { ...c.language, allow_switch: v } }))}
                />
              </>
            )}

            {section === "support" && (
              <>
                {(
                  [
                    ["phone", "supportPhone", "tel"],
                    ["whatsapp", "whatsapp", "tel"],
                    ["email", "email", "email"],
                    ["terms_url", "termsUrl", "url"],
                    ["privacy_url", "privacyUrl", "url"],
                  ] as const
                ).map(([key, label, type]) => (
                  <Field key={key} label={t(`fields.${label}`)}>
                    <input
                      className={inputClass}
                      type={type}
                      maxLength={key.endsWith("url") ? 300 : 120}
                      value={draft.support[key] ?? ""}
                      onChange={(e) =>
                        update((c) => ({ ...c, support: { ...c.support, [key]: e.target.value || null } }))
                      }
                    />
                  </Field>
                ))}
              </>
            )}

            {section === "advanced" && (
              <Toggle
                label={t("fields.showSiteName")}
                checked={draft.advanced.show_site_name}
                onChange={(v) => update((c) => ({ ...c, advanced: { show_site_name: v } }))}
              />
            )}
          </fieldset>
        </div>

        {/* Live preview (desktop) */}
        <div className="bg-surface-container-lowest border-outline-variant/30 hidden flex-col gap-3 rounded-2xl border p-4 lg:flex">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-on-surface text-sm font-bold">{t("preview.title")}</h2>
            {previewControls}
          </div>
          {preview}
          <p className="text-on-surface-variant text-xs">{t("preview.note")}</p>
        </div>
      </div>

      {/* Mobile: preview opens full-screen */}
      <button
        type="button"
        onClick={() => setMobilePreview(true)}
        className="bg-primary text-on-primary fixed bottom-5 right-5 z-30 flex items-center gap-2 rounded-full px-4 py-3 text-sm font-semibold shadow-lg lg:hidden"
      >
        <Eye size={16} /> {t("actions.preview")}
      </button>
      {mobilePreview && (
        <div className="bg-surface fixed inset-0 z-50 flex flex-col gap-3 overflow-y-auto p-4 lg:hidden" role="dialog" aria-modal>
          <div className="flex items-center justify-between">
            <h2 className="text-on-surface text-sm font-bold">{t("preview.title")}</h2>
            <button type="button" onClick={() => setMobilePreview(false)} aria-label={t("actions.closePreview")}>
              <X size={20} />
            </button>
          </div>
          {previewControls}
          {preview}
        </div>
      )}

      <ConfirmationDialog
        open={confirm === "publish"}
        onOpenChange={(open) => !open && setConfirm(null)}
        title={t("confirm.publishTitle")}
        description={t("confirm.publishBody")}
        confirmLabel={t("actions.publish")}
        busy={busy === "publish"}
        onConfirm={() => void perform("publish")}
      />
      <ConfirmationDialog
        open={confirm === "discard"}
        onOpenChange={(open) => !open && setConfirm(null)}
        title={t("confirm.discardTitle")}
        description={t("confirm.discardBody")}
        confirmLabel={t("actions.discard")}
        destructive
        busy={busy === "discard"}
        onConfirm={() => void perform("discard")}
      />
    </div>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-on-surface text-sm font-semibold">{label}</span>
      {children}
      {hint && <span className="text-on-surface-variant text-xs">{hint}</span>}
    </div>
  );
}

function Choice({ selected, onClick, children }: { selected: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onClick}
      className={cn(
        "rounded-lg border px-3 py-1.5 text-sm font-semibold",
        selected ? "border-primary bg-primary/10 text-primary" : "border-outline-variant/50 text-on-surface-variant",
      )}
    >
      {children}
    </button>
  );
}

function Switch({
  label,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (value: boolean) => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "relative h-6 w-11 shrink-0 rounded-full transition-colors disabled:opacity-50",
        checked ? "bg-primary" : "bg-outline-variant",
      )}
    >
      <span
        className={cn(
          "absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all",
          checked ? "left-[1.375rem]" : "left-0.5",
        )}
      />
    </button>
  );
}

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (value: boolean) => void }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <span className="text-on-surface text-sm font-semibold">{label}</span>
      <Switch label={label} checked={checked} onChange={onChange} />
    </div>
  );
}

function TemplateCard({
  template,
  accent,
  selected,
  name,
  description,
  onSelect,
}: {
  template: PortalTemplate;
  accent: string;
  selected: boolean;
  name: string;
  description: string;
  onSelect: () => void;
}) {
  const tokens = TEMPLATE_TOKENS[template];
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onSelect}
      className={cn(
        "flex flex-col gap-2 rounded-xl border p-2 text-left",
        selected ? "border-primary ring-primary ring-2" : "border-outline-variant/50",
      )}
    >
      {/* Miniature drawn from the template's own tokens */}
      <span
        aria-hidden
        className="flex h-20 w-full flex-col overflow-hidden rounded-lg"
        style={{ background: tokens.bg, border: `1px solid ${tokens.border}` }}
      >
        <span
          className="h-6 w-full"
          style={{ background: tokens.hero === "none" ? tokens.surface : accent, borderBottom: `1px solid ${tokens.border}` }}
        />
        <span className="flex flex-1 flex-col gap-1 p-1.5">
          {tokens.lead === "voucher" ? (
            <span className="h-5 rounded" style={{ background: tokens.surface, border: `1px dashed ${accent}` }} />
          ) : (
            <span className="grid flex-1 grid-cols-2 gap-1">
              <span className="rounded" style={{ background: tokens.surface, border: `1px solid ${accent}` }} />
              <span className="rounded" style={{ background: tokens.surface }} />
            </span>
          )}
          <span className="h-2.5 w-1/2 self-end rounded-full" style={{ background: accent }} />
        </span>
      </span>
      <span>
        <span className="text-on-surface block text-sm font-semibold">{name}</span>
        <span className="text-on-surface-variant block text-xs leading-snug">{description}</span>
      </span>
    </button>
  );
}
