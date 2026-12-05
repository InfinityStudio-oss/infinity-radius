"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { Building2, CreditCard, Plug, Store, TriangleAlert } from "lucide-react";
import { ConfirmationDialog, ErrorState, LoadingSkeleton, PageHeader } from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import {
  type PaymentGatewaysOverview,
  type ProviderDef,
  type TenantGateway,
  type VerificationResult,
} from "@/lib/payment-gateways";
import { CredentialsDialog } from "@/components/dashboard/payment-gateways/credentials-dialog";
import {
  InfinityBillingGatewayCard,
  TenantGatewayCard,
  type GatewayCardActions,
} from "@/components/dashboard/payment-gateways/gateway-cards";
import { ConnectWizard } from "@/components/dashboard/payment-gateways/connect-wizard";
import { ManageDrawer } from "@/components/dashboard/payment-gateways/manage-drawer";
import { ProviderCatalog } from "@/components/dashboard/payment-gateways/provider-catalog";

interface Envelope<T> {
  success: boolean;
  data: T;
}

type Notice = { tone: "success" | "error" | "info"; text: string } | null;

const NOTICE_STYLE = {
  success: "border-emerald-500/30 bg-emerald-500/10 text-emerald-700",
  error: "border-red-500/30 bg-red-500/10 text-red-600",
  info: "border-primary/30 bg-primary/10 text-on-surface",
} as const;

