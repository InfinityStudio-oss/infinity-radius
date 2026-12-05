"use client";

import { useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { BookOpen, Check, Copy, ExternalLink, Loader2, Lock, PlugZap, ShieldCheck, Star, Webhook } from "lucide-react";
import { cn } from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import type { ProviderDef, TenantGateway, VerificationResult } from "@/lib/payment-gateways";
import { SecureCredentialField } from "./credentials-dialog";
import { GatewayModal } from "./gateway-modal";
import { AvailabilityBadge, useProviderMeta, useProviderText } from "./provider-catalog";
import { ProviderLogo } from "./provider-logo";

const STEPS = ["provider", "environment", "credentials", "webhook", "verify", "default"] as const;
type Step = (typeof STEPS)[number];

const INPUT =
  "border-outline bg-surface text-on-surface focus-visible:border-primary w-full rounded-lg border px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-primary/40";
const PRIMARY =
  "bg-primary text-on-primary focus-visible:ring-primary inline-flex h-9 items-center justify-center gap-2 rounded-lg px-4 text-sm font-semibold outline-none focus-visible:ring-2 focus-visible:ring-offset-2 disabled:opacity-60";
const SECONDARY =
  "border-outline-variant text-on-surface focus-visible:ring-primary inline-flex h-9 items-center justify-center gap-2 rounded-lg border px-4 text-sm font-semibold outline-none focus-visible:ring-2";

interface Envelope<T> {
  success: boolean;
  data: T;
}

interface ConnectWizardProps {
  provider: ProviderDef | null;
  onClose: () => void;
  /** Called whenever the server state changed (saved, verified, default). */
  onChanged: () => void;
}

/**
 * Provider → Environment → Credentials → Webhook URL → Verify → Default.
 * Credentials are posted once and never come back; the webhook URL is the
 * one the server generated for this integration.
 */
export function ConnectWizard({ provider, onClose, onChanged }: ConnectWizardProps) {
  const t = useTranslations("gateways.wizard");
  const { token } = useAccessToken();
  const tc = useTranslations("gateways.card.capabilities");
  const tcat = useTranslations("gateways.catalog");
  const providerText = useProviderText();
  const providerMeta = useProviderMeta();
  const [step, setStep] = useState<Step>("provider");
  const [environment, setEnvironment] = useState<string | null>(null);
  const [displayName, setDisplayName] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [gateway, setGateway] = useState<TenantGateway | null>(null);
  const [verification, setVerification] = useState<VerificationResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const [copied, setCopied] = useState(false);
  const [madeDefault, setMadeDefault] = useState(false);

  if (!provider) return null;
  const env = environment ?? provider.environments[0] ?? "production";
  const stepIndex = STEPS.indexOf(step);

  function close() {
    // Typed secrets never outlive the dialog.
    setValues({});
    setStep("provider");
    setEnvironment(null);
    setDisplayName("");
    setGateway(null);
    setVerification(null);
    setError(null);
    setMadeDefault(false);
    onClose();
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!provider) return;
    setError(null);
    setWorking(true);
    const entered = Object.fromEntries(
      Object.entries(values)
        .map(([k, v]) => [k, v.trim()] as const)
        .filter(([, v]) => v.length > 0),
    );
    try {
      const response = await apiMutate<Envelope<TenantGateway>>("/api/v1/payment-gateways", {
        accessToken: token,
        body: {
          provider: provider.key,
          display_name: displayName.trim() || provider.name,
          environment: env,
          credentials: entered,
        },
      });
      setValues({});
      setGateway(response.data);
      onChanged();
      setStep("webhook");
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : t("saveError"));
    } finally {
      setWorking(false);
    }
  }

  async function verify() {
    if (!gateway) return;
    setError(null);
    setWorking(true);
    try {
      const result = await apiMutate<Envelope<VerificationResult>>(
        `/api/v1/payment-gateways/${gateway.id}/verify`,
        { accessToken: token },
      );
      setVerification(result.data);
      setGateway(result.data.gateway);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : t("verifyError"));
    } finally {
      setWorking(false);
    }
  }

  async function makeDefault() {
    if (!gateway) return;
    setError(null);
    setWorking(true);
    try {
      await apiMutate("/api/v1/payment-gateways/default", {
        accessToken: token,
        method: "PUT",
        body: { collection_gateway: "tenant_gateway", gateway_id: gateway.id },
      });
      setMadeDefault(true);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : t("defaultError"));
    } finally {
      setWorking(false);
    }
  }

  return (
    <GatewayModal
      open
      variant="drawer"
      title={t("title", { name: provider.name })}
      icon={<ProviderLogo provider={provider} size="lg" />}
      onClose={close}
    >
      <ol className="mb-5 grid grid-cols-6 gap-1" aria-label={t("progressLabel")}>
        {STEPS.map((s, i) => (
          <li key={s} className="flex flex-col items-center gap-1 text-center" aria-current={s === step ? "step" : undefined}>
            <span
              className={cn(
                "h-1.5 w-full rounded-full",
                i < stepIndex ? "bg-primary" : i === stepIndex ? "bg-primary/60" : "bg-surface-container-highest",
              )}
              aria-hidden="true"
            />
            <span className={cn("hidden text-[10px] leading-tight sm:block", i === stepIndex ? "text-on-surface font-semibold" : "text-on-surface-variant")}>
              {t(`steps.${s}`)}
            </span>
          </li>
        ))}
      </ol>
      <p className="sr-only" aria-live="polite">
        {t("stepOf", { step: stepIndex + 1, total: STEPS.length, name: t(`steps.${step}`) })}
      </p>

      {step === "provider" && (
        <div className="flex flex-col gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-on-surface font-semibold">{provider.name}</p>
              <AvailabilityBadge availability={provider.availability} />
            </div>
            <p className="text-on-surface-variant mt-0.5 text-xs">{providerMeta(provider)}</p>
            <p className="text-on-surface-variant mt-2 text-sm leading-relaxed">{providerText(provider).description}</p>
          </div>
          {provider.capabilities.length > 0 && (
            <div>
              <p className="text-on-surface-variant text-xs font-semibold uppercase tracking-wider">{tcat("capabilitiesLabel")}</p>
              <ul className="mt-1.5 flex flex-wrap gap-1.5" aria-label={tcat("capabilitiesLabel")}>
                {provider.capabilities.map((c) => (
                  <li key={c} className="bg-surface-container-high text-on-surface-variant rounded-full px-2 py-0.5 text-[11px]">
                    {tc.has(c) ? tc(c) : c}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <dl className="grid grid-cols-1 gap-2 text-sm">
            <div className="flex items-start justify-between gap-3">
              <dt className="text-on-surface-variant">{tcat("environmentsLabel")}</dt>
              <dd className="text-on-surface text-right font-medium">
                {provider.environments.map((e) => tcat(`env.${e}`)).join(" / ")}
              </dd>
            </div>
            <div className="flex items-start justify-between gap-3">
              <dt className="text-on-surface-variant flex items-center gap-1.5">
                <Webhook size={14} aria-hidden="true" /> {tcat("webhookLabel")}
              </dt>
              <dd className="text-on-surface text-right font-medium">{tcat(`webhook.${provider.webhook_support}`)}</dd>
            </div>
          </dl>
          {providerText(provider).note && (
            <p className="bg-surface-container text-on-surface-variant rounded-lg px-3 py-2 text-xs leading-relaxed">
              {providerText(provider).note}
            </p>
          )}
          {(provider.documentation_url || provider.website) && (
            <div className="flex flex-wrap gap-4">
              {provider.documentation_url && (
                <a
                  href={provider.documentation_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-primary inline-flex items-center gap-1 text-xs font-semibold hover:underline"
                >
                  <BookOpen size={13} aria-hidden="true" /> {tcat("docs")}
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
                  {tcat("website")}
                  <ExternalLink size={11} aria-hidden="true" />
                </a>
              )}
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button type="button" className={SECONDARY} onClick={close}>
              {t("cancel")}
            </button>
            <button type="button" className={PRIMARY} onClick={() => setStep("environment")}>
              {t("continue")}
            </button>
          </div>
        </div>
      )}

      {step === "environment" && (
        <div className="flex flex-col gap-4">
          <div role="radiogroup" aria-label={t("steps.environment")} className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {provider.environments.map((e) => (
              <button
                key={e}
                type="button"
                role="radio"
                aria-checked={env === e}
                onClick={() => setEnvironment(e)}
                className={cn(
                  "focus-visible:ring-primary rounded-xl border px-4 py-3 text-left text-sm outline-none focus-visible:ring-2",
                  env === e ? "border-primary bg-primary/10 text-on-surface" : "border-outline-variant text-on-surface-variant",
                )}
              >
                <span className="block font-semibold">{t(`env.${e}`)}</span>
                <span className="text-xs">{t(`envHint.${e}`)}</span>
              </button>
            ))}
          </div>
          {provider.environments.length === 1 && (
            <p className="text-on-surface-variant text-xs">{t("singleEnvironment", { env: t(`env.${env}`) })}</p>
          )}
          <div className="flex justify-between gap-2">
            <button type="button" className={SECONDARY} onClick={() => setStep("provider")}>
              {t("back")}
            </button>
            <button type="button" className={PRIMARY} onClick={() => setStep("credentials")}>
              {t("continue")}
            </button>
          </div>
        </div>
      )}

      {step === "credentials" && (
        <form onSubmit={save} className="flex flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <label htmlFor="wizard-name" className="text-on-surface text-sm font-medium">
              {t("displayName")}
            </label>
            <input
              id="wizard-name"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              maxLength={80}
              placeholder={provider.name}
              className={INPUT}
            />
          </div>
          {provider.credential_fields.map((field) => (
            <SecureCredentialField
              key={field.key}
              field={field}
              value={values[field.key] ?? ""}
              onChange={(v) => setValues((prev) => ({ ...prev, [field.key]: v }))}
            />
          ))}
          <p className="text-on-surface-variant flex items-start gap-2 text-xs">
            <Lock size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
            {t("encrypted")}
          </p>
          {error && (
            <p role="alert" className="text-danger text-sm">
              {error}
            </p>
          )}
          <div className="flex justify-between gap-2">
            <button type="button" className={SECONDARY} onClick={() => setStep("environment")} disabled={working}>
              {t("back")}
            </button>
            <button type="submit" className={PRIMARY} disabled={working}>
              {working && <Loader2 size={15} className="animate-spin" aria-hidden="true" />}
              {t("saveCredentials")}
            </button>
          </div>
        </form>
      )}

      {step === "webhook" && gateway && (
        <div className="flex flex-col gap-4">
          {gateway.webhook_url ? (
            <>
              <p className="text-on-surface text-sm">{t("webhookRegister")}</p>
              <div className="bg-surface-container flex items-center gap-2 rounded-xl p-3">
                <code className="text-on-surface min-w-0 flex-1 break-all text-xs">{gateway.webhook_url}</code>
                <button
                  type="button"
                  className={SECONDARY}
                  aria-label={t("copyWebhook")}
                  onClick={() => {
                    void navigator.clipboard?.writeText(gateway.webhook_url ?? "").then(() => {
                      setCopied(true);
                      setTimeout(() => setCopied(false), 1500);
                    });
                  }}
                >
                  {copied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
                  {copied ? t("copied") : t("copy")}
                </button>
              </div>
              <p className="text-on-surface-variant text-xs">{t("webhookSigningNote")}</p>
            </>
          ) : (
            <p className="bg-surface-container text-on-surface-variant rounded-lg px-3 py-2 text-sm">
              {t(`webhookNone.${gateway.webhook_support ?? provider.webhook_support}`)}
            </p>
          )}
          <div className="flex justify-end">
            <button type="button" className={PRIMARY} onClick={() => setStep("verify")}>
              {t("continue")}
            </button>
          </div>
        </div>
      )}

      {step === "verify" && gateway && (
        <div className="flex flex-col gap-4">
          <p className="text-on-surface-variant text-sm">{t("verifyBody")}</p>
          {verification && (
            <p
              role={verification.outcome === "connected" ? "status" : "alert"}
              className={cn(
                "flex items-start gap-2 rounded-xl border px-3 py-2 text-sm",
                verification.outcome === "connected"
                  ? "border-success/40 bg-success/10 text-on-surface"
                  : "border-danger/40 bg-danger/10 text-on-surface",
              )}
            >
              <ShieldCheck size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
              <span>
                <strong className="block">{t(`outcome.${verification.outcome}`)}</strong>
                {verification.message}
              </span>
            </p>
          )}
          {error && (
            <p role="alert" className="text-danger text-sm">
              {error}
            </p>
          )}
          <div className="flex justify-between gap-2">
            <button type="button" className={SECONDARY} onClick={verify} disabled={working}>
              {working ? <Loader2 size={15} className="animate-spin" aria-hidden="true" /> : <PlugZap size={15} aria-hidden="true" />}
              {verification ? t("verifyAgain") : t("verify")}
            </button>
            <button type="button" className={PRIMARY} onClick={() => setStep("default")} disabled={working}>
              {t("continue")}
            </button>
          </div>
        </div>
      )}

      {step === "default" && gateway && (
        <div className="flex flex-col gap-4">
          {madeDefault ? (
            <p role="status" className="text-on-surface text-sm">
              {t("defaultDone", { name: gateway.display_name })}
            </p>
          ) : gateway.can_collect ? (
            <>
              <p className="text-on-surface-variant text-sm">{t("defaultBody")}</p>
              <button type="button" className={PRIMARY} onClick={makeDefault} disabled={working}>
                <Star size={15} aria-hidden="true" /> {t("makeDefault")}
              </button>
            </>
          ) : (
            <p className="bg-surface-container text-on-surface-variant rounded-lg px-3 py-2 text-sm">
              {gateway.status !== "connected" ? t("defaultNeedsVerify") : t("defaultNotCollecting")}
            </p>
          )}
          {error && (
            <p role="alert" className="text-danger text-sm">
              {error}
            </p>
          )}
          <div className="flex justify-end">
            <button type="button" className={PRIMARY} onClick={close}>
              {t("done")}
            </button>
          </div>
        </div>
      )}
    </GatewayModal>
  );
}
