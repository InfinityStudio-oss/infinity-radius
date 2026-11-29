"use client";

import { History } from "lucide-react";
import { useTranslations } from "next-intl";
import { ApiListPage } from "@/components/shell/api-list-page";
import { formatDateTime } from "@/lib/payment-gateways";

interface AuditRow {
  id: string;
  tenant_id: string | null;
  actor_id: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  metadata: Record<string, unknown> | null;
  created_at: string;
}

function shortId(value: string | null): string {
  return value ? value.slice(0, 8) : "—";
}

function summarize(metadata: Record<string, unknown> | null): string {
  if (!metadata || Object.keys(metadata).length === 0) return "—";
  const text = JSON.stringify(metadata);
  return text.length > 120 ? `${text.slice(0, 117)}…` : text;
}

export default function AuditLogsPage() {
  const t = useTranslations("admin.auditLogs");
  return (
    <ApiListPage<AuditRow>
      title={t("title")}
      description={t("description")}
      apiPath="/api/v1/super-admin/audit-logs"
      searchPlaceholder={t("search")}
      pageSize={50}
      columns={[
        { key: "created_at", header: t("time"), render: (r) => <span className="text-xs">{formatDateTime(r.created_at)}</span> },
        { key: "action", header: t("action"), render: (r) => <span className="font-mono text-xs">{r.action}</span> },
        { key: "target_type", header: t("target"), render: (r) => r.target_type ?? "—" },
        {
          key: "tenant_id",
          header: t("tenant"),
          render: (r) => <span className="font-mono text-xs" title={r.tenant_id ?? undefined}>{shortId(r.tenant_id)}</span>,
        },
        {
          key: "actor_id",
          header: t("actor"),
          render: (r) => <span className="font-mono text-xs" title={r.actor_id ?? undefined}>{shortId(r.actor_id)}</span>,
        },
        {
          key: "metadata",
          header: t("details"),
          render: (r) => <span className="text-on-surface-variant font-mono text-[11px]">{summarize(r.metadata)}</span>,
        },
      ]}
      emptyIcon={<History size={28} />}
      emptyTitle={t("empty")}
    />
  );
}