export default function PaymentGatewaysPage() {
  const t = useTranslations("gateways");
  const { token } = useAccessToken();
  const overview = useApiQuery<Envelope<PaymentGatewaysOverview>>("/api/v1/payment-gateways");
  const providers = useApiQuery<Envelope<ProviderDef[]>>("/api/v1/payment-gateways/providers");

  const [dialog, setDialog] = useState<{ kind: "rotate"; gateway: TenantGateway } | null>(null);
  const [connecting, setConnecting] = useState<ProviderDef | null>(null);
  // Provider key, not a snapshot: the drawer always shows the latest
  // overview, so Test/Default/Disable results appear in place.
  const [managing, setManaging] = useState<string | null>(null);
  const [busy, setBusy] = useState<{ id: string; action: string } | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [removing, setRemoving] = useState<TenantGateway | null>(null);
  const [promptDismissed, setPromptDismissed] = useState(false);
  // Brief ring on the target after "Connect a gateway" (or a click on a
  // provider while connecting is off), so the button always visibly does
  // something even when the marketplace is already on screen.
  const [highlight, setHighlight] = useState<"cards" | "unavailable" | null>(null);
  useEffect(() => {
    if (!highlight) return;
    const timer = setTimeout(() => setHighlight(null), 1800);
    return () => clearTimeout(timer);
  }, [highlight]);
  // Keep showing the last loaded overview while a refetch runs, so saving
  // or testing a gateway never blanks the page (or unmounts an open wizard).
  const [lastOverview, setLastOverview] = useState<PaymentGatewaysOverview | null>(null);
  const fresh = overview.data?.data ?? null;
  if (fresh && fresh !== lastOverview) setLastOverview(fresh);
  const shown = fresh ?? lastOverview;

  async function run(id: string, action: string, request: () => Promise<unknown>, success?: string) {
    setBusy({ id, action });
    setNotice(null);
    try {
      await request();
      if (success) setNotice({ tone: "success", text: success });
      overview.refetch();
    } catch (err) {
      setNotice({
        tone: "error",
        text: err instanceof ApiClientError ? err.message : t("notices.genericError"),
      });
    } finally {
      setBusy(null);
    }
  }

  function setDefault(body: { collection_gateway: string; gateway_id?: string }, label: string) {
    return run(body.gateway_id ?? "infinity_billing", "default", () =>
      apiMutate("/api/v1/payment-gateways/default", { accessToken: token, method: "PUT", body }),
      t("notices.defaultSet", { name: label }),
    );
  }

  async function testConnection(gateway: TenantGateway) {
    setBusy({ id: gateway.id, action: "test" });
    setNotice(null);
    try {
      const result = await apiMutate<Envelope<VerificationResult>>(
        `/api/v1/payment-gateways/${gateway.id}/verify`,
        { accessToken: token },
      );
      const ok = result.data.outcome === "connected";
      setNotice({ tone: ok ? "success" : "error", text: `${gateway.display_name}: ${result.data.message}` });
      overview.refetch();
    } catch (err) {
      setNotice({ tone: "error", text: err instanceof ApiClientError ? err.message : t("notices.testFailed") });
    } finally {
      setBusy(null);
    }
  }

  if (!shown && overview.state === "loading") {
    return (
      <div className="flex flex-col gap-5">
        <PageHeader title={t("title")} description={t("description")} />
        <LoadingSkeleton className="h-48 w-full rounded-2xl" />
      </div>
    );
  }

  if (!shown) {
    return (
      <div className="flex flex-col gap-5">
        <PageHeader title={t("title")} description={t("description")} />
        <ErrorState
          title={t("loadError")}
          description={overview.error?.status === 403 ? t("noAccess") : overview.error?.message}
          onRetry={overview.refetch}
        />
      </div>
    );
  }

  const data = shown;
  const canManage = data.can_manage;
  const catalog = providers.data?.data ?? [];
  const showPrompt = canManage && !data.choice.explicit && !promptDismissed;
  const ownDefault =
    data.choice.collection_gateway === "tenant_gateway"
      ? data.gateways.find((g) => g.id === data.choice.gateway_id) ?? null
      : null;
  const busyActionFor = (gateway: TenantGateway) => (busy?.id === gateway.id ? busy.action : busy ? "other" : null);
  const actionsFor = (gateway: TenantGateway): GatewayCardActions => ({
    onTest: () => testConnection(gateway),
    onSetDefault: () =>
      setDefault({ collection_gateway: "tenant_gateway", gateway_id: gateway.id }, gateway.display_name),
    // Credentials and Disconnect open their own dialogs: close the drawer
    // first so only one modal layer (and one Escape handler) is active.
    onRotate: () => {
      setManaging(null);
      setDialog({ kind: "rotate", gateway });
    },
    onToggleEnabled: () =>
      run(
        gateway.id,
        "toggle",
        () =>
          apiMutate(`/api/v1/payment-gateways/${gateway.id}/${gateway.is_enabled ? "disable" : "enable"}`, {
            accessToken: token,
          }),
        t(gateway.is_enabled ? "notices.disabled" : "notices.enabled", { name: gateway.display_name }),
      ),
    onRemove: () => {
      setManaging(null);
      setRemoving(gateway);
    },
  });
  const managedProvider = managing
    ? catalog.find((p) => p.key === managing) ??
      (() => {
        const g = data.gateways.find((x) => x.provider === managing);
        return g ? { key: g.provider, name: g.provider_name, monogram: "" } : null;
      })()
    : null;
  const showUnavailable = () => {
    document.getElementById("gateway-unavailable")?.scrollIntoView({ behavior: "smooth", block: "center" });
    setHighlight("unavailable");
  };
  const goToConnect = () => {
    if (!data.credential_storage_available) {
      showUnavailable();
      return;
    }
    document.getElementById("gateway-catalog")?.scrollIntoView({ behavior: "smooth", block: "start" });
    setHighlight("cards");
    document
      .querySelector<HTMLButtonElement>('#gateway-catalog li[data-mode="connect"] > button')
      ?.focus({ preventScroll: true });
  };

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("description")} />

      {notice && (
        <p role={notice.tone === "error" ? "alert" : "status"} className={`rounded-xl border px-4 py-3 text-sm ${NOTICE_STYLE[notice.tone]}`}>
          {notice.text}
        </p>
      )}

      <section aria-labelledby="payment-mode" className="bg-surface-container-low border-outline-variant/60 rounded-2xl border p-5">
        <p id="payment-mode" className="text-on-surface-variant text-xs font-semibold uppercase tracking-wider">
          {t("mode.title")}
        </p>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <span className="bg-primary/10 text-primary flex h-10 w-10 items-center justify-center rounded-xl">
            {ownDefault ? <Store size={18} aria-hidden="true" /> : <Building2 size={18} aria-hidden="true" />}
          </span>
          <div className="min-w-0">
            <p className="text-on-surface text-lg font-semibold">
              {ownDefault ? t("mode.own", { provider: ownDefault.provider_name }) : t("mode.infinity")}
            </p>
            <p className="text-on-surface-variant text-sm">
              {ownDefault ? t("mode.ownBody") : t("mode.infinityBody")}
            </p>
          </div>
        </div>
        {showPrompt && (
          <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-center">
            <p className="text-on-surface-variant flex-1 text-sm">{t("choice.body")}</p>
            <button
              type="button"
              className="bg-primary text-on-primary h-9 rounded-lg px-4 text-sm font-semibold"
              onClick={() => setDefault({ collection_gateway: "infinity_billing" }, t("mode.infinity"))}
              disabled={busy !== null}
            >
              {t("choice.useInfinity")}
            </button>
            <button
              type="button"
              className="text-on-surface-variant h-9 rounded-lg px-3 text-sm font-semibold"
              onClick={() => setPromptDismissed(true)}
            >
              {t("choice.later")}
            </button>
          </div>
        )}
      </section>

      <InfinityBillingGatewayCard
        gateway={data.infinity_billing}
        canManage={canManage}
        busy={busy !== null}
        onMakeDefault={() => setDefault({ collection_gateway: "infinity_billing" }, t("mode.infinity"))}
      />

      <section aria-labelledby="my-gateways" className="flex flex-col gap-3">
        <h2 id="my-gateways" className="text-on-surface text-lg font-semibold">
          {t("mine.title")}
        </h2>
        {data.gateways.length === 0 ? (
          <div className="border-outline-variant/60 flex flex-col items-center rounded-2xl border border-dashed p-8 text-center">
            <CreditCard size={28} className="text-on-surface-variant" aria-hidden="true" />
            <p className="text-on-surface mt-3 font-semibold">{t("mine.emptyTitle")}</p>
            <p className="text-on-surface-variant mt-1 max-w-md text-sm">{t("mine.emptyBody")}</p>
            {canManage && (
              <div className="mt-4 flex flex-col gap-2 sm:flex-row">
                {!data.infinity_billing.is_default || !data.choice.explicit ? (
                  <button
                    type="button"
                    className="border-outline-variant text-on-surface h-9 rounded-lg border px-4 text-sm font-semibold"
                    onClick={() => setDefault({ collection_gateway: "infinity_billing" }, t("mode.infinity"))}
                    disabled={busy !== null}
                  >
                    {t("choice.useInfinity")}
                  </button>
                ) : null}
                <button
                  type="button"
                  className="bg-primary text-on-primary inline-flex h-9 items-center justify-center gap-1.5 rounded-lg px-4 text-sm font-semibold"
                  onClick={goToConnect}
                >
                  <Plug size={14} aria-hidden="true" /> {t("mine.connect")}
                </button>
              </div>
            )}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            {data.gateways.map((gateway) => (
              <TenantGatewayCard
                key={gateway.id}
                gateway={gateway}
                canManage={canManage}
                busyAction={busyActionFor(gateway)}
                actions={actionsFor(gateway)}
              />
            ))}
          </div>
        )}
      </section>

      <section id="gateway-catalog" aria-labelledby="gateway-catalog-title" className="flex scroll-mt-24 flex-col gap-3">
        <div>
          <h2 id="gateway-catalog-title" className="text-on-surface text-lg font-semibold">
            {t("add.title")}
          </h2>
          <p className="text-on-surface-variant text-sm">{t("add.description")}</p>
        </div>
        {!data.credential_storage_available && (
          <div
            id="gateway-unavailable"
            role="status"
            className={`border-warning/40 bg-warning/10 text-on-surface flex scroll-mt-24 items-start gap-3 rounded-xl border px-4 py-3 text-sm transition-shadow ${
              highlight === "unavailable" ? "ring-warning ring-2 ring-offset-2" : ""
            }`}
          >
            <TriangleAlert size={18} className="text-warning mt-0.5 shrink-0" aria-hidden="true" />
            <div>
              <p className="font-semibold">{t("add.unavailableTitle")}</p>
              <p className="text-on-surface-variant mt-0.5">{t("add.unavailable")}</p>
            </div>
          </div>
        )}
        {providers.state === "error" ? (
          <ErrorState title={t("add.loadError")} onRetry={providers.refetch} />
        ) : providers.state === "loading" ? (
          <LoadingSkeleton className="h-40 w-full rounded-2xl" />
        ) : (
          <ProviderCatalog
            providers={catalog}
            gateways={data.gateways}
            canManage={canManage}
            storageAvailable={data.credential_storage_available}
            onConnect={(provider) => setConnecting(provider)}
            onUnavailable={showUnavailable}
            highlight={highlight === "cards"}
            onManage={(provider) => {
              setNotice(null);
              setManaging(provider.key);
            }}
          />
        )}
      </section>

      <ConnectWizard
        provider={connecting}
        onClose={() => setConnecting(null)}
        onChanged={() => overview.refetch()}
      />

      <ManageDrawer
        provider={managedProvider}
        gateways={managing ? data.gateways.filter((g) => g.provider === managing) : []}
        canManage={canManage}
        busyActionFor={busyActionFor}
        actionsFor={actionsFor}
        notice={notice}
        onClose={() => setManaging(null)}
      />

      <CredentialsDialog
        mode={dialog}
        onClose={() => setDialog(null)}
        onSaved={() => {
          setNotice({
            tone: "info",
            text: t("notices.saved"),
          });
          overview.refetch();
        }}
      />

      <ConfirmationDialog
        open={removing !== null}
        onOpenChange={(open) => !open && setRemoving(null)}
        title={t("remove.title", { name: removing?.display_name ?? "" })}
        description={t("remove.body")}
        confirmLabel={t("remove.confirm")}
        destructive
        busy={busy !== null}
        onConfirm={() => {
          const target = removing;
          if (!target) return;
          void run(
            target.id,
            "remove",
            () => apiMutate(`/api/v1/payment-gateways/${target.id}`, { accessToken: token, method: "DELETE" }),
            t("notices.removed", { name: target.display_name }),
          ).then(() => setRemoving(null));
        }}
      />
    </div>
  );
}
