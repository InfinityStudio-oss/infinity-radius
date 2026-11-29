"use client";

import { Activity } from "lucide-react";
import { StatusBadge } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatBytes, humanize, statusVariant } from "@/lib/format";
import { formatDateTime } from "@/lib/payment-gateways";

interface SubscriptionRow {
  id: string;
  customer_id: string | null;
  package_id: string | null;
  status: string;
  activated_at: string | null;
  expires_at: string | null;
  bytes_used: number | null;
}

interface Named {
  id: string;
  name?: string;
  first_name?: string | null;
  last_name?: string | null;
  phone?: string | null;
}

/** id -> display name for the first 100 rows of a list (enough for the
 * names on one page of subscriptions in practice; unknown ids show "—"). */
function useNames(path: string, label: (row: Named) => string): Map<string, string> {
  const { data } = useApiQuery<{ data: Named[] }>(path);
  return new Map((data?.data ?? []).map((row) => [row.id, label(row)]));
}

export default function SubscriptionsPage() {
  const packages = useNames("/api/v1/packages?page_size=100", (p) => p.name ?? "—");
  const customers = useNames(
    "/api/v1/customers?page_size=100",
    (c) => [c.first_name, c.last_name].filter(Boolean).join(" ") || c.phone || "—",
  );

  return (
    <ApiListPage<SubscriptionRow>
      title="Subscriptions"
      description="Access each customer has bought — which package, and when it starts and ends."
      apiPath="/api/v1/subscriptions"
      columns={[
        {
          key: "customer_id",
          header: "Customer",
          render: (r) => (r.customer_id ? (customers.get(r.customer_id) ?? "—") : "—"),
        },
        {
          key: "package_id",
          header: "Package",
          render: (r) => (r.package_id ? (packages.get(r.package_id) ?? "—") : "—"),
        },
        {
          key: "status",
          header: "Status",
          render: (r) => <StatusBadge variant={statusVariant(r.status)} label={humanize(r.status)} />,
        },
        {
          key: "activated_at",
          header: "Activated",
          render: (r) => (r.activated_at ? formatDateTime(r.activated_at) : "—"),
        },
        {
          key: "expires_at",
          header: "Expires",
          render: (r) => (r.expires_at ? formatDateTime(r.expires_at) : "—"),
        },
        { key: "bytes_used", header: "Data used", align: "right", render: (r) => formatBytes(r.bytes_used) },
      ]}
      emptyIcon={<Activity size={28} />}
      emptyTitle="No subscriptions yet"
      emptyDescription="A subscription is created each time a customer buys a package or redeems a voucher."
    />
  );
}
