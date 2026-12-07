"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { BellRing, Loader2, ShieldCheck } from "lucide-react";
import { DataTable, ErrorState, LoadingSkeleton, PageHeader, StatusBadge, cn } from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import type { ApiEnvelope, ApiListEnvelope } from "@/lib/api-types";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";
import { FormField, InfoBanner, KpiTile, NoticeBar, fieldClass } from "@/components/network/network-ui";

type Language = "en" | "sw";
type SenderStatus = "not_configured" | "pending_test" | "active" | "failed";

export interface PlatformSmsOverview {
  sms_kill_switch_on: boolean;
  credential_storage_available: boolean;
  enabled: boolean;
  default_language: Language;
  sender: {
    provider: string;
    provider_name: string;
    sender_id: string | null;
    environment: "live" | "test";
    status: SenderStatus;
    credential_hints: Record<string, string | null>;
    last_verified_at: string | null;
    last_test_at: string | null;
    last_error: string | null;
    webhook_url: string | null;
  };
  events: { code: string; audience: "platform_admin" | "tenant"; enabled: boolean; placeholders: string[]; recipients: string[] }[];
  admins: { profile_id: string; name: string; phone_masked: string | null; has_valid_phone: boolean; is_me: boolean }[];
  indicators: { pending_client_approvals: number; pending_withdrawal_approvals: number; sms_failures_7d: number };
}

export interface PlatformSmsTemplate {
  event: string;
  audience: string;
  language: Language;
  body: string;
  is_default: boolean;
  placeholders: string[];
  preview: string;
  characters: number;
  segments: number;
}

export interface PlatformSmsNotification {
  id: string;
  event: string;
  audience: string;
  status: "queued" | "sent" | "delivered" | "failed" | "rejected" | "unknown" | "not_sent";
  recipient_masked: string | null;
  tenant_id: string | null;
  tenant_name: string | null;
  subject_type: string;
  subject_id: string;
  provider: string | null;
  sender_id: string | null;
  provider_reference: string | null;
  error_code: string | null;
  attempts: number;
  resend_count: number;
  can_retry: boolean;
  created_at: string;
  sent_at: string | null;
  delivered_at: string | null;
}

const BASE = "/api/v1/super-admin/platform-sms";
const TABS = ["settings", "templates", "log"] as const;
type Tab = (typeof TABS)[number];
type Notice = { tone: "success" | "error"; text: string } | null;

const SENDER_VARIANT = { active: "success", pending_test: "warning", failed: "danger", not_configured: "neutral" } as const;

export function notificationVariant(status: string) {
  return status === "delivered" || status === "sent"
    ? "success"
    : status === "failed" || status === "rejected"
      ? "danger"
      : status === "unknown" || status === "queued"
        ? "warning"
        : "neutral";
}

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiClientError && err.message ? err.message : fallback;
}

/**
 * Super Admin → Platform SMS Alerts. Infinity Billing's own SwalaSMS
 * sender, which Platform Admins and events get an SMS, the EN/SW
 * templates, and the notification log. The API never returns
 * credentials or full phone numbers, so this page never has them.
 */
export function PlatformSmsAlerts() {
  const t = useTranslations("sms.platform");
  const overviewQuery = useApiQuery<ApiEnvelope<PlatformSmsOverview>>(BASE);
  const [tab, setTab] = useState<Tab>("settings");
  const [notice, setNotice] = useState<Notice>(null);
  const overview = overviewQuery.data?.data ?? null;

  if (!overview) {
    return (
      <div className="flex flex-col gap-5">
        <PageHeader title={t("title")} description={t("description")} />
        {overviewQuery.state === "error" ? (
          <ErrorState title={t("loadError")} description={overviewQuery.error?.message} onRetry={overviewQuery.refetch} />
        ) : (
          <LoadingSkeleton className="h-72 w-full rounded-2xl" />
        )}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <StatusBadge
            variant={overview.enabled && overview.sender.status === "active" && overview.sms_kill_switch_on ? "success" : "neutral"}
            label={overview.enabled ? t("masterOn") : t("masterOff")}
          />
        }
      />
      <Indicators overview={overview} />
      {!overview.sms_kill_switch_on && (
        <InfoBanner icon={<ShieldCheck size={16} />} tone="warning">
          {t("killSwitchOff")}
        </InfoBanner>
      )}
      <NoticeBar notice={notice} />

      <div role="tablist" className="border-outline-variant/40 flex gap-1 overflow-x-auto border-b">
        {TABS.map((key) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            onClick={() => {
              setTab(key);
              setNotice(null);
            }}
            className={cn(
              "-mb-px shrink-0 border-b-2 px-3 py-2 text-sm font-semibold",
              tab === key ? "border-primary text-primary" : "text-on-surface-variant border-transparent",
            )}
          >
            {t(`tabs.${key}`)}
          </button>
        ))}
      </div>

      {tab === "settings" && <SettingsTab overview={overview} onSaved={overviewQuery.refetch} setNotice={setNotice} />}
      {tab === "templates" && <TemplatesTab setNotice={setNotice} />}
      {tab === "log" && <LogTab setNotice={setNotice} />}
    </div>
  );
}

