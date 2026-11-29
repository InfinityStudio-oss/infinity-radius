"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { CreditCard, Info, Plus } from "lucide-react";
import { ConfirmationDialog, ErrorState, LoadingSkeleton, PageHeader, StatusBadge } from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import {
  CAPABILITY_LABEL,
  type PaymentGatewaysOverview,
  type ProviderDef,
  type TenantGateway,
  type VerificationResult,
} from "@/lib/payment-gateways";
import { CredentialsDialog } from "@/components/dashboard/payment-gateways/credentials-dialog";
import { InfinityBillingGatewayCard, TenantGatewayCard } from "@/components/dashboard/payment-gateways/gateway-cards";

interface Envelope<T> {
  success: boolean;
  data: T;
}

type Notice = { tone: "success" | "error" | "info"; text: string } | null;

const NOTICE_STYLE = {
  success: "border-emerald-500/30 bg-emerald-500/10 text-emerald-700",
  error: "border-red-500/30 bg-red-500/10 text-red-600",
  info: "border-cyan-500/30 bg-cyan-500/10 text-cyan-700",
} as const;

export default function PaymentGatewaysPage() {
  const t = useTranslations("gateways");
  const { token } = useAccessToken();
  const overview = useApiQuery<Envelope<PaymentGatewaysOverview>>("/api/v1/payment-gateways");
  const providers = useApiQuery<Envelope<ProviderDef[]>>("/api/v1/payment-gateways/providers");

  const [dialog, setDialog] = useState<
    { kind: "connect"; provider: ProviderDef } | { kind: "rotate"; gateway: TenantGateway } | null
  >(null);
  const [busy, setBusy] = useState<{ id: string; action: string } | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [removing, setRemoving] = useState<TenantGateway | null>(null);
  const [promptDismissed, setPromptDismissed] = useState(false);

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
      setNotice({ tone: "error", text: err instanceof ApiClientError ? err.message : "Test failed." });
    } finally {
      setBusy(null);
    }
  }

  if (overview.state === "loading") {
    return (
      <div className="flex flex-col gap-5">
        <PageHeader title={t("title")} description={t("description")} />
        <LoadingSkeleton className="h-48 w-full rounded-2xl" />
      </div>
    );
  }

  if (overview.state === "error" || !overview.data) {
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

  const data = overview.data.data;
  const canManage = data.can_manage;
  const catalog = providers.data?.data ?? [];
  const showPrompt = canManage && !data.choice.explicit && !promptDismissed;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
      />

      {notice && (
        <p role={notice.tone === "error" ? "alert" : "status"} className={`rounded-xl border px-4 py-3 text-sm ${NOTICE_STYLE[notice.tone]}`}>
          {notice.text}
        </p>
      )}

      {showPrompt && (
        <section aria-labelledby="collect-choice" className="rounded-2xl border border-cyan-500/30 bg-cyan-500/5 p-5">
          <h2 id="collect-choice" className="text-on-surface font-semibold">
            {t("choice.title")}
          </h2>
          <p className="text-on-surface-variant mt-1 text-sm">
            {t("choice.body")}
          </p>
          <div className="mt-4 flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold"
              onClick={() => setDefault({ collection_gateway: "infinity_billing" }, "Infinity Billing Gateway")}
              disabled={busy !== null}
            >
              {t("choice.useInfinity")}
            </button>
            <a
              href="#add-gateway"
              className="border-outline-variant text-on-surface rounded-lg border px-4 py-2 text-center text-sm font-semibold"
            >
              {t("choice.ownGateway")}
            </a>
            <button
              type="button"
              className="text-on-surface-variant rounded-lg px-4 py-2 text-sm font-semibold"
              onClick={() => setPromptDismissed(true)}
            >
              {t("choice.later")}
            </button>
          </div>
        </section>
      )}

      <InfinityBillingGatewayCard
        gateway={data.infinity_billing}
        canManage={canManage}
        busy={busy !== null}
        onMakeDefault={() => setDefault({ collection_gateway: "infinity_billing" }, "Infinity Billing Gateway")}
      />

      <section aria-labelledby="my-gateways" className="flex flex-col gap-3">
        <h2 id="my-gateways" className="text-on-surface text-lg font-semibold">
          {t("mine.title")}
        </h2>
        {data.gateways.length === 0 ? (
          <div className="border-outline-variant/60 flex flex-col items-center rounded-2xl border border-dashed p-8 text-center">
            <CreditCard size={28} className="text-on-surface-variant" aria-hidden="true" />
            <p className="text-on-surface mt-3 font-semibold">{t("mine.emptyTitle")}</p>
            <p className="text-on-surface-variant mt-1 max-w-md text-sm">
              {t("mine.emptyBody")}
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            {data.gateways.map((gateway) => (
              <TenantGatewayCard
                key={gateway.id}
                gateway={gateway}
                canManage={canManage}
                busyAction={busy?.id === gateway.id ? busy.action : busy ? "other" : null}
                actions={{
                  onTest: () => testConnection(gateway),
                  onSetDefault: () =>
                    setDefault({ collection_gateway: "tenant_gateway", gateway_id: gateway.id }, gateway.display_name),
                  onRotate: () => setDialog({ kind: "rotate", gateway }),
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
                  onRemove: () => setRemoving(gateway),
                }}
              />
            ))}
          </div>
        )}
      </section>

      <section id="add-gateway" aria-labelledby="add-gateway-title" className="flex flex-col gap-3 scroll-mt-24">
        <div className="flex items-center gap-2">
          <Plus size={18} className="text-on-surface-variant" aria-hidden="true" />
          <h2 id="add-gateway-title" className="text-on-surface text-lg font-semibold">
            {t("add.title")}
          </h2>
        </div>
        {!data.credential_storage_available && (
          <p className="text-on-surface-variant flex items-start gap-2 text-sm">
            <Info size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
            {t("add.unavailable")}
          </p>
        )}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {catalog.map((provider) => {
            const available = provider.availability === "available";
            return (
              <div key={provider.key} className="bg-surface-container-low border-outline-variant/60 flex flex-col rounded-2xl border p-4">
                <div className="flex items-start justify-between gap-2">
                  <h3 className="text-on-surface text-sm font-semibold">{provider.name}</h3>
                  <StatusBadge variant={available ? "success" : "neutral"} label={available ? t("add.available") : t("add.comingSoon")} />
                </div>
                <p className="text-on-surface-variant mt-2 flex-1 text-xs leading-relaxed">{provider.description}</p>
                {provider.capabilities.length > 0 && (
                  <p className="text-on-surface-variant mt-2 text-[11px]">
                    {provider.capabilities.map((c) => CAPABILITY_LABEL[c] ?? c).join(" · ")}
                  </p>
                )}
                {available && canManage && (
                  <button
                    type="button"
                    disabled={!data.credential_storage_available}
                    onClick={() => setDialog({ kind: "connect", provider })}
                    className="bg-primary text-on-primary mt-3 rounded-lg px-3 py-1.5 text-xs font-semibold disabled:opacity-50"
                  >
                    {t("add.connect")}
                  </button>
                )}
              </div>
            );
          })}
        </div>
        <p className="text-on-surface-variant text-xs">
          {t("add.comingSoonNote")}
        </p>
      </section>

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
