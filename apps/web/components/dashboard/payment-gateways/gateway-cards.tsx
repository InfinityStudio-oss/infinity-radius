"use client";

import { useState } from "react";
import {
  Check,
  Landmark,
  Copy,
  KeyRound,
  Loader2,
  PlugZap,
  Power,
  ShieldCheck,
  Star,
  Trash2,
  Webhook,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { StatusBadge } from "@infinity-radius/ui";
import { useStatusLabel } from "@/lib/use-status-label";
import { apiFetch } from "@/lib/api-client";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import {
  CAPABILITY_LABEL,
  GATEWAY_STATUS,
  formatDateTime,
  formatDecimalString,
  type GatewayBalance,
  type InfinityBillingGateway,
  type TenantGateway,
} from "@/lib/payment-gateways";
import { AvailabilityBadge } from "./provider-catalog";
import { ProviderLogo } from "./provider-logo";

const CARD = "bg-surface-container-low border-outline-variant/60 rounded-2xl border p-5";
const ACTION =
  "border-outline-variant text-on-surface hover:bg-surface-container-high inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary";

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 py-1.5 text-sm">
      <dt className="text-on-surface-variant">{label}</dt>
      <dd className="text-on-surface text-right font-medium">{children}</dd>
    </div>
  );
}

export function InfinityBillingGatewayCard({
  gateway,
  canManage,
  busy,
  onMakeDefault,
}: {
  gateway: InfinityBillingGateway;
  canManage: boolean;
  busy: boolean;
  onMakeDefault: () => void;
}) {
  const t = useTranslations("gateways.infinity");
  const tw = useTranslations("payments.withdrawals");
  return (
    <section aria-labelledby="ib-gateway-title" className={`${CARD} relative overflow-hidden`}>
      <div className="pointer-events-none absolute -right-16 -top-16 h-40 w-40 rounded-full bg-cyan-400/10 blur-2xl" />
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-blue-600 to-cyan-500 text-white">
            <ShieldCheck size={20} aria-hidden="true" />
          </span>
          <div>
            <h3 id="ib-gateway-title" className="text-on-surface font-semibold">
              Infinity Billing Gateway
            </h3>
            <p className="text-on-surface-variant text-xs">{t("managed")}</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {gateway.is_default && (
            <span className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2.5 py-1 text-xs font-semibold text-primary">
              <Star size={12} aria-hidden="true" /> {t("default")}
            </span>
          )}
          <StatusBadge
            variant={gateway.collections_enabled ? "success" : "warning"}
            label={gateway.collections_enabled ? t("active") : t("paused")}
          />
        </div>
      </div>

      <dl className="divide-outline-variant/40 mt-4 divide-y">
        <Row label={t("collections")}>{gateway.collections_enabled ? t("enabled") : t("pausedByPlatform")}</Row>
        <Row label={t("withdrawals")}>
          {gateway.withdrawals === "available"
            ? tw("available")
            : gateway.withdrawals === "paused"
              ? tw("pausedShort")
              : tw("settledDirectly")}
        </Row>
      </dl>

      <p className="text-on-surface-variant mt-4 text-sm leading-relaxed">
        {t("disclosure")}{" "}
        {gateway.settlement_mode === "platform_managed_wallet" ? t("disclosureWallet") : t("disclosureDirect")}
      </p>

      {canManage && !gateway.is_default && (
        <button type="button" onClick={onMakeDefault} disabled={busy} className={`${ACTION} mt-4`}>
          <Star size={14} aria-hidden="true" /> {t("useAsDefault")}
        </button>
      )}
    </section>
  );
}

function CopyButton({ value, label }: { value: string; label: string }) {
  const t = useTranslations("gateways.card");
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className={ACTION}
      aria-label={label}
      onClick={() => {
        void navigator.clipboard?.writeText(value).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        });
      }}
    >
      {copied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
      {copied ? t("copied") : t("copy")}
    </button>
  );
}

/**
 * The provider's own balance for this account (e.g. Snippe), fetched only
 * when asked. It is money held AT the provider — shown for reference, never
 * added to the Infinity Billing wallet.
 */