function Indicators({ overview }: { overview: PlatformSmsOverview }) {
  const t = useTranslations("sms.platform.indicators");
  const items = [
    { key: "pendingClients", value: overview.indicators.pending_client_approvals, href: "/super-admin/tenants" },
    { key: "pendingWithdrawals", value: overview.indicators.pending_withdrawal_approvals, href: "/super-admin/financial/disbursements" },
    { key: "smsFailures", value: overview.indicators.sms_failures_7d, href: null },
  ] as const;
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      {items.map((item) => {
        const tile = (
          <KpiTile
            label={t(item.key)}
            value={item.value}
            tone={item.value > 0 ? (item.key === "smsFailures" ? "danger" : "warning") : "default"}
          />
        );
        return item.href ? (
          <Link key={item.key} href={item.href} className="focus-visible:ring-primary rounded-xl focus-visible:ring-2">
            {tile}
          </Link>
        ) : (
          <div key={item.key}>{tile}</div>
        );
      })}
    </div>
  );
}

function SettingsTab({
  overview,
  onSaved,
  setNotice,
}: {
  overview: PlatformSmsOverview;
  onSaved: () => void;
  setNotice: (n: Notice) => void;
}) {
  const t = useTranslations("sms.platform");
  const tEvents = useTranslations("sms.platform.events");
  const { token } = useAccessToken();
  const sender = overview.sender;
  const me = overview.admins.find((a) => a.is_me) ?? null;

  const [enabled, setEnabled] = useState(overview.enabled);
  const [language, setLanguage] = useState<Language>(overview.default_language);
  const [events, setEvents] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(overview.events.map((e) => [e.code, e.enabled])),
  );
  const [recipients, setRecipients] = useState<Record<string, string[]>>(() =>
    Object.fromEntries(overview.events.filter((e) => e.audience === "platform_admin").map((e) => [e.code, e.recipients])),
  );
  const [senderId, setSenderId] = useState(sender.sender_id ?? "");
  const [environment, setEnvironment] = useState(sender.environment);
  const [apiKey, setApiKey] = useState("");
  const [webhookSecret, setWebhookSecret] = useState("");
  const [myPhone, setMyPhone] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  async function run(key: string, action: () => Promise<unknown>, success: string) {
    setBusy(key);
    setNotice(null);
    try {
      await action();
      setNotice({ tone: "success", text: success });
      onSaved();
    } catch (err) {
      setNotice({ tone: "error", text: errorText(err, t("genericError")) });
    } finally {
      setBusy(null);
    }
  }

  const adminEvents = overview.events.filter((e) => e.audience === "platform_admin");
  const tenantEvents = overview.events.filter((e) => e.audience === "tenant");

  return (
    <div className="flex flex-col gap-5">
      <section className="bg-surface-container-lowest border-outline-variant/30 flex flex-col gap-4 rounded-2xl border p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-on-surface text-base font-bold">{t("sender.title")}</h2>
          <StatusBadge variant={SENDER_VARIANT[sender.status]} label={t(`sender.status.${sender.status}`)} />
        </div>
        <p className="text-on-surface-variant text-sm">{t("sender.body")}</p>
        {sender.last_error && (
          <p className="text-danger font-mono text-xs" data-testid="sender-error">
            {t("sender.lastError")}: {sender.last_error}
          </p>
        )}
        <div className="grid gap-4 md:grid-cols-2">
          <FormField label={t("sender.provider")}>
            <input className={fieldClass} value={sender.provider_name} disabled readOnly />
          </FormField>
          <FormField label={t("sender.senderId")} hint={t("sender.senderIdHint")}>
            <input className={fieldClass} value={senderId} maxLength={11} onChange={(e) => setSenderId(e.target.value)} />
          </FormField>
          <FormField label={t("sender.environment")}>
            <select className={fieldClass} value={environment} onChange={(e) => setEnvironment(e.target.value as "live" | "test")}>
              <option value="live">{t("sender.live")}</option>
              <option value="test">{t("sender.test")}</option>
            </select>
          </FormField>
          <FormField
            label={t("sender.apiKey")}
            hint={sender.credential_hints.api_key ? t("sender.stored", { hint: sender.credential_hints.api_key }) : undefined}
          >
            <input
              className={fieldClass}
              type="password"
              autoComplete="off"
              value={apiKey}
              placeholder={sender.credential_hints.api_key ?? ""}
              onChange={(e) => setApiKey(e.target.value)}
            />
          </FormField>
          <FormField
            label={t("sender.webhookSecret")}
            hint={sender.credential_hints.webhook_secret ? t("sender.stored", { hint: sender.credential_hints.webhook_secret }) : t("sender.webhookHint")}
          >
            <input
              className={fieldClass}
              type="password"
              autoComplete="off"
              value={webhookSecret}
              onChange={(e) => setWebhookSecret(e.target.value)}
            />
          </FormField>
          {sender.webhook_url && (
            <FormField label={t("sender.webhookUrl")}>
              <input className={cn(fieldClass, "font-mono text-xs")} value={sender.webhook_url} readOnly />
            </FormField>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-60"
            disabled={busy !== null || !senderId.trim() || !overview.credential_storage_available}
            onClick={() =>
              run(
                "sender",
                () =>
                  apiMutate(`${BASE}/sender`, {
                    accessToken: token,
                    method: "PUT",
                    body: {
                      provider: "swalasms",
                      sender_id: senderId.trim(),
                      environment,
                      api_key: apiKey || null,
                      webhook_secret: webhookSecret || null,
                    },
                  }).then(() => {
                    setApiKey("");
                    setWebhookSecret("");
                  }),
                t("sender.saved"),
              )
            }
          >
            {busy === "sender" && <Loader2 size={14} className="mr-1 inline animate-spin" />}
            {t("sender.save")}
          </button>
          <button
            type="button"
            className="border-outline-variant text-on-surface rounded-lg border px-4 py-2 text-sm font-semibold disabled:opacity-60"
            disabled={busy !== null || sender.status === "not_configured" || !me?.has_valid_phone || !overview.sms_kill_switch_on}
            onClick={() =>
              run(
                "test",
                () => apiMutate(`${BASE}/sender/test`, { accessToken: token, method: "POST", body: { language } }),
                t("sender.testSent"),
              )
            }
          >
            {busy === "test" && <Loader2 size={14} className="mr-1 inline animate-spin" />}
            {t("sender.sendTest")}
          </button>
        </div>
        {!overview.credential_storage_available && <p className="text-warning text-xs">{t("sender.noStorage")}</p>}
      </section>

      <section className="bg-surface-container-lowest border-outline-variant/30 flex flex-col gap-3 rounded-2xl border p-5">
        <h2 className="text-on-surface text-base font-bold">{t("myPhone.title")}</h2>
        <p className="text-on-surface-variant text-sm">
          {me?.phone_masked ? t("myPhone.current", { phone: me.phone_masked }) : t("myPhone.none")}
        </p>
        <div className="flex flex-wrap items-end gap-2">
          <FormField label={t("myPhone.label")} hint={t("myPhone.hint")}>
            <input className={fieldClass} inputMode="tel" value={myPhone} onChange={(e) => setMyPhone(e.target.value)} placeholder="07XXXXXXXX" />
          </FormField>
          <button
            type="button"
            className="border-outline-variant text-on-surface rounded-lg border px-4 py-2 text-sm font-semibold disabled:opacity-60"
            disabled={busy !== null || myPhone.trim().length < 9}
            onClick={() =>
              run(
                "phone",
                () =>
                  apiMutate(`${BASE}/me/phone`, { accessToken: token, method: "PUT", body: { phone: myPhone.trim() } }).then(() =>
                    setMyPhone(""),
                  ),
                t("myPhone.saved"),
              )
            }
          >
            {t("myPhone.save")}
          </button>
        </div>
      </section>

      <section className="bg-surface-container-lowest border-outline-variant/30 flex flex-col gap-4 rounded-2xl border p-5">
        <label className="flex items-center justify-between gap-3">
          <span className="flex flex-col">
            <span className="text-on-surface text-base font-bold">{t("master.title")}</span>
            <span className="text-on-surface-variant text-sm">{t("master.body")}</span>
          </span>
          <input type="checkbox" className="h-5 w-5" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} aria-label={t("master.title")} />
        </label>
        <FormField label={t("language")} hint={t("languageHint")}>
          <select className={fieldClass} value={language} onChange={(e) => setLanguage(e.target.value as Language)}>
            <option value="en">English</option>
            <option value="sw">Kiswahili</option>
          </select>
        </FormField>

        <h3 className="text-on-surface mt-2 text-sm font-bold tracking-wide uppercase">{t("adminEvents")}</h3>
        {adminEvents.map((event) => (
          <div key={event.code} className="border-outline-variant/30 flex flex-col gap-2 rounded-xl border p-3">
            <label className="flex items-center gap-2 text-sm font-semibold">
              <input
                type="checkbox"
                checked={events[event.code] ?? false}
                onChange={(e) => setEvents((prev) => ({ ...prev, [event.code]: e.target.checked }))}
              />
              {tEvents(event.code)}
            </label>
            <fieldset className="flex flex-col gap-1 pl-6">
              <legend className="text-on-surface-variant text-xs">{t("recipients")}</legend>
              {overview.admins.length === 0 && <span className="text-on-surface-variant text-xs">{t("noAdmins")}</span>}
              {overview.admins.map((admin) => {
                const checked = (recipients[event.code] ?? []).includes(admin.profile_id);
                return (
                  <label key={admin.profile_id} className={cn("flex items-center gap-2 text-sm", !admin.has_valid_phone && "opacity-60")}>
                    <input
                      type="checkbox"
                      disabled={!admin.has_valid_phone}
                      checked={checked}
                      onChange={(e) =>
                        setRecipients((prev) => {
                          const current = prev[event.code] ?? [];
                          return {
                            ...prev,
                            [event.code]: e.target.checked
                              ? [...current, admin.profile_id]
                              : current.filter((id) => id !== admin.profile_id),
                          };
                        })
                      }
                    />
                    <span>{admin.name}</span>
                    <span className="text-on-surface-variant font-mono text-xs">{admin.phone_masked ?? t("noPhone")}</span>
                  </label>
                );
              })}
            </fieldset>
          </div>
        ))}

        <h3 className="text-on-surface mt-2 text-sm font-bold tracking-wide uppercase">{t("tenantEvents")}</h3>
        <p className="text-on-surface-variant text-xs">{t("tenantEventsHint")}</p>
        {tenantEvents.map((event) => (
          <label key={event.code} className="flex items-center gap-2 text-sm font-semibold">
            <input
              type="checkbox"
              checked={events[event.code] ?? false}
              onChange={(e) => setEvents((prev) => ({ ...prev, [event.code]: e.target.checked }))}
            />
            {tEvents(event.code)}
          </label>
        ))}

        <InfoBanner icon={<ShieldCheck size={16} />} tone="info">
          {t("safety")}
        </InfoBanner>

        <div>
          <button
            type="button"
            className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-60"
            disabled={busy !== null}
            onClick={() =>
              run(
                "settings",
                () =>
                  apiMutate(`${BASE}/settings`, {
                    accessToken: token,
                    method: "PUT",
                    body: { enabled, default_language: language, events, recipients },
                  }),
                t("saved"),
              )
            }
          >
            {busy === "settings" && <Loader2 size={14} className="mr-1 inline animate-spin" />}
            {t("save")}
          </button>
        </div>
      </section>
    </div>
  );
}

