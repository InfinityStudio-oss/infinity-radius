"use client";

import { useState } from "react";
import { Loader2, Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";
import { ErrorState, StatusBadge, type StatusVariant } from "@infinity-radius/ui";
import { apiMutate } from "@/lib/api-client";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";

interface AIHealth {
  status: "healthy" | "degraded" | "offline" | "no_recent_traffic" | "not_configured" | "disabled";
  provider: string;
  model: string | null;
  requests_last_hour: number;
  error_rate_last_hour: number;
  avg_latency_ms_last_hour: number | null;
  last_successful_request_at: string | null;
}

const VARIANT: Record<AIHealth["status"], StatusVariant> = {
  healthy: "success",
  degraded: "warning",
  offline: "danger",
  no_recent_traffic: "neutral",
  not_configured: "neutral",
  disabled: "neutral",
};

/** Super Admin view of the AI provider. Shows status and metrics only —
 * the provider key is never returned by the API. */
export function AIProviderHealth() {
  const t = useTranslations("ai.health");
  const { token } = useAccessToken();
  const { state, data, error, refetch } = useApiQuery<{ data: AIHealth }>("/api/v1/ai/admin/health");
  const [check, setCheck] = useState<{ busy: boolean; text: string | null }>({ busy: false, text: null });

  async function runCheck() {
    setCheck({ busy: true, text: null });
    try {
      const res = await apiMutate<{ data: { ok: boolean; latency_ms: number | null; error_code: string | null } }>(
        "/api/v1/ai/admin/health/check",
        { accessToken: token },
      );
      setCheck({
        busy: false,
        text: res.data.ok
          ? t("checkOk", { latency: res.data.latency_ms ?? 0 })
          : t("checkFailed", { code: res.data.error_code ?? "unknown" }),
      });
      refetch();
    } catch {
      setCheck({ busy: false, text: t("checkFailed", { code: "request_failed" }) });
    }
  }

  if (state === "error") {
    return <ErrorState title={t("loadError")} description={error?.message} onRetry={refetch} />;
  }
  const h = data?.data;

  return (
    <section aria-labelledby="ai-health-title" className="bg-surface-container-low border-outline-variant/60 rounded-2xl border p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-center gap-2">
          <Sparkles size={18} className="text-primary" aria-hidden="true" />
          <div>
            <h2 id="ai-health-title" className="text-on-surface font-semibold">
              {t("title")}
            </h2>
            <p className="text-on-surface-variant text-xs">{t("description")}</p>
          </div>
        </div>
        {h && <StatusBadge variant={VARIANT[h.status]} label={t(`status.${h.status}`)} />}
      </div>
      {h && (
        <dl className="mt-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
          <Item label={t("provider")} value={h.provider} />
          <Item label={t("model")} value={h.model ?? "—"} />
          <Item label={t("requests")} value={String(h.requests_last_hour)} />
          <Item label={t("errorRate")} value={`${Math.round(h.error_rate_last_hour * 100)}%`} />
          <Item label={t("latency")} value={h.avg_latency_ms_last_hour !== null ? `${h.avg_latency_ms_last_hour} ms` : "—"} />
          <Item
            label={t("lastSuccess")}
            value={h.last_successful_request_at ? formatDateTime(h.last_successful_request_at) : t("never")}
          />
        </dl>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={() => void runCheck()}
          disabled={check.busy}
          className="border-outline-variant text-on-surface hover:bg-surface-container-high inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold disabled:opacity-60"
        >
          {check.busy && <Loader2 size={12} className="animate-spin" aria-hidden="true" />}
          {t("checkNow")}
        </button>
        {check.text && (
          <span role="status" className="text-on-surface-variant text-xs">
            {check.text}
          </span>
        )}
      </div>
    </section>
  );
}

function Item({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-on-surface-variant text-xs">{label}</dt>
      <dd className="text-on-surface font-medium">{value}</dd>
    </div>
  );
}
