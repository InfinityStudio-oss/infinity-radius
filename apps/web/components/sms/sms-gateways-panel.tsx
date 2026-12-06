"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { ExternalLink, Info, KeyRound, Loader2, MessageSquareText, Send, ShieldCheck, Star } from "lucide-react";
import { ConfirmationDialog, ErrorState, LoadingSkeleton, StatusBadge, cn } from "@infinity-radius/ui";
import { ApiClientError, apiFetch, apiMutate } from "@/lib/api-client";
import type { ApiEnvelope } from "@/lib/api-types";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";
import { normalizeTzPhone } from "@/lib/captive-portal/plans";
import { smsProviderState } from "@/lib/sms";
import { FormField, InfoBanner, Modal, NoticeBar, fieldClass } from "@/components/network/network-ui";

export type SmsAvailability = "available" | "beta" | "coming_soon";

export interface SmsCatalogItem {
  code: string;
  name: string;
  availability: SmsAvailability;
  website: string | null;
  docs_url: string | null;
  note: string;
  country?: string | null;
  capabilities?: string[];
  connectable: boolean;
  supports_test_environment: boolean;
  supports_delivery_webhook: boolean;
  credential_fields: { key: string; secret: boolean; required: boolean }[];
}

export interface SmsGateway {
  id: string;
  provider: string;
  display_name: string;
  sender_id: string;
  environment: "live" | "test";
  status: "pending_test" | "active" | "disabled" | "failed";
  is_default: boolean;
  credential_hints: Record<string, string | null>;
  credentials_updated_at: string | null;
  last_verified_at: string | null;
  last_test_at: string | null;
  last_error: string | null;
  created_at: string;
  webhook_url: string | null;
  stats?: { sent_30d: number; delivered_30d: number; failed_30d: number; last_message_at: string | null } | null;
}

/** The test SMS text, mirroring TEST_MESSAGES in app/services/sms_gateways.py. */
export function testMessagePreview(providerName: string, language: "en" | "sw"): string {
  return language === "sw"
    ? `Jaribio la SMS la Infinity Billing. Muunganisho wa ${providerName} unafanya kazi.`
    : `Infinity Billing SMS test. Your ${providerName} integration is working.`;
}

interface GatewaysOverview {
  catalog: SmsCatalogItem[];
  gateways: SmsGateway[];
  credential_storage_available: boolean;
  sms_enabled: boolean;
  can_manage: boolean;
}

type Notice = { tone: "success" | "error"; text: string } | null;

const STATUS_VARIANT = {
  active: "success",
  pending_test: "warning",
  failed: "danger",
  disabled: "neutral",
} as const;

const SENDER_ID = /^[A-Za-z0-9][A-Za-z0-9 .-]{2,10}$/;

/**
 * Each tenant connects ITS OWN SMS provider account. Credentials are
 * write-only: they are typed here, sent once to the API, sealed there, and
 * never shown again (only masked hints come back). Connecting never sends
 * a message — the gateway becomes active only after an explicit test SMS
 * to a number the tenant chooses.
 */
