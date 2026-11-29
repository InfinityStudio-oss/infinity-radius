"use client";

import { useMemo } from "react";
import { useTranslations } from "next-intl";
import type { DataTableColumn } from "@infinity-radius/ui";
import { StatusBadge } from "@infinity-radius/ui";
import { formatBytes, statusVariant } from "@/lib/format";
import { formatDateTime } from "@/lib/payment-gateways";
import { useStatusLabel } from "@/lib/use-status-label";

export interface SessionRow {
  id: string;
  session_identifier: string | null;
  ip_address: string | null;
  bytes_in: number | null;
  bytes_out: number | null;
  started_at: string | null;
  ended_at: string | null;
  status: string;
}

/** Localized session table columns, shared by Sessions and Active Users. */
export function useSessionColumns({ includeEnded = true } = {}): DataTableColumn<SessionRow>[] {
  const t = useTranslations("lists.sessions");
  const status = useStatusLabel();
  return useMemo(() => {
    const columns: DataTableColumn<SessionRow>[] = [
      { key: "session_identifier", header: t("session"), render: (r) => <span className="font-mono text-xs">{r.session_identifier ?? "—"}</span> },
      { key: "ip_address", header: t("ip"), render: (r) => <span className="font-mono text-xs">{r.ip_address ?? "—"}</span> },
      { key: "bytes_in", header: t("download"), align: "right", render: (r) => formatBytes(r.bytes_in) },
      { key: "bytes_out", header: t("upload"), align: "right", render: (r) => formatBytes(r.bytes_out) },
      { key: "started_at", header: t("started"), render: (r) => formatDateTime(r.started_at) },
      { key: "ended_at", header: t("ended"), render: (r) => (r.ended_at ? formatDateTime(r.ended_at) : "—") },
      {
        key: "status",
        header: t("status"),
        render: (r) => <StatusBadge variant={statusVariant(r.status)} label={status("generic", r.status)} />,
      },
    ];
    return includeEnded ? columns : columns.filter((c) => c.key !== "ended_at");
  }, [t, status, includeEnded]);
}