function TemplatesTab({ setNotice }: { setNotice: (n: Notice) => void }) {
  const t = useTranslations("sms.platform");
  const tEvents = useTranslations("sms.platform.events");
  const { token } = useAccessToken();
  const query = useApiQuery<ApiEnvelope<PlatformSmsTemplate[]>>(`${BASE}/templates`);
  const templates = query.data?.data ?? [];
  const [editing, setEditing] = useState<{ event: string; language: Language } | null>(null);
  const [draft, setDraft] = useState("");
  const [draftPreview, setDraftPreview] = useState<{ preview: string; characters: number; segments: number } | null>(null);
  const [draftError, setDraftError] = useState<string | null>(null);

  useEffect(() => {
    if (!editing || !draft.trim()) return;
    const handle = setTimeout(() => {
      apiMutate<ApiEnvelope<{ preview: string; characters: number; segments: number }>>(`${BASE}/templates/preview`, {
        accessToken: token,
        method: "POST",
        body: { event: editing.event, body: draft },
      })
        .then((res) => {
          setDraftPreview(res.data);
          setDraftError(null);
        })
        .catch((err) => {
          setDraftPreview(null);
          setDraftError(errorText(err, t("genericError")));
        });
    }, 300);
    return () => clearTimeout(handle);
  }, [draft, editing, token, t]);

  if (query.state === "error") return <ErrorState title={t("loadError")} onRetry={query.refetch} />;
  if (!query.data) return <LoadingSkeleton className="h-60 w-full rounded-2xl" />;

  const events = Array.from(new Set(templates.map((tpl) => tpl.event)));

  async function save(reset: boolean) {
    if (!editing) return;
    try {
      await apiMutate(`${BASE}/templates/${editing.event}/${editing.language}`, {
        accessToken: token,
        method: reset ? "DELETE" : "PUT",
        body: reset ? undefined : { body: draft },
      });
      setNotice({ tone: "success", text: reset ? t("templates.reset") : t("templates.saved") });
      setEditing(null);
      query.refetch();
    } catch (err) {
      setNotice({ tone: "error", text: errorText(err, t("genericError")) });
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <p className="text-on-surface-variant text-sm">{t("templates.intro")}</p>
      {events.map((event) => (
        <section key={event} className="bg-surface-container-lowest border-outline-variant/30 flex flex-col gap-3 rounded-2xl border p-4">
          <h3 className="text-on-surface text-sm font-bold">{tEvents(event)}</h3>
          <div className="grid gap-3 md:grid-cols-2">
            {(["en", "sw"] as const).map((language) => {
              const tpl = templates.find((x) => x.event === event && x.language === language);
              if (!tpl) return null;
              const isEditing = editing?.event === event && editing.language === language;
              return (
                <div key={language} className="border-outline-variant/30 flex flex-col gap-2 rounded-xl border p-3" data-testid={`template-${event}-${language}`}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold uppercase">{language === "en" ? "English" : "Kiswahili"}</span>
                    {!tpl.is_default && <StatusBadge variant="neutral" label={t("templates.custom")} />}
                  </div>
                  {isEditing ? (
                    <>
                      <textarea className={cn(fieldClass, "min-h-24")} value={draft} onChange={(e) => setDraft(e.target.value)} />
                      <p className="text-on-surface-variant text-xs">
                        {t("templates.placeholders")}: {tpl.placeholders.map((p) => `{${p}}`).join(", ")}
                      </p>
                      {draftError && <p className="text-danger text-xs">{draftError}</p>}
                      {draftPreview && (
                        <p className="bg-surface-container-low rounded-lg p-2 text-sm">
                          {draftPreview.preview}
                          <span className="text-on-surface-variant mt-1 block text-xs">
                            {t("templates.count", { characters: draftPreview.characters, segments: draftPreview.segments })}
                          </span>
                        </p>
                      )}
                      <div className="flex gap-2">
                        <button type="button" className="bg-primary text-on-primary rounded-lg px-3 py-1.5 text-xs font-semibold" onClick={() => save(false)} disabled={!!draftError}>
                          {t("templates.save")}
                        </button>
                        {!tpl.is_default && (
                          <button type="button" className="border-outline-variant rounded-lg border px-3 py-1.5 text-xs font-semibold" onClick={() => save(true)}>
                            {t("templates.resetAction")}
                          </button>
                        )}
                        <button type="button" className="text-on-surface-variant px-3 py-1.5 text-xs font-semibold" onClick={() => setEditing(null)}>
                          {t("templates.cancel")}
                        </button>
                      </div>
                    </>
                  ) : (
                    <>
                      <p className="text-on-surface text-sm">{tpl.preview}</p>
                      <span className="text-on-surface-variant text-xs">
                        {t("templates.count", { characters: tpl.characters, segments: tpl.segments })}
                      </span>
                      <button
                        type="button"
                        className="text-primary self-start text-xs font-semibold"
                        onClick={() => {
                          setEditing({ event, language });
                          setDraft(tpl.body);
                          setDraftPreview(null);
                          setDraftError(null);
                        }}
                      >
                        {t("templates.edit")}
                      </button>
                    </>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
}

function LogTab({ setNotice }: { setNotice: (n: Notice) => void }) {
  const t = useTranslations("sms.platform");
  const tEvents = useTranslations("sms.platform.events");
  const tStatus = useTranslations("sms.platform.status");
  const { token } = useAccessToken();
  const [status, setStatus] = useState("");
  const query = useApiQuery<ApiListEnvelope<PlatformSmsNotification>>(
    `${BASE}/notifications?page_size=50${status ? `&status=${status}` : ""}`,
  );
  const rows = query.data?.data ?? [];
  const [retrying, setRetrying] = useState<string | null>(null);

  async function retry(id: string) {
    setRetrying(id);
    try {
      await apiMutate(`${BASE}/notifications/${id}/retry`, { accessToken: token, method: "POST" });
      setNotice({ tone: "success", text: t("log.retryQueued") });
      query.refetch();
    } catch (err) {
      setNotice({ tone: "error", text: errorText(err, t("genericError")) });
    } finally {
      setRetrying(null);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <FormField label={t("log.filter")}>
        <select className={cn(fieldClass, "max-w-xs")} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">{t("log.all")}</option>
          {["queued", "sent", "delivered", "failed", "rejected", "unknown", "not_sent"].map((s) => (
            <option key={s} value={s}>
              {tStatus(s)}
            </option>
          ))}
        </select>
      </FormField>
      <DataTable<PlatformSmsNotification>
        rows={rows}
        state={query.state === "loading" && !query.data ? "loading" : query.state === "error" ? "error" : rows.length === 0 ? "empty" : "success"}
        emptyState={{ icon: <BellRing size={28} />, title: t("log.emptyTitle"), description: t("log.emptyBody") }}
        errorState={{ title: t("loadError"), onRetry: query.refetch }}
        columns={[
          { key: "created", header: t("log.columns.created"), render: (r) => formatDateTime(r.created_at) },
          {
            key: "event",
            header: t("log.columns.event"),
            render: (r) => (r.event === "platform_test" ? t("log.testMessage") : tEvents(r.event)),
          },
          { key: "recipient", header: t("log.columns.recipient"), render: (r) => <span className="font-mono text-xs">{r.recipient_masked ?? "—"}</span> },
          {
            key: "tenant",
            header: t("log.columns.linked"),
            render: (r) =>
              r.subject_type === "withdrawal" ? (
                <span className="flex flex-col">
                  <span>{r.tenant_name ?? "—"}</span>
                  <span className="text-on-surface-variant font-mono text-[11px]">WD-{r.subject_id.replace(/-/g, "").slice(0, 8).toUpperCase()}</span>
                </span>
              ) : r.tenant_id ? (
                <Link className="text-primary" href={`/super-admin/tenants/${r.tenant_id}`}>
                  {r.tenant_name ?? "—"}
                </Link>
              ) : (
                "—"
              ),
          },
          { key: "sender", header: t("log.columns.sender"), render: (r) => <span className="font-mono text-xs">{r.sender_id ?? "—"}</span> },
          {
            key: "status",
            header: t("log.columns.status"),
            render: (r) => (
              <span className="flex flex-col gap-0.5">
                <StatusBadge variant={notificationVariant(r.status)} label={tStatus(r.status)} />
                {r.error_code && <span className="text-on-surface-variant font-mono text-[11px]">{r.error_code}</span>}
              </span>
            ),
          },
          { key: "sent", header: t("log.columns.sent"), render: (r) => (r.sent_at ? formatDateTime(r.sent_at) : "—") },
          { key: "delivered", header: t("log.columns.delivered"), render: (r) => (r.delivered_at ? formatDateTime(r.delivered_at) : "—") },
          { key: "reference", header: t("log.columns.reference"), render: (r) => <span className="font-mono text-[11px]">{r.provider_reference ?? "—"}</span> },
          {
            key: "actions",
            header: "",
            render: (r) =>
              r.can_retry ? (
                <button
                  type="button"
                  className="text-primary text-xs font-semibold disabled:opacity-60"
                  disabled={retrying !== null}
                  onClick={() => retry(r.id)}
                >
                  {retrying === r.id ? <Loader2 size={12} className="inline animate-spin" /> : t("log.retry")}
                </button>
              ) : null,
          },
        ]}
      />
    </div>
  );
}
