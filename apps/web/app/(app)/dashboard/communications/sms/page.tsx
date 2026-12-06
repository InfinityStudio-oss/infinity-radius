"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Info, Loader2, MessageSquare } from "lucide-react";
import {
  ConfirmationDialog,
  DataTable,
  ErrorState,
  FilterBar,
  FilterPill,
  LoadingSkeleton,
  PageHeader,
  StatusBadge,
  cn,
} from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import type { ApiEnvelope, ApiListEnvelope } from "@/lib/api-types";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";
import { queryString } from "@/lib/network";
import { normalizeTzPhone } from "@/lib/captive-portal/plans";
import { smsProviderName, smsSegments } from "@/lib/sms";
import { FormField, InfoBanner, KpiTile, NoticeBar, fieldClass } from "@/components/network/network-ui";
import { SmsGatewaysPanel } from "@/components/sms/sms-gateways-panel";

type Language = "en" | "sw";

interface SmsOverview {
  provider: { state: "disabled" | "not_configured" | "pending_test" | "ready"; provider_code: string | null; provider_name: string | null; sender_id: string | null };
  settings: { enabled: boolean; requested_sender_id: string | null; default_language: Language };
  events: { code: string; trigger: "automatic" | "manual" | "planned"; recipient: "customer" | "tenant"; placeholders: string[]; enabled: boolean }[];
  usage: { month_start: string; sent: number; delivered: number; failed: number; not_sent: number; segments: number };
  can_manage: boolean;
}

interface SmsTemplate {
  event: string;
  language: Language;
  body: string;
  is_default: boolean;
  placeholders: string[];
  preview: string;
  segments: number;
}

interface SmsMessage {
  id: string;
  event: string;
  language: string;
  recipient_masked: string;
  status: "queued" | "sent" | "delivered" | "failed" | "rejected" | "unknown" | "not_sent";
  provider: string;
  provider_reference: string | null;
  provider_status: string | null;
  error_code: string | null;
  segments: number;
  attempts: number;
  created_at: string;
  sent_at: string | null;
  delivered_at: string | null;
  sender_id?: string | null;
}

const TABS = ["overview", "providers", "send", "templates", "notifications", "log"] as const;
type Tab = (typeof TABS)[number];
type Notice = { tone: "success" | "error"; text: string } | null;

function messageStatusVariant(status: string) {
  return status === "delivered" || status === "sent"
    ? "success"
    : status === "failed" || status === "rejected"
      ? "danger"
      : status === "unknown" || status === "queued"
        ? "warning"
        : "neutral";
}