export function SmsGatewaysPanel({ onChanged }: { onChanged?: () => void }) {
  const t = useTranslations("sms.gateways");
  const { token } = useAccessToken();
  const query = useApiQuery<ApiEnvelope<GatewaysOverview>>("/api/v1/sms/gateways");
  const [connecting, setConnecting] = useState<SmsCatalogItem | null>(null);
  const [replacing, setReplacing] = useState<SmsGateway | null>(null);
  const [testing, setTesting] = useState<SmsGateway | null>(null);
  const [changingSender, setChangingSender] = useState<SmsGateway | null>(null);
  const [disconnecting, setDisconnecting] = useState<SmsGateway | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [balances, setBalances] = useState<Record<string, string>>({});

  const data = query.data?.data ?? null;
  if (!data) {
    return query.state === "error" ? (
      <ErrorState title={t("loadError")} description={query.error?.message} onRetry={query.refetch} />
    ) : (
      <LoadingSkeleton className="h-60 w-full rounded-2xl" />
    );
  }

  const byCode = Object.fromEntries(data.catalog.map((p) => [p.code, p]));

  function refresh() {
    query.refetch();
    onChanged?.();
  }

  function errorText(code: string): string {
    return t.has(`errors.${code}`) ? t(`errors.${code}`) : code;
  }

  async function act(gateway: SmsGateway, action: "default" | "disable" | "disconnect" | "balance" | "verify") {
    setBusy(`${gateway.id}:${action}`);
    setNotice(null);
    try {
      if (action === "balance") {
        const result = await apiFetchBalance(gateway.id, token);
        setBalances((b) => ({ ...b, [gateway.id]: result }));
        return;
      }
      if (action === "disconnect") {
        await apiMutate(`/api/v1/sms/gateways/${gateway.id}`, { accessToken: token, method: "DELETE" });
        setNotice({ tone: "success", text: t("disconnected", { name: gateway.display_name }) });
      } else if (action === "verify") {
        const result = await apiMutate<ApiEnvelope<SmsGateway>>(`/api/v1/sms/gateways/${gateway.id}/verify`, { accessToken: token });
        const error = result.data.last_error;
        setNotice(error ? { tone: "error", text: t("verifyFailed", { error: errorText(error) }) } : { tone: "success", text: t("verifyOk") });
      } else {
        await apiMutate(`/api/v1/sms/gateways/${gateway.id}/${action}`, { accessToken: token });
        setNotice({ tone: "success", text: t(action === "default" ? "defaultSet" : "disabledDone") });
      }
      refresh();
    } catch (err) {
      setNotice({ tone: "error", text: err instanceof ApiClientError ? err.message : t("genericError") });
    } finally {
      setBusy(null);
      setDisconnecting(null);
    }
  }

  async function apiFetchBalance(id: string, accessToken: string | null): Promise<string> {
    const result = await apiFetch<ApiEnvelope<{ available: boolean; display: string | null; error_code: string | null }>>(
      `/api/v1/sms/gateways/${id}/balance`,
      { accessToken },
    );
    return result.data.display ?? t("balanceUnavailable");
  }

  return (
    <div className="flex flex-col gap-5">
      <NoticeBar notice={notice} />
      {!data.sms_enabled && (
        <InfoBanner icon={<Info size={16} />} tone="warning" title={t("platformOffTitle")}>
          {t("platformOff")}
        </InfoBanner>
      )}
      {data.can_manage && !data.credential_storage_available && (
        <InfoBanner icon={<KeyRound size={16} />} tone="warning" title={t("storageOffTitle")}>
          {t("storageOff")}
        </InfoBanner>
      )}

      <section aria-labelledby="sms-connected">
        <h2 id="sms-connected" className="text-on-surface mb-2 text-sm font-bold">
          {t("connectedTitle")}
        </h2>
        {data.gateways.length === 0 ? (
          <p className="text-on-surface-variant bg-surface-container-low rounded-xl px-4 py-3 text-sm">{t("noneConnected")}</p>
        ) : (
          <ul className="flex flex-col gap-3">
            {data.gateways.map((g) => (
              <li
                key={g.id}
                data-testid="sms-gateway"
                className="bg-surface-container-lowest border-outline-variant/30 flex flex-col gap-3 rounded-2xl border p-4"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-on-surface text-sm font-bold">{g.display_name}</span>
                  <StatusBadge variant={STATUS_VARIANT[g.status]} label={t(`status.${g.status}`)} />
                  {g.is_default && (
                    <span className="bg-primary/10 text-primary inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold">
                      <Star size={12} aria-hidden="true" /> {t("default")}
                    </span>
                  )}
                  {g.environment === "test" && (
                    <span className="bg-surface-container text-on-surface-variant rounded-full px-2 py-0.5 text-xs">{t("testMode")}</span>
                  )}
                </div>
                <dl className="text-on-surface-variant grid grid-cols-1 gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
                  <div>
                    <dt className="inline">{t("senderId")}: </dt>
                    <dd className="text-on-surface inline font-mono">{g.sender_id}</dd>
                  </div>
                  <div>
                    <dt className="inline">{t("credentials")}: </dt>
                    <dd className="inline">
                      {Object.entries(g.credential_hints)
                        .map(([k, v]) => `${t.has(`fields.${k}`) ? t(`fields.${k}`) : k}: ${v ? `${t("configured")} ${v}` : t("notSet")}`)
                        .join(" · ")}
                    </dd>
                  </div>
                  <div>
                    <dt className="inline">{t("lastVerified")}: </dt>
                    <dd className="inline">{g.last_verified_at ? formatDateTime(g.last_verified_at) : "—"}</dd>
                  </div>
                  <div>
                    <dt className="inline">{t("lastTest")}: </dt>
                    <dd className="inline">{g.last_test_at ? formatDateTime(g.last_test_at) : "—"}</dd>
                  </div>
                  {g.last_error && (
                    <div className="text-red-600 sm:col-span-2">
                      <dt className="inline">{t("lastError")}: </dt>
                      <dd className="inline">{errorText(g.last_error)}</dd>
                    </div>
                  )}
                  {g.stats && (
                    <div className="sm:col-span-2" data-testid="sms-gateway-stats">
                      <dt className="inline">{t("stats.label")}: </dt>
                      <dd className="text-on-surface inline">
                        {t("stats.summary", { sent: g.stats.sent_30d, delivered: g.stats.delivered_30d, failed: g.stats.failed_30d })}
                        {g.stats.sent_30d > 0 &&
                          ` · ${t("stats.rate", { rate: Math.round((g.stats.delivered_30d / g.stats.sent_30d) * 100) })}`}
                      </dd>
                    </div>
                  )}
                  {balances[g.id] && (
                    <div>
                      <dt className="inline">{t("balance")}: </dt>
                      <dd className="text-on-surface inline">{balances[g.id]}</dd>
                    </div>
                  )}
                  {g.webhook_url && (
                    <div className="sm:col-span-2">
                      <dt className="inline">{t("webhookUrl")}: </dt>
                      <dd className="inline break-all font-mono">{g.webhook_url}</dd>
                    </div>
                  )}
                  {"webhook_secret" in g.credential_hints && (
                    <div className="sm:col-span-2">
                      <dt className="inline">{t("webhookStatus")}: </dt>
                      <dd className="inline">{g.credential_hints.webhook_secret ? t("webhookSigned") : t("webhookNotSet")}</dd>
                    </div>
                  )}
                </dl>
                {t.has(`webhookHelp.${g.provider}`) && g.webhook_url && !g.credential_hints.webhook_secret && (
                  <p className="text-on-surface-variant text-xs">{t(`webhookHelp.${g.provider}`)}</p>
                )}
                {g.status === "pending_test" && (
                  <p className="text-xs text-amber-700 dark:text-amber-300">{g.last_verified_at ? t("verifiedNeedsTest") : t("needsTest")}</p>
                )}
                {byCode[g.provider]?.docs_url && (
                  <a
                    href={byCode[g.provider]!.docs_url!}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="text-primary inline-flex w-fit items-center gap-1 text-xs font-semibold hover:underline"
                  >
                    {t("docs")} <ExternalLink size={12} aria-hidden="true" />
                  </a>
                )}
                {data.can_manage && (
                  <div className="flex flex-wrap gap-2">
                    <ActionButton icon={<Send size={14} />} onClick={() => setTesting(g)}>
                      {t("actions.test")}
                    </ActionButton>
                    {!g.is_default && g.status === "active" && (
                      <ActionButton busy={busy === `${g.id}:default`} onClick={() => void act(g, "default")}>
                        {t("actions.setDefault")}
                      </ActionButton>
                    )}
                    <ActionButton icon={<ShieldCheck size={14} />} busy={busy === `${g.id}:verify`} onClick={() => void act(g, "verify")}>
                      {t("actions.verify")}
                    </ActionButton>
                    <ActionButton onClick={() => setChangingSender(g)}>{t("actions.changeSender")}</ActionButton>
                    <ActionButton onClick={() => setReplacing(g)}>{t("actions.replace")}</ActionButton>
                    <ActionButton busy={busy === `${g.id}:balance`} onClick={() => void act(g, "balance")}>
                      {t("actions.balance")}
                    </ActionButton>
                    {g.status !== "disabled" && (
                      <ActionButton busy={busy === `${g.id}:disable`} onClick={() => void act(g, "disable")}>
                        {t("actions.disable")}
                      </ActionButton>
                    )}
                    <ActionButton danger onClick={() => setDisconnecting(g)}>
                      {t("actions.disconnect")}
                    </ActionButton>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="sms-catalog">
        <h2 id="sms-catalog" className="text-on-surface mb-2 text-sm font-bold">
          {t("catalogTitle")}
        </h2>
        <ul className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
          {data.catalog.map((p) => {
            const canConnect = data.can_manage && p.connectable && data.credential_storage_available;
            const state = smsProviderState(data.gateways.filter((g) => g.provider === p.code).map((g) => g.status));
            return (
              <li key={p.code} data-testid="sms-provider" data-availability={p.availability}>
                <button
                  type="button"
                  disabled={!canConnect}
                  onClick={() => setConnecting(p)}
                  aria-label={canConnect ? t("connectAria", { name: p.name }) : `${p.name}: ${t(`availability.${p.availability}`)}`}
                  className={cn(
                    "border-outline-variant/40 bg-surface-container-lowest flex h-full w-full flex-col gap-2 rounded-2xl border p-4 text-left transition-colors",
                    canConnect ? "hover:border-primary/60 focus-visible:ring-primary outline-none focus-visible:ring-2" : "cursor-default opacity-80",
                  )}
                >
                  <span className="flex items-center gap-2">
                    <span className="bg-primary/10 text-primary flex h-9 w-9 shrink-0 items-center justify-center rounded-xl">
                      <MessageSquareText size={18} aria-hidden="true" />
                    </span>
                    <span className="text-on-surface text-sm font-bold">{p.name}</span>
                    <StatusBadge
                      variant={p.availability === "available" ? "success" : p.availability === "beta" ? "pending" : "neutral"}
                      label={t(`availability.${p.availability}`)}
                    />
                  </span>
                  <span className="text-on-surface-variant text-xs">
                    {t.has(`providerNotes.${p.code}`) ? t(`providerNotes.${p.code}`) : p.note}
                  </span>
                  {(p.country || (p.capabilities ?? []).length > 0) && (
                    <span className="flex flex-wrap gap-1" data-testid="sms-capabilities">
                      {p.country && (
                        <span className="bg-surface-container text-on-surface-variant rounded-full px-2 py-0.5 text-[11px]">
                          {t.has(`countries.${p.country}`) ? t(`countries.${p.country}`) : p.country}
                        </span>
                      )}
                      {(p.capabilities ?? []).map((c) => (
                        <span key={c} className="bg-primary/5 text-primary rounded-full px-2 py-0.5 text-[11px]">
                          {t.has(`capabilities.${c}`) ? t(`capabilities.${c}`) : c}
                        </span>
                      ))}
                    </span>
                  )}
                  {p.connectable && (
                    <span className="text-on-surface-variant text-xs" data-testid="sms-provider-state">
                      {t(`providerState.${state}`)}
                    </span>
                  )}
                  {p.connectable && (
                    <span className="text-primary text-xs font-semibold">{data.can_manage ? t("connect") : t("viewOnly")}</span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      </section>

      {connecting && (
        <ConnectModal
          provider={connecting}
          token={token}
          onClose={() => setConnecting(null)}
          onDone={(gateway, verified) => {
            setConnecting(null);
            setNotice(
              verified
                ? { tone: "success", text: t("connectedNeedsTest", { name: gateway.display_name }) }
                : { tone: "error", text: t("connectedButFailed", { error: gateway.last_error ?? "" }) },
            );
            refresh();
            if (verified) setTesting(gateway);
          }}
        />
      )}
      {replacing && byCode[replacing.provider] && (
        <ConnectModal
          provider={byCode[replacing.provider]!}
          replace={replacing}
          token={token}
          onClose={() => setReplacing(null)}
          onDone={(gateway) => {
            setReplacing(null);
            setNotice({ tone: "success", text: t("replaced", { name: gateway.display_name }) });
            refresh();
          }}
        />
      )}
      {changingSender && (
        <SenderModal
          gateway={changingSender}
          token={token}
          onClose={() => setChangingSender(null)}
          onDone={(gateway) => {
            setChangingSender(null);
            setNotice(
              gateway.last_error
                ? { tone: "error", text: t("verifyFailed", { error: errorText(gateway.last_error) }) }
                : { tone: "success", text: t("senderChanged", { sender: gateway.sender_id }) },
            );
            refresh();
          }}
        />
      )}
      {testing && (
        <TestModal
          gateway={testing}
          providerName={byCode[testing.provider]?.name ?? testing.display_name}
          token={token}
          onClose={() => setTesting(null)}
          onDone={(ok, text) => {
            setTesting(null);
            setNotice({ tone: ok ? "success" : "error", text });
            refresh();
          }}
        />
      )}
      <ConfirmationDialog
        open={disconnecting !== null}
        onOpenChange={(open) => !open && setDisconnecting(null)}
        title={t("disconnectTitle", { name: disconnecting?.display_name ?? "" })}
        description={t("disconnectBody")}
        confirmLabel={t("actions.disconnect")}
        destructive
        busy={busy?.endsWith(":disconnect") ?? false}
        onConfirm={() => disconnecting && void act(disconnecting, "disconnect")}
      />
    </div>
  );
}

function ActionButton({
  children,
  onClick,
  busy,
  danger,
  icon,
}: {
  children: React.ReactNode;
  onClick: () => void;
  busy?: boolean;
  danger?: boolean;
  icon?: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold disabled:opacity-60",
        danger
          ? "border-red-500/40 text-red-600 hover:bg-red-500/10"
          : "border-outline-variant/60 text-on-surface hover:bg-surface-container",
      )}
    >
      {busy ? <Loader2 size={14} className="animate-spin" aria-hidden="true" /> : icon}
      {children}
    </button>
  );
}

function ConnectModal({
  provider,
  replace,
  token,
  onClose,
  onDone,
}: {
  provider: SmsCatalogItem;
  replace?: SmsGateway;
  token: string | null;
  onClose: () => void;
  onDone: (gateway: SmsGateway, verified: boolean) => void;
}) {
  const t = useTranslations("sms.gateways");
  const [sender, setSender] = useState(replace?.sender_id ?? "");
  const [name, setName] = useState("");
  const [environment, setEnvironment] = useState<"live" | "test">("live");
  const [values, setValues] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // When replacing, a blank field keeps its stored value.
  const missing = !replace && provider.credential_fields.some((f) => f.required && !(values[f.key] ?? "").trim());
  const senderOk = SENDER_ID.test(sender.trim());

  async function submit() {
    setSaving(true);
    setError(null);
    const credentials = Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim()));
    try {
      const result = replace
        ? await apiMutate<ApiEnvelope<SmsGateway>>(`/api/v1/sms/gateways/${replace.id}/credentials`, {
            accessToken: token,
            method: "PUT",
            body: { credentials, sender_id: sender.trim() },
          })
        : await apiMutate<ApiEnvelope<SmsGateway>>("/api/v1/sms/gateways", {
            accessToken: token,
            body: {
              provider: provider.code,
              display_name: name.trim() || null,
              sender_id: sender.trim(),
              environment,
              credentials,
            },
          });
      // Wipe the typed secrets from memory as soon as they are sent.
      setValues({});
      onDone(result.data, result.data.status !== "failed");
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : t("genericError"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      open
      title={replace ? t("replaceTitle", { name: replace.display_name }) : t("connectTitle", { name: provider.name })}
      onClose={onClose}
      closeLabel={t("close")}
    >
      <form
        className="flex flex-col gap-4"
        autoComplete="off"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        {provider.availability === "beta" && (
          <InfoBanner icon={<Info size={16} />} tone="info">
            {t("betaNote")}
          </InfoBanner>
        )}
        <p className="text-on-surface-variant text-xs">{t("secretsNote")}</p>
        {replace && <p className="text-on-surface-variant text-xs">{t("replaceKeepNote")}</p>}
        {!replace && (
          <FormField label={t("displayName")}>
            <input className={fieldClass} value={name} maxLength={60} placeholder={provider.name} onChange={(e) => setName(e.target.value)} />
          </FormField>
        )}
        <FormField label={t("senderId")} hint={t("senderIdHint")}>
          <input className={cn(fieldClass, "font-mono")} value={sender} maxLength={11} onChange={(e) => setSender(e.target.value)} />
        </FormField>
        {provider.credential_fields.map((f) => (
          <FormField
            key={f.key}
            label={`${t.has(`fields.${f.key}`) ? t(`fields.${f.key}`) : f.key}${f.required ? "" : ` (${t("optional")})`}`}
            hint={t.has(`fieldHints.${provider.code}.${f.key}`) ? t(`fieldHints.${provider.code}.${f.key}`) : undefined}
          >
            <input
              type={f.secret ? "password" : "text"}
              autoComplete="new-password"
              spellCheck={false}
              className={cn(fieldClass, "font-mono")}
              value={values[f.key] ?? ""}
              onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))}
            />
          </FormField>
        ))}
        {!replace && provider.supports_test_environment && (
          <FormField
            label={t("environment")}
            hint={t.has(`environmentHints.${provider.code}`) ? t(`environmentHints.${provider.code}`) : t("environmentHint")}
          >
            <select className={fieldClass} value={environment} onChange={(e) => setEnvironment(e.target.value as "live" | "test")}>
              <option value="live">{t("environments.live")}</option>
              <option value="test">{t("environments.test")}</option>
            </select>
          </FormField>
        )}
        {provider.docs_url && (
          <a
            href={provider.docs_url}
            target="_blank"
            rel="noreferrer noopener"
            className="text-primary inline-flex items-center gap-1 text-xs font-semibold hover:underline"
          >
            {t("docs")} <ExternalLink size={12} aria-hidden="true" />
          </a>
        )}
        {error && (
          <p role="alert" className="text-sm text-red-600">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="text-on-surface-variant rounded-lg px-4 py-2 text-sm font-semibold">
            {t("cancel")}
          </button>
          <button
            type="submit"
            disabled={saving || missing || !senderOk}
            className="bg-primary text-on-primary inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
          >
            {saving && <Loader2 size={14} className="animate-spin" aria-hidden="true" />}
            {replace ? t("saveCredentials") : t("connectSubmit")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function SenderModal({
  gateway,
  token,
  onClose,
  onDone,
}: {
  gateway: SmsGateway;
  token: string | null;
  onClose: () => void;
  onDone: (gateway: SmsGateway) => void;
}) {
  const t = useTranslations("sms.gateways");
  const [sender, setSender] = useState(gateway.sender_id);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ok = SENDER_ID.test(sender.trim()) && sender.trim() !== gateway.sender_id;

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const result = await apiMutate<ApiEnvelope<SmsGateway>>(`/api/v1/sms/gateways/${gateway.id}/sender`, {
        accessToken: token,
        method: "PUT",
        body: { sender_id: sender.trim() },
      });
      onDone(result.data);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : t("genericError"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal open title={t("senderTitle", { name: gateway.display_name })} onClose={onClose} closeLabel={t("close")}>
      <div className="flex flex-col gap-4">
        <p className="text-on-surface-variant text-sm">{t("senderBody")}</p>
        <FormField label={t("senderId")} hint={t("senderIdHint")}>
          <input className={cn(fieldClass, "font-mono")} value={sender} maxLength={11} onChange={(e) => setSender(e.target.value)} />
        </FormField>
        {error && (
          <p role="alert" className="text-sm text-red-600">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="text-on-surface-variant rounded-lg px-4 py-2 text-sm font-semibold">
            {t("cancel")}
          </button>
          <button
            type="button"
            disabled={!ok || saving}
            onClick={() => void save()}
            className="bg-primary text-on-primary inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
          >
            {saving && <Loader2 size={14} className="animate-spin" aria-hidden="true" />}
            {t("senderSave")}
          </button>
        </div>
      </div>
    </Modal>
  );
}

function TestModal({
  gateway,
  providerName,
  token,
  onClose,
  onDone,
}: {
  gateway: SmsGateway;
  providerName: string;
  token: string | null;
  onClose: () => void;
  onDone: (ok: boolean, text: string) => void;
}) {
  const t = useTranslations("sms.gateways");
  const tLog = useTranslations("sms.log.status");
  const [phone, setPhone] = useState("");
  const [language, setLanguage] = useState<"en" | "sw">("en");
  const [owned, setOwned] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const valid = Boolean(normalizeTzPhone(phone));

  async function send() {
    setSending(true);
    setError(null);
    try {
      const result = await apiMutate<ApiEnvelope<{ gateway: SmsGateway; message: { status: string; error_code: string | null } }>>(
        `/api/v1/sms/gateways/${gateway.id}/test`,
        { accessToken: token, body: { phone, language } },
      );
      const { message } = result.data;
      const ok = message.status === "sent" || message.status === "delivered";
      onDone(
        ok,
        ok
          ? t("testSent")
          : t("testFailed", {
              status: tLog.has(message.status) ? tLog(message.status) : message.status,
              error: message.error_code ? (t.has(`errors.${message.error_code}`) ? t(`errors.${message.error_code}`) : message.error_code) : "",
            }),
      );
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : t("genericError"));
    } finally {
      setSending(false);
    }
  }

  return (
    <Modal open title={t("testTitle", { name: gateway.display_name })} onClose={onClose} closeLabel={t("close")}>
      <div className="flex flex-col gap-4">
        <p className="text-on-surface-variant text-sm">{gateway.environment === "test" ? t("testBodyTestMode") : t("testBody")}</p>
        <FormField label={t("testPhone")} hint={t("testPhoneHint")}>
          <input className={fieldClass} inputMode="tel" value={phone} placeholder="0712 345 678" onChange={(e) => setPhone(e.target.value)} />
        </FormField>
        <FormField label={t("testLanguage")}>
          <select className={fieldClass} value={language} onChange={(e) => setLanguage(e.target.value as "en" | "sw")}>
            <option value="en">English</option>
            <option value="sw">Kiswahili</option>
          </select>
        </FormField>
        <div className="bg-surface-container-low rounded-xl px-4 py-3 text-sm" data-testid="sms-test-preview">
          <p className="text-on-surface-variant text-xs">
            {t("testFrom")}: <span className="text-on-surface font-mono">{gateway.sender_id}</span>
          </p>
          <p className="text-on-surface mt-1">{testMessagePreview(providerName, language)}</p>
        </div>
        <label className="text-on-surface flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-0.5" checked={owned} onChange={(e) => setOwned(e.target.checked)} />
          <span>{t("testConsent")}</span>
        </label>
        {error && (
          <p role="alert" className="text-sm text-red-600">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="text-on-surface-variant rounded-lg px-4 py-2 text-sm font-semibold">
            {t("cancel")}
          </button>
          <button
            type="button"
            disabled={!valid || !owned || sending}
            onClick={() => void send()}
            className="bg-primary text-on-primary inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
          >
            {sending && <Loader2 size={14} className="animate-spin" aria-hidden="true" />}
            {t("sendTest")}
          </button>
        </div>
      </div>
    </Modal>
  );
}
