"use client";

/**
 * The live customer WiFi portal, reached from a hotspot redirect.
 *
 * Context arrives ONLY as a signed router token, the client's MAC, the
 * originally-requested destination and nothing else — never a tenant id or
 * an amount (see apps/api/app/core/router_token.py). Everything this page
 * renders comes from the API: the tenant's PUBLISHED design, the real
 * active packages, and the payment route the backend says can collect
 * right now. Rendering is delegated to PortalView, which the Captive Portal
 * Studio also uses for its preview.
 */

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Wifi } from "lucide-react";
import {
  PortalView,
  type ActiveConnection,
  type PortalEntry,
  type CustomerDetails,
  type PortalOutcome,
} from "@/components/captive-portal/portal-view";
import { usePublicApiQuery } from "@/lib/hooks/use-public-api-query";
import { apiFetch, apiMutate, ApiClientError } from "@/lib/api-client";
import { clientEnv } from "@/lib/env";
import type { ResourceListResponse } from "@/lib/api-types";
import {
  isTerminalState,
  pollIntervalMs,
  screenStateFor,
  type PaymentInitiateResult,
  type PaymentStatusResult,
} from "@/lib/captive-portal/flow";
import {
  absoluteLogoUrl,
  initialEntryFor,
  type PublicPortalConfig,
} from "@/lib/captive-portal/portal-config";
import { normalizeTzPhone, type PortalPackage } from "@/lib/captive-portal/plans";
import { PORTAL_COPY, resolvePortalLanguage, type PortalLanguage } from "@/lib/captive-portal/portal-i18n";

interface CaptivePortalResolveResult {
  status: "ok" | "invalid_token" | "router_not_found";
  router_name: string | null;
  site_name: string | null;
  login_url: string | null;
}

interface VoucherRedeemResult {
  status: "active" | "activation_failed" | "invalid" | "used" | "rate_limited" | "session_expired";
  message?: string | null;
  package_name?: string | null;
  expires_at?: string | null;
  login_username?: string | null;
  login_password?: string | null;
}

const LANGUAGE_KEY = "ib-portal-language";
const CONNECTION_KEY = "ib-portal-transaction";

/** True only for an absolute http(s) URL — a malformed `dst` from the
 *  hotspot's own query string can never smuggle anything into a redirect. */
