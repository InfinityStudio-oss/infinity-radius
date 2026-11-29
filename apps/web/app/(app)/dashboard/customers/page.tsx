"use client";

import { UsersRound } from "lucide-react";
import { StatusBadge } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { useTranslations } from "next-intl";
import { formatDate, statusVariant } from "@/lib/format";
import { useStatusLabel } from "@/lib/use-status-label";

interface CustomerRow {
  id: string;
  customer_number: string | null;
  first_name: string | null;
  last_name: string | null;
  phone: string | null;
  email: string | null;
  username: string | null;
  status: string;
  created_at: string;
}

export default function CustomersPage() {
  const t = useTranslations("lists.customers");
  const status = useStatusLabel();
  return (
    <ApiListPage<CustomerRow>
      title={t("title")}
      description={t("description")}
      apiPath="/api/v1/customers"
      searchPlaceholder={t("search")}
      columns={[
        { key: "customer_number", header: t("number"), render: (r) => <span className="font-mono text-xs">{r.customer_number ?? "—"}</span> },
        {
          key: "name",
          header: t("name"),
          render: (r) => [r.first_name, r.last_name].filter(Boolean).join(" ") || r.username || "—",
        },
        { key: "phone", header: t("phone"), render: (r) => r.phone ?? "—" },
        { key: "email", header: t("email"), render: (r) => r.email ?? "—" },
        { key: "status", header: t("status"), render: (r) => <StatusBadge variant={statusVariant(r.status)} label={status("generic", r.status)} /> },
        { key: "created_at", header: t("joined"), render: (r) => formatDate(r.created_at) },
      ]}
      emptyIcon={<UsersRound size={28} />}
      emptyTitle={t("empty")}
      emptyDescription={t("emptyBody")}
    />
  );
}