function ProviderBalancePanel({ gateway }: { gateway: TenantGateway }) {
  const t = useTranslations("gateways.card.balance");
  const locale = useLocale();
  const { token } = useAccessToken();
  const [state, setState] = useState<"idle" | "loading" | "error">("idle");
  const [balance, setBalance] = useState<GatewayBalance | null>(null);
  const ready = gateway.status === "connected" && gateway.is_enabled;

  async function load() {
    setState("loading");
    try {
      const response = await apiFetch<{ data: GatewayBalance }>(
        `/api/v1/payment-gateways/${gateway.id}/balance`,
        { accessToken: token },
      );
      setBalance(response.data);
      setState("idle");
    } catch {
      setState("error");
    }
  }

  return (
    <section aria-label={t("title")} className="bg-surface-container mt-4 rounded-xl p-3">
      <p className="text-on-surface flex items-center gap-1.5 text-xs font-semibold">
        <Landmark size={14} aria-hidden="true" /> {t("title")}
      </p>
      {balance && (
        <p className="text-on-surface mt-2 text-lg font-semibold" data-testid="provider-balance">
          {balance.currency} {formatDecimalString(balance.available)}
        </p>
      )}
      {balance && (
        <p className="text-on-surface-variant text-xs">
          {t("checkedAt", { when: formatDateTime(balance.checked_at, "", locale === "sw" ? "sw-TZ" : "en-GB") })}
        </p>
      )}
      {state === "error" && (
        <p role="alert" className="text-danger mt-2 text-xs">
          {t("error")}
        </p>
      )}
      <p className="text-on-surface-variant mt-2 text-xs">{t("note")}</p>
      {ready ? (
        <button type="button" className={`${ACTION} mt-2`} onClick={() => void load()} disabled={state === "loading"}>
          {state === "loading" && <Loader2 size={14} className="animate-spin" aria-hidden="true" />}
          {balance ? t("refresh") : t("check")}
        </button>
      ) : (
        <p className="text-on-surface-variant mt-2 text-xs">{t("verifyFirst")}</p>
      )}
    </section>
  );
}

export interface GatewayCardActions {
  onTest: () => void;
  onSetDefault: () => void;
  onRotate: () => void;
  onToggleEnabled: () => void;
  onRemove: () => void;
}