export default function SmsPage() {
  const t = useTranslations("sms");
  const { token } = useAccessToken();
  const overviewQuery = useApiQuery<ApiEnvelope<SmsOverview>>("/api/v1/sms");
  const [tab, setTab] = useState<Tab>("overview");
  const [notice, setNotice] = useState<Notice>(null);
  const overview = overviewQuery.data?.data ?? null;

  if (!overview) {
    return (
      <div className="flex flex-col gap-5">
        <PageHeader title={t("title")} description={t("description")} />
        {overviewQuery.state === "error" ? (
          <ErrorState
            title={t("loadError")}
            description={overviewQuery.error?.status === 403 ? t("noAccess") : overviewQuery.error?.message}
            onRetry={overviewQuery.refetch}
          />
        ) : (
          <LoadingSkeleton className="h-72 w-full rounded-2xl" />
        )}
      </div>
    );
  }

  const tabs = overview.can_manage ? TABS : (["overview", "providers", "templates", "log"] as const);
  const provider = overview.provider;
  const providerName = provider.provider_name ?? provider.provider_code ?? "SMS";

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={<StatusBadge variant={provider.state === "ready" ? "success" : provider.state === "disabled" ? "neutral" : "warning"} label={t(`provider.${provider.state}`)} />}
      />
      <NoticeBar notice={notice} />

      <div role="tablist" className="border-outline-variant/40 flex gap-1 overflow-x-auto border-b">
        {tabs.map((key) => (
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

      {tab === "overview" && (
        <div className="flex flex-col gap-4">
          <InfoBanner icon={<Info size={16} />} title={t("provider.title")} tone={provider.state === "ready" ? "info" : "warning"}>
            {provider.state === "ready"
              ? t("provider.readyBody", { provider: providerName, sender: provider.sender_id ?? t("provider.noSender") })
              : provider.state === "pending_test"
                ? t("provider.pendingTestBody", { provider: providerName })
                : provider.state === "disabled"
                  ? t("provider.disabledBody")
                  : t("provider.notConfiguredBody")}
          </InfoBanner>
          <div>
            <h2 className="text-on-surface mb-2 text-sm font-bold">{t("usage.title")}</h2>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
              <KpiTile label={t("usage.sent")} value={overview.usage.sent} />
              <KpiTile label={t("usage.delivered")} value={overview.usage.delivered} tone="success" />
              <KpiTile label={t("usage.failed")} value={overview.usage.failed} tone={overview.usage.failed ? "danger" : "default"} />
              <KpiTile label={t("usage.notSent")} value={overview.usage.not_sent} />
              <KpiTile label={t("usage.segments")} value={overview.usage.segments} />
            </div>
          </div>
        </div>
      )}

      {tab === "providers" && <SmsGatewaysPanel onChanged={overviewQuery.refetch} />}

      {tab === "send" && overview.can_manage && (
        <SendPanel overview={overview} token={token} onNotice={setNotice} onSent={overviewQuery.refetch} />
      )}

      {tab === "templates" && <TemplatesPanel canManage={overview.can_manage} token={token} onNotice={setNotice} />}

      {tab === "notifications" && overview.can_manage && (
        <NotificationsPanel
          overview={overview}
          token={token}
          onNotice={setNotice}
          onSaved={overviewQuery.refetch}
        />
      )}

      {tab === "log" && <DeliveryLog />}
    </div>
  );
}

function SendPanel({
  overview,
  token,
  onNotice,
  onSent,
}: {
  overview: SmsOverview;
  token: string | null;
  onNotice: (notice: Notice) => void;
  onSent: () => void;
}) {
  const t = useTranslations("sms");
  const [event, setEvent] = useState<"network_notice" | "support_update">("network_notice");
  const [language, setLanguage] = useState<Language>(overview.settings.default_language);
  const [message, setMessage] = useState("");
  const [recipientsText, setRecipientsText] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [consent, setConsent] = useState(false);
  const [sending, setSending] = useState(false);

  const recipients = recipientsText
    .split(/[\n,;]+/)
    .map((r) => r.trim())
    .filter(Boolean);
  const invalid = recipients.filter((r) => !normalizeTzPhone(r));
  const blocked =
    !overview.settings.enabled
      ? t("settings.enabledHint")
      : overview.provider.state !== "ready"
        ? t(`provider.${overview.provider.state}`)
        : null;

  async function send() {
    setSending(true);
    onNotice(null);
    try {
      const result = await apiMutate<ApiEnvelope<{ queued: number; sent: number; failed: number }>>("/api/v1/sms/send", {
        accessToken: token,
        body: { event, language, message: message.trim(), recipients, consent_confirmed: consent },
      });
      onNotice({ tone: "success", text: t("send.result", result.data) });
      setMessage("");
      setRecipientsText("");
      onSent();
    } catch (err) {
      onNotice({
        tone: "error",
        text: err instanceof ApiClientError ? (err.status === 429 ? t("send.rateLimited") : err.message) : t("genericError"),
      });
    } finally {
      setSending(false);
      setConfirm(false);
    }
  }

  return (
    <div className="bg-surface-container-lowest border-outline-variant/30 flex max-w-2xl flex-col gap-4 rounded-2xl border p-5">
      {blocked && (
        <InfoBanner icon={<Info size={16} />} tone="warning">
          {t("send.unavailable", { reason: blocked })}
        </InfoBanner>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label={t("send.type")}>
          <select className={fieldClass} value={event} onChange={(e) => setEvent(e.target.value as typeof event)}>
            <option value="network_notice">{t("events.network_notice")}</option>
            <option value="support_update">{t("events.support_update")}</option>
          </select>
        </FormField>
        <FormField label={t("send.language")}>
          <select className={fieldClass} value={language} onChange={(e) => setLanguage(e.target.value as Language)}>
            <option value="en">English</option>
            <option value="sw">Kiswahili</option>
          </select>
        </FormField>
      </div>
      <FormField label={t("send.message")} hint={t("send.segments", { segments: smsSegments(message) })}>
        <textarea rows={4} maxLength={300} className={fieldClass} value={message} onChange={(e) => setMessage(e.target.value)} />
      </FormField>
      <FormField label={t("send.recipients")} hint={t("send.recipientsHint")}>
        <textarea
          rows={4}
          className={cn(fieldClass, "font-mono")}
          value={recipientsText}
          onChange={(e) => setRecipientsText(e.target.value)}
          placeholder={"0712 345 678\n0754 000 111"}
        />
      </FormField>
      <div className="text-on-surface-variant flex flex-wrap gap-3 text-xs">
        <span>{t("send.count", { count: recipients.length })}</span>
        {invalid.length > 0 && <span className="text-red-600">{invalid.slice(0, 3).join(", ")}</span>}
      </div>
      <label className="text-on-surface flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-0.5" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
        <span>{t("send.consent")}</span>
      </label>
      <div>
        <button
          type="button"
          disabled={
            Boolean(blocked) ||
            sending ||
            !consent ||
            !message.trim() ||
            recipients.length === 0 ||
            recipients.length > 50 ||
            invalid.length > 0
          }
          onClick={() => setConfirm(true)}
          className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
        >
          {t("send.submit")}
        </button>
      </div>
      <ConfirmationDialog
        open={confirm}
        onOpenChange={setConfirm}
        title={t("send.confirmTitle", { count: recipients.length })}
        description={t("send.confirmBody")}
        confirmLabel={t("send.submit")}
        busy={sending}
        onConfirm={() => void send()}
      />
    </div>
  );
}

function TemplatesPanel({
  canManage,
  token,
  onNotice,
}: {
  canManage: boolean;
  token: string | null;
  onNotice: (notice: Notice) => void;
}) {
  const t = useTranslations("sms");
  const query = useApiQuery<ApiEnvelope<SmsTemplate[]>>("/api/v1/sms/templates");
  const [selected, setSelected] = useState<{ event: string; language: Language } | null>(null);
  const [body, setBody] = useState("");
  const [preview, setPreview] = useState<{ preview: string; segments: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const templates = query.data?.data ?? null;

  if (!templates) {
    return query.state === "error" ? (
      <ErrorState title={t("loadError")} description={query.error?.message} onRetry={query.refetch} />
    ) : (
      <LoadingSkeleton className="h-60 w-full rounded-2xl" />
    );
  }

  const current =
    templates.find((tpl) => tpl.event === selected?.event && tpl.language === selected?.language) ?? templates[0] ?? null;

  function choose(tpl: SmsTemplate) {
    setSelected({ event: tpl.event, language: tpl.language });
    setBody(tpl.body);
    setPreview({ preview: tpl.preview, segments: tpl.segments });
  }

  async function run(kind: "preview" | "save" | "reset") {
    if (!current) return;
    setBusy(true);
    onNotice(null);
    try {
      if (kind === "preview") {
        const result = await apiMutate<ApiEnvelope<{ preview: string; segments: number }>>("/api/v1/sms/templates/preview", {
          accessToken: token,
          body: { event: current.event, body },
        });
        setPreview(result.data);
      } else {
        const path = `/api/v1/sms/templates/${current.event}/${current.language}`;
        const result = await apiMutate<ApiEnvelope<SmsTemplate[]>>(path, {
          accessToken: token,
          method: kind === "save" ? "PUT" : "DELETE",
          body: kind === "save" ? { body } : undefined,
        });
        const updated = result.data.find((tpl) => tpl.event === current.event && tpl.language === current.language);
        if (updated) choose(updated);
        onNotice({ tone: "success", text: t(kind === "save" ? "templates.saved" : "templates.resetDone") });
        query.refetch();
      }
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof ApiClientError ? err.message : t("genericError") });
    } finally {
      setBusy(false);
    }
  }

  const editing = current && selected ? body : (current?.body ?? "");
  const shownPreview = selected ? preview : current ? { preview: current.preview, segments: current.segments } : null;

  return (
    <div className="flex flex-col gap-3">
      <p className="text-on-surface-variant text-sm">{t("templates.intro")}</p>
      <div className="grid gap-4 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <ul className="bg-surface-container-lowest border-outline-variant/30 divide-outline-variant/30 divide-y rounded-2xl border">
          {templates.map((tpl) => {
            const active = current?.event === tpl.event && current.language === tpl.language;
            return (
              <li key={`${tpl.event}-${tpl.language}`}>
                <button
                  type="button"
                  onClick={() => choose(tpl)}
                  className={cn("flex w-full items-center justify-between gap-2 px-4 py-2.5 text-left text-sm", active && "bg-primary/10")}
                >
                  <span className={cn("font-medium", active ? "text-primary" : "text-on-surface")}>
                    {t(`events.${tpl.event}`)} <span className="text-on-surface-variant uppercase">· {tpl.language}</span>
                  </span>
                  {!tpl.is_default && <StatusBadge variant="neutral" label={t("templates.custom")} />}
                </button>
              </li>
            );
          })}
        </ul>
        {current && (
          <div className="bg-surface-container-lowest border-outline-variant/30 flex flex-col gap-3 rounded-2xl border p-5">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-on-surface-variant text-xs font-semibold">{t("templates.placeholders")}:</span>
              {current.placeholders.map((p) => (
                <code key={p} className="bg-surface-container-low rounded px-1.5 py-0.5 text-xs">{`{${p}}`}</code>
              ))}
            </div>
            <textarea
              rows={5}
              maxLength={1000}
              disabled={!canManage}
              className={fieldClass}
              value={editing}
              onChange={(e) => {
                if (!selected) setSelected({ event: current.event, language: current.language });
                setBody(e.target.value);
              }}
            />
            {shownPreview && (
              <div className="bg-surface-container-low rounded-xl p-3">
                <p className="text-on-surface-variant mb-1 text-xs font-semibold">
                  {t("templates.preview")} · {t("templates.segments", { segments: shownPreview.segments })}
                </p>
                <p className="text-on-surface whitespace-pre-wrap text-sm">{shownPreview.preview}</p>
              </div>
            )}
            {canManage && (
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={busy} onClick={() => void run("preview")} className="border-outline-variant/60 rounded-lg border px-3 py-2 text-sm font-semibold">
                  {t("templates.preview")}
                </button>
                <button type="button" disabled={busy} onClick={() => void run("save")} className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50">
                  {busy && <Loader2 size={14} className="mr-1 inline animate-spin" />}
                  {t("templates.save")}
                </button>
                {!current.is_default && (
                  <button type="button" disabled={busy} onClick={() => void run("reset")} className="text-on-surface-variant px-3 py-2 text-sm font-semibold">
                    {t("templates.reset")}
                  </button>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function NotificationsPanel({
  overview,
  token,
  onNotice,
  onSaved,
}: {
  overview: SmsOverview;
  token: string | null;
  onNotice: (notice: Notice) => void;
  onSaved: () => void;
}) {
  const t = useTranslations("sms");
  const [enabled, setEnabled] = useState(overview.settings.enabled);
  const [senderId, setSenderId] = useState(overview.settings.requested_sender_id ?? "");
  const [language, setLanguage] = useState<Language>(overview.settings.default_language);
  const [events, setEvents] = useState<Record<string, boolean>>(
    Object.fromEntries(overview.events.map((e) => [e.code, e.enabled])),
  );
  const [saving, setSaving] = useState(false);

  async function save() {
    setSaving(true);
    onNotice(null);
    try {
      await apiMutate("/api/v1/sms/settings", {
        accessToken: token,
        method: "PUT",
        body: { enabled, requested_sender_id: senderId.trim() || null, default_language: language, events },
      });
      onNotice({ tone: "success", text: t("settings.saved") });
      onSaved();
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof ApiClientError ? err.message : t("genericError") });
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="flex max-w-3xl flex-col gap-4">
      <div className="bg-surface-container-lowest border-outline-variant/30 flex flex-col gap-4 rounded-2xl border p-5">
        <label className="flex items-start justify-between gap-3">
          <span>
            <span className="text-on-surface block text-sm font-semibold">{t("settings.enabled")}</span>
            <span className="text-on-surface-variant text-xs">{t("settings.enabledHint")}</span>
          </span>
          <input type="checkbox" className="mt-1 h-4 w-4" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
        </label>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label={t("settings.senderId")} hint={t("settings.senderIdHint")}>
            <input maxLength={11} className={cn(fieldClass, "font-mono")} value={senderId} onChange={(e) => setSenderId(e.target.value)} />
          </FormField>
          <FormField label={t("settings.defaultLanguage")}>
            <select className={fieldClass} value={language} onChange={(e) => setLanguage(e.target.value as Language)}>
              <option value="sw">Kiswahili</option>
              <option value="en">English</option>
            </select>
          </FormField>
        </div>
      </div>

      <div className="bg-surface-container-lowest border-outline-variant/30 rounded-2xl border">
        <p className="text-on-surface-variant border-outline-variant/30 border-b px-5 py-3 text-sm">{t("notifications.intro")}</p>
        <ul className="divide-outline-variant/30 divide-y">
          {overview.events.map((e) => (
            <li key={e.code} className="flex items-center justify-between gap-3 px-5 py-3">
              <div className="min-w-0">
                <p className="text-on-surface text-sm font-semibold">{t(`events.${e.code}`)}</p>
                <p className="text-on-surface-variant text-xs">
                  {t(`recipient.${e.recipient}`)} · {t(`trigger.${e.trigger}`)}
                </p>
              </div>
              {e.trigger === "planned" ? (
                <StatusBadge variant="neutral" label={t("notifications.plannedNote")} />
              ) : (
                <input
                  type="checkbox"
                  aria-label={t(`events.${e.code}`)}
                  className="h-4 w-4"
                  checked={events[e.code] ?? false}
                  onChange={(ev) => setEvents((prev) => ({ ...prev, [e.code]: ev.target.checked }))}
                />
              )}
            </li>
          ))}
        </ul>
      </div>
      <div>
        <button type="button" disabled={saving} onClick={() => void save()} className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50">
          {saving && <Loader2 size={14} className="mr-1 inline animate-spin" />}
          {t("settings.save")}
        </button>
      </div>
    </div>
  );
}

function DeliveryLog() {
  const t = useTranslations("sms");
  const [status, setStatus] = useState<"" | SmsMessage["status"]>("");
  const query = useApiQuery<ApiListEnvelope<SmsMessage>>(`/api/v1/sms/messages${queryString({ status, page_size: 50 })}`);
  const rows = query.data?.data ?? [];

  return (
    <div className="flex flex-col gap-3">
      <FilterBar>
        <FilterPill active={status === ""} onClick={() => setStatus("")}>
          {t("log.all")}
        </FilterPill>
        {(["sent", "delivered", "failed", "rejected", "unknown", "not_sent"] as const).map((s) => (
          <FilterPill key={s} active={status === s} onClick={() => setStatus(s)}>
            {t(`log.status.${s}`)}
          </FilterPill>
        ))}
      </FilterBar>
      <DataTable<SmsMessage>
        rows={rows}
        state={query.state === "loading" ? "loading" : query.state === "error" ? "error" : rows.length === 0 ? "empty" : "success"}
        emptyState={{ icon: <MessageSquare size={28} />, title: t("log.emptyTitle"), description: status ? undefined : t("log.emptyBody") }}
        errorState={{ title: t("loadError"), onRetry: query.refetch }}
        columns={[
          { key: "event", header: t("log.columns.event"), render: (m) => (t.has(`events.${m.event}`) ? t(`events.${m.event}`) : m.event) },
          { key: "recipient", header: t("log.columns.recipient"), render: (m) => <span className="font-mono text-xs">{m.recipient_masked}</span> },
          {
            key: "status",
            header: t("log.columns.status"),
            render: (m) => (
              <span className="flex flex-col gap-0.5">
                <StatusBadge variant={messageStatusVariant(m.status)} label={t(`log.status.${m.status}`)} />
                {m.provider_status && <span className="text-on-surface-variant font-mono text-[11px]">{m.provider_status}</span>}
              </span>
            ),
          },
          {
            key: "error",
            header: t("log.columns.error"),
            render: (m) => (
              <span className="text-on-surface-variant text-xs">
                {m.error_code ? (t.has(`gateways.errors.${m.error_code}`) ? t(`gateways.errors.${m.error_code}`) : m.error_code) : "—"}
                {m.attempts > 1 && ` · ${t("log.attempts", { count: m.attempts })}`}
              </span>
            ),
          },
          { key: "segments", header: t("log.columns.segments"), align: "right", render: (m) => m.segments },
          { key: "provider", header: t("log.columns.provider"), render: (m) => smsProviderName(m.provider) },
          {
            key: "sender",
            header: t("log.columns.sender"),
            render: (m) => <span className="font-mono text-xs">{m.sender_id ?? "—"}</span>,
          },
          {
            key: "reference",
            header: t("log.columns.reference"),
            render: (m) =>
              m.provider_reference ? (
                <span className="font-mono text-[11px] break-all" title={m.provider_reference}>
                  {m.provider_reference.length > 14 ? `${m.provider_reference.slice(0, 8)}…${m.provider_reference.slice(-4)}` : m.provider_reference}
                </span>
              ) : (
                "—"
              ),
          },
          { key: "created", header: t("log.columns.created"), render: (m) => formatDateTime(m.sent_at ?? m.created_at) },
          {
            key: "delivered",
            header: t("log.columns.delivered"),
            render: (m) => (m.delivered_at ? formatDateTime(m.delivered_at) : "—"),
          },
        ]}
      />
    </div>
  );
}
