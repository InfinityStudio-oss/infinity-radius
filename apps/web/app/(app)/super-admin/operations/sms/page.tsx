"use client";

import { useTranslations } from "next-intl";
import { MessageSquare, ShieldCheck } from "lucide-react";
import { DataTable, PageHeader, StatusBadge } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";
import { InfoBanner } from "@/components/network/network-ui";

interface TenantSmsRow {
  tenant_id: string;
  tenant_name: string;
  provider: string | null;
  gateway_status: "active" | "pending_test" | "disabled" | "failed" | null;
  sender_id: string | null;
  last_verified_at: string | null;
  last_error: string | null;
  gateways: number;
  sent_30d: number;
  delivered_30d: number;
  failed_30d: number;
  not_sent_30d: number;
}

const VARIANT = { active: "success", pending_test: "warning", failed: "danger", disabled: "neutral" } as const;

/**
 * Platform view of tenant SMS: which provider each tenant connected, its
 * health and 30-day volume. Tenant credentials are never sent to this page
 * (the API never even loads them for it).
 */
export default function SuperAdminSmsPage() {
  const t = useTranslations("sms.admin");
  const tStatus = useTranslations("sms.gateways.status");
  const query = useApiQuery<ApiEnvelope<TenantSmsRow[]>>("/api/v1/super-admin/sms");
  const rows = (query.data?.data ?? []).map((r) => ({ ...r, id: r.tenant_id }));

  return (
    <div className="flex flex-col gap-5">
      <PageHeader title={t("title")} description={t("description")} />
      <InfoBanner icon={<ShieldCheck size={16} />} tone="info">
        {t("privacy")}
      </InfoBanner>
      <DataTable<TenantSmsRow & { id: string }>
        rows={rows}
        state={query.state === "loading" && !query.data ? "loading" : query.state === "error" ? "error" : rows.length === 0 ? "empty" : "success"}
        emptyState={{ icon: <MessageSquare size={28} />, title: t("emptyTitle"), description: t("emptyBody") }}
        errorState={{ title: t("loadError"), onRetry: query.refetch }}
        columns={[
          { key: "tenant", header: t("columns.tenant"), render: (r) => r.tenant_name },
          {
            key: "provider",
            header: t("columns.provider"),
            render: (r) => (
              <span className="flex flex-col">
                <span>{r.provider ?? t("none")}</span>
                {r.gateways > 1 && <span className="text-on-surface-variant text-xs">{t("more", { count: r.gateways })}</span>}
              </span>
            ),
          },
          {
            key: "status",
            header: t("columns.status"),
            render: (r) =>
              r.gateway_status ? (
                <span className="flex flex-col gap-0.5">
                  <StatusBadge variant={VARIANT[r.gateway_status]} label={tStatus(r.gateway_status)} />
                  {r.last_error && <span className="text-on-surface-variant font-mono text-[11px]">{r.last_error}</span>}
                </span>
              ) : (
                "—"
              ),
          },
          { key: "sender", header: t("columns.sender"), render: (r) => <span className="font-mono text-xs">{r.sender_id ?? "—"}</span> },
          { key: "verified", header: t("columns.verified"), render: (r) => (r.last_verified_at ? formatDateTime(r.last_verified_at) : "—") },
          { key: "sent", header: t("columns.sent"), align: "right", render: (r) => r.sent_30d + r.delivered_30d },
          { key: "delivered", header: t("columns.delivered"), align: "right", render: (r) => r.delivered_30d },
          { key: "failed", header: t("columns.failed"), align: "right", render: (r) => r.failed_30d },
          { key: "notSent", header: t("columns.notSent"), align: "right", render: (r) => r.not_sent_30d },
        ]}
      />
    </div>
  );
}