function isSafeAbsoluteUrl(value: string | null): value is string {
  if (!value) return false;
  try {
    const parsed = new URL(value);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

function readStorage(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStorage(key: string, value: string | null) {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    // Private mode / storage disabled — the portal works without it.
  }
}

function outcomeFromStatus(result: PaymentStatusResult, canStartBrowsing: boolean): PortalOutcome {
  const screen = screenStateFor(result);
  switch (screen) {
    case "under-review":
      return { kind: "under-review" };
    case "activating":
      return { kind: "activating" };
    case "active":
      return {
        kind: "connected",
        expiresAt: result.expires_at ?? null,
        receipt: result.provider_reference ?? null,
        canStartBrowsing,
      };
    case "activation-failed":
      return { kind: "activation-failed" };
    case "failed":
      return { kind: "failed" };
    default:
      return { kind: "waiting" };
  }
}

function CaptivePortalContent() {
  const searchParams = useSearchParams();
  const routerToken = searchParams.get("router");
  const mac = searchParams.get("mac");
  const dst = searchParams.get("dst");
  const tokenParam = routerToken ? encodeURIComponent(routerToken) : null;

  const { data: resolved } = usePublicApiQuery<CaptivePortalResolveResult>(
    tokenParam ? `/api/v1/public/captive-portal/resolve?router=${tokenParam}` : null,
  );
  const { data: rawConfig, error: configError, refetch: refetchConfig } = usePublicApiQuery<PublicPortalConfig>(
    tokenParam ? `/api/v1/public/captive-portal/config?router=${tokenParam}` : null,
  );
  const { data: packageList, error: packagesError } = usePublicApiQuery<ResourceListResponse>(
    tokenParam ? `/api/v1/public/captive-portal/packages?router=${tokenParam}` : null,
  );

  const config = useMemo<PublicPortalConfig | null>(
    () =>
      rawConfig
        ? {
            ...rawConfig,
            branding: {
              ...rawConfig.branding,
              logo_url: absoluteLogoUrl(rawConfig.branding.logo_url, clientEnv.NEXT_PUBLIC_API_BASE_URL),
            },
          }
        : null,
    [rawConfig],
  );
  const packages = (packageList?.items as unknown as PortalPackage[] | undefined) ?? null;

  const [languageChoice, setLanguageChoice] = useState<PortalLanguage | null>(null);
  const [entryChoice, setEntryChoice] = useState<PortalEntry | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [phone, setPhone] = useState("");
  const [phoneError, setPhoneError] = useState<string | null>(null);
  const [customer, setCustomer] = useState<CustomerDetails>({ firstName: "", lastName: "", email: "" });
  const [customerError, setCustomerError] = useState<string | null>(null);
  const [voucherCode, setVoucherCode] = useState("");
  const [voucherError, setVoucherError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [transactionToken, setTransactionToken] = useState<string | null>(null);
  const [status, setStatus] = useState<PaymentStatusResult | null>(null);
  const [outcome, setOutcome] = useState<PortalOutcome | null>(null);
  const [credentials, setCredentials] = useState<{ username: string; password: string } | null>(null);
  const [activeConnection, setActiveConnection] = useState<ActiveConnection | null>(null);
  /** UX guard only; duplicate protection is server-side. */
  const inFlight = useRef(false);

  const language: PortalLanguage =
    languageChoice ??
    (config
      ? resolvePortalLanguage(
          config.language.default,
          typeof navigator === "undefined" ? [] : navigator.languages,
          typeof window === "undefined" ? null : readStorage(LANGUAGE_KEY),
        )
      : "en");
  const copy = PORTAL_COPY[language];
  const entry: PortalEntry = entryChoice ?? (config ? initialEntryFor(config) : "plans");
  const loginUrl = resolved?.status === "ok" ? resolved.login_url : null;

  // A purchase made earlier on this device: re-verified with the server,
  // never assumed from what the browser remembers.
  useEffect(() => {
    const saved = readStorage(CONNECTION_KEY);
    if (!saved) return;
    let cancelled = false;
    apiFetch<PaymentStatusResult>(
      `/api/v1/public/captive-portal/payments/status?token=${encodeURIComponent(saved)}`,
    )
      .then((result) => {
        if (cancelled) return;
        const live =
          screenStateFor(result) === "active" &&
          (!result.expires_at || new Date(result.expires_at).getTime() > Date.now());
        if (live) setActiveConnection({ packageName: result.package_name ?? null, expiresAt: result.expires_at ?? null });
        else writeStorage(CONNECTION_KEY, null);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  const changeLanguage = useCallback((next: PortalLanguage) => {
    setLanguageChoice(next);
    writeStorage(LANGUAGE_KEY, next);
  }, []);

  async function openSession(): Promise<string> {
    const session = await apiMutate<{ intent_token: string }>("/api/v1/public/captive-portal/session", {
      body: { router: routerToken, mac_address: mac ?? undefined },
    });
    return session.intent_token;
  }

  function validPhone(): string | null {
    const normalized = normalizeTzPhone(phone);
    if (!normalized) {
      setPhoneError(copy.phoneInvalid);
      return null;
    }
    setPhoneError(null);
    return normalized;
  }

  /** Only when the tenant's gateway requires them (Snippe); never sent otherwise. */
  function validCustomer(): { first_name: string; last_name: string; email: string } | null | false {
    if (!config?.requires_customer_details) return null;
    const first = customer.firstName.trim();
    const last = customer.lastName.trim();
    const email = customer.email.trim();
    if (!first || !last || !/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(email)) {
      setCustomerError(copy.customerDetailsInvalid);
      return false;
    }
    setCustomerError(null);
    return { first_name: first, last_name: last, email };
  }

  async function handlePay() {
    if (!routerToken || !selectedId || inFlight.current) return;
    const details = validCustomer();
    if (details === false) return;
    const normalized = validPhone();
    if (!normalized) return;
    inFlight.current = true;
    setSubmitting(true);
    try {
      const intent = await openSession();
      const initiated = await apiMutate<PaymentInitiateResult>(
        "/api/v1/public/captive-portal/payments/initiate",
        // Package id and phone only: the amount is read from the package
        // row server-side; nothing here is trusted for money.
        { body: { intent_token: intent, package_id: selectedId, phone: normalized, ...(details ?? {}) } },
      );
      if (initiated.status === "unavailable" || initiated.status === "provider_not_configured") {
        setOutcome({ kind: "unavailable", message: initiated.message });
        return;
      }
      if (initiated.status === "rate_limited") {
        setOutcome({ kind: "rate-limited" });
        return;
      }
      setTransactionToken(initiated.transaction_token);
      setOutcome({ kind: "waiting" });
    } catch (err) {
      setPhoneError(err instanceof ApiClientError && err.status === 422 ? err.message : copy.genericError);
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  async function handleRedeem() {
    if (!routerToken || inFlight.current) return;
    const normalized = validPhone();
    if (!normalized) return;
    inFlight.current = true;
    setSubmitting(true);
    setVoucherError(null);
    try {
      const intent = await openSession();
      const result = await apiMutate<VoucherRedeemResult>("/api/v1/public/captive-portal/vouchers/redeem", {
        body: { intent_token: intent, code: voucherCode.trim(), phone: normalized },
      });
      switch (result.status) {
        case "active":
          if (result.login_username && result.login_password) {
            setCredentials({ username: result.login_username, password: result.login_password });
          }
          setStatus({ status: "completed", package_name: result.package_name ?? null });
          setOutcome({
            kind: "connected",
            expiresAt: result.expires_at ?? null,
            receipt: null,
            canStartBrowsing: Boolean(loginUrl && result.login_username),
          });
          break;
        case "activation_failed":
          setOutcome({ kind: "voucher-activation-failed" });
          break;
        case "invalid":
          setVoucherError(copy.voucherInvalid);
          break;
        case "used":
          setVoucherError(copy.voucherUsed);
          break;
        case "rate_limited":
          setOutcome({ kind: "rate-limited" });
          break;
        case "session_expired":
          setOutcome({ kind: "session-expired" });
          break;
      }
    } catch {
      setVoucherError(copy.genericError);
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  function resetToStart() {
    setTransactionToken(null);
    setStatus(null);
    setOutcome(null);
    setCredentials(null);
  }

  // Poll with backoff until there is nothing left to learn. An under-review
  // payment keeps being watched: it can still settle.
  useEffect(() => {
    if (!transactionToken) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let attempt = 0;

    async function poll() {
      attempt += 1;
      try {
        const result = await apiFetch<PaymentStatusResult>(
          `/api/v1/public/captive-portal/payments/status?token=${encodeURIComponent(transactionToken as string)}`,
        );
        if (cancelled) return;
        setStatus(result);
        const hasLogin = Boolean(result.login_username && result.login_password);
        if (hasLogin) {
          setCredentials({ username: result.login_username as string, password: result.login_password as string });
        }
        setOutcome(outcomeFromStatus(result, Boolean(loginUrl && hasLogin)));
        const screen = screenStateFor(result);
        if (screen === "active") writeStorage(CONNECTION_KEY, transactionToken);
        if (isTerminalState(screen)) return;
      } catch {
        // Pre-auth connections are flaky; try again on the next tick.
      }
      if (!cancelled) timer = setTimeout(poll, pollIntervalMs(attempt));
    }

    void poll();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [transactionToken, loginUrl]);

  const [submitLogin, setSubmitLogin] = useState(false);

  const notLinked =
    !routerToken ||
    (resolved && resolved.status !== "ok") ||
    configError?.status === 401 ||
    configError?.status === 404;
  if (notLinked) {
    return (
      <main className="flex min-h-dvh items-center justify-center bg-slate-50 p-6 text-center text-slate-700">
        <div className="flex max-w-sm flex-col items-center gap-3">
          <Wifi size={36} aria-hidden />
          <p className="text-sm">{PORTAL_COPY.en.networkNotLinked}</p>
          <p className="text-sm">{PORTAL_COPY.sw.networkNotLinked}</p>
        </div>
      </main>
    );
  }

  if (configError) {
    return (
      <main className="flex min-h-dvh items-center justify-center bg-slate-50 p-6 text-center text-slate-700">
        <div className="flex max-w-sm flex-col items-center gap-3">
          <p className="text-sm">{PORTAL_COPY.en.genericError}</p>
          <button
            type="button"
            onClick={refetchConfig}
            className="rounded-full bg-slate-900 px-5 py-2 text-sm font-semibold text-white"
          >
            {PORTAL_COPY.en.tryAgain} / {PORTAL_COPY.sw.tryAgain}
          </button>
        </div>
      </main>
    );
  }

  if (!config) {
    return <main className="min-h-dvh bg-slate-50" aria-busy />;
  }

  const selected = packages?.find((p) => p.id === selectedId) ?? null;

  return (
    <div className="min-h-dvh">
      <PortalView
        config={config}
        packages={packages}
        packagesError={Boolean(packagesError)}
        language={language}
        onLanguageChange={changeLanguage}
        siteName={resolved?.site_name ?? resolved?.router_name ?? null}
        entry={entry}
        onEntryChange={setEntryChoice}
        selectedId={selectedId}
        onSelect={setSelectedId}
        phone={phone}
        onPhoneChange={(value) => {
          setPhone(value);
          setPhoneError(null);
        }}
        phoneError={phoneError}
        customer={customer}
        onCustomerChange={(field, value) => {
          setCustomer((current) => ({ ...current, [field]: value }));
          setCustomerError(null);
        }}
        customerError={customerError}
        voucherCode={voucherCode}
        onVoucherCodeChange={(value) => {
          setVoucherCode(value);
          setVoucherError(null);
        }}
        voucherError={voucherError}
        submitting={submitting}
        onPay={handlePay}
        onRedeem={handleRedeem}
        outcome={outcome}
        outcomeSummary={
          status
            ? {
                packageName: status.package_name ?? selected?.name ?? null,
                amount: status.amount ?? null,
                phoneMasked: status.payer_phone_masked ?? null,
              }
            : null
        }
        onRetry={resetToStart}
        onStartBrowsing={() => setSubmitLogin(true)}
        activeConnection={activeConnection}
        loginSlot={
          outcome?.kind === "connected" && loginUrl && credentials ? (
            <LoginRedirectForm
              loginUrl={loginUrl}
              username={credentials.username}
              password={credentials.password}
              dst={isSafeAbsoluteUrl(dst) ? dst : null}
              submit={submitLogin}
            />
          ) : null
        }
      />
    </div>
  );
}

/**
 * Completes the hotspot login: a real (invisible) form POST to the
 * router's own local login endpoint, which then redirects to `dst`. It is
 * submitted when the customer taps Start browsing — access is already
 * ACTIVE by then (the backend reported it), so nothing here claims a
 * connection the network has not granted.
 */
function LoginRedirectForm({
  loginUrl,
  username,
  password,
  dst,
  submit,
}: {
  loginUrl: string;
  username: string;
  password: string;
  dst: string | null;
  submit: boolean;
}) {
  const formRef = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (submit) formRef.current?.submit();
  }, [submit]);
  return (
    <form ref={formRef} method="post" action={loginUrl} className="hidden">
      <input type="hidden" name="username" value={username} />
      <input type="hidden" name="password" value={password} />
      {dst && <input type="hidden" name="dst" value={dst} />}
    </form>
  );
}

export default function CaptivePortalPage() {
  return (
    <Suspense fallback={null}>
      <CaptivePortalContent />
    </Suspense>
  );
}