export function TenantGatewayCard({
  gateway,
  canManage,
  busyAction,
  actions,
}: {
  gateway: TenantGateway;
  canManage: boolean;
  busyAction: string | null;
  actions: GatewayCardActions;
}) {
  const t = useTranslations("gateways.card");
  const locale = useLocale();
  const when = (value: string | null) => formatDateTime(value, t("never"), locale === "sw" ? "sw-TZ" : "en-GB");
  const statusLabel = useStatusLabel();
  const status = GATEWAY_STATUS[gateway.status] ?? GATEWAY_STATUS.unverified;
  const webhookSupport = gateway.webhook_support ?? "none";
  const hints = gateway.credential_fields.filter((f) => gateway.credential_hints[f.key]);
  const withdrawals = gateway.capabilities.includes("payouts")
    ? t("payoutsSupported")
    : t("payoutsProvider");

  return (
    <article aria-label={gateway.display_name} className={CARD}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <ProviderLogo provider={{ key: gateway.provider, name: gateway.provider_name }} size="sm" />
          <div>
            <h3 className="text-on-surface font-semibold">{gateway.display_name}</h3>
            <p className="text-on-surface-variant text-xs">
              {gateway.provider_name} · {gateway.environment === "production" ? t("production") : t("sandbox")}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {gateway.is_default && (
            <span className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2.5 py-1 text-xs font-semibold text-primary">
              <Star size={12} aria-hidden="true" /> {t("default")}
            </span>
          )}
          {gateway.provider_availability && gateway.provider_availability !== "available" && (
            <AvailabilityBadge availability={gateway.provider_availability} />
          )}
          {!gateway.is_enabled && <StatusBadge variant="neutral" label={t("disabled")} />}
          <StatusBadge variant={status.variant} label={statusLabel("gateway", gateway.status)} />
        </div>
      </div>

      <dl className="divide-outline-variant/40 mt-4 divide-y">
        <Row label={t("collections")}>{gateway.can_collect ? t("enabled") : t("notAvailable")}</Row>
        <Row label={t("withdrawals")}>{withdrawals}</Row>
        <Row label={t("lastVerified")}>{when(gateway.last_verified_at)}</Row>
        <Row label={t("credentialsStatus")}>
          {gateway.credentials_rotated_at
            ? t("credentialsRotated", { when: when(gateway.credentials_rotated_at) })
            : t("credentialsStored")}
        </Row>
        {hints.map((field) => (
          <Row key={field.key} label={field.label}>
            <span className="font-mono text-xs">{gateway.credential_hints[field.key]}</span>
          </Row>
        ))}
      </dl>

      {gateway.capabilities.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-1.5" aria-label={t("capabilitiesLabel")}>
          {gateway.capabilities.map((c) => (
            <li key={c} className="bg-surface-container-high text-on-surface-variant rounded-full px-2 py-0.5 text-[11px]">
              {t.has(`capabilities.${c}`) ? t(`capabilities.${c}`) : (CAPABILITY_LABEL[c] ?? c)}
            </li>
          ))}
        </ul>
      )}

      {canManage && gateway.capabilities.includes("balance") && <ProviderBalancePanel gateway={gateway} />}

      <div className="bg-surface-container mt-4 rounded-xl p-3">
        <p className="text-on-surface flex items-center gap-1.5 text-xs font-semibold">
          <Webhook size={14} aria-hidden="true" /> {t("webhookTitle")}
        </p>
        {gateway.webhook_url ? (
          <>
            <div className="mt-2 flex items-center gap-2">
              <code className="text-on-surface-variant min-w-0 flex-1 truncate text-xs" title={gateway.webhook_url}>
                {gateway.webhook_url}
              </code>
              <CopyButton value={gateway.webhook_url} label={t("copyCallback")} />
            </div>
            <p className="text-on-surface-variant mt-2 text-xs">{t("webhookRegister")}</p>
            <dl className="mt-2 grid grid-cols-1 gap-1 text-xs sm:grid-cols-2">
              <div className="flex gap-1">
                <dt className="text-on-surface-variant">{t("webhookStatus")}:</dt>
                <dd className="text-on-surface font-medium">
                  {gateway.last_webhook_at ? t("webhookReceiving") : t("webhookWaiting")}
                </dd>
              </div>
              <div className="flex gap-1">
                <dt className="text-on-surface-variant">{t("lastWebhookLabel")}:</dt>
                <dd className="text-on-surface font-medium">{when(gateway.last_webhook_at)}</dd>
              </div>
            </dl>
          </>
        ) : (
          <p className="text-on-surface-variant mt-2 text-xs">{t(`webhookNone.${webhookSupport}`)}</p>
        )}
      </div>

      {canManage && (
        <div className="mt-4 flex flex-wrap gap-2">
          <button type="button" className={ACTION} onClick={actions.onTest} disabled={busyAction !== null}>
            {busyAction === "test" ? (
              <Loader2 size={14} className="animate-spin" aria-hidden="true" />
            ) : (
              <PlugZap size={14} aria-hidden="true" />
            )}
            {t("test")}
          </button>
          {gateway.can_collect && !gateway.is_default && (
            <button type="button" className={ACTION} onClick={actions.onSetDefault} disabled={busyAction !== null}>
              <Star size={14} aria-hidden="true" /> {t("setDefault")}
            </button>
          )}
          <button type="button" className={ACTION} onClick={actions.onRotate} disabled={busyAction !== null}>
            <KeyRound size={14} aria-hidden="true" /> {t("replace")}
          </button>
          {!gateway.is_default && (
            <button type="button" className={ACTION} onClick={actions.onToggleEnabled} disabled={busyAction !== null}>
              <Power size={14} aria-hidden="true" /> {gateway.is_enabled ? t("disable") : t("enable")}
            </button>
          )}
          {!gateway.is_default && (
            <button
              type="button"
              className={`${ACTION} text-danger`}
              onClick={actions.onRemove}
              disabled={busyAction !== null}
            >
              <Trash2 size={14} aria-hidden="true" /> {t("disconnect")}
            </button>
          )}
        </div>
      )}
    </article>
  );
}
