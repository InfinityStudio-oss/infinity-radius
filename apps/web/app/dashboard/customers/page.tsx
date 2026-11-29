"use client";

import { UsersRound } from "lucide-react";
import { StatusBadge } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { formatDate, humanize, statusVariant } from "@/lib/format";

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
  return (
    <ApiListPage<CustomerRow>
      title="Customers"
      description="Everyone who has bought access on your network or been added by your team."
      apiPath="/api/v1/customers"
      searchPlaceholder="Search name, phone, email or customer number…"
      columns={[
        { key: "customer_number", header: "Customer #", render: (r) => <span className="font-mono text-xs">{r.customer_number ?? "—"}</span> },
        {
          key: "name",
          header: "Name",
          render: (r) => [r.first_name, r.last_name].filter(Boolean).join(" ") || r.username || "—",
        },
        { key: "phone", header: "Phone", render: (r) => r.phone ?? "—" },
        { key: "email", header: "Email", render: (r) => r.email ?? "—" },
        { key: "status", header: "Status", render: (r) => <StatusBadge variant={statusVariant(r.status)} label={humanize(r.status)} /> },
        { key: "created_at", header: "Joined", render: (r) => formatDate(r.created_at) },
      ]}
      emptyIcon={<UsersRound size={28} />}
      emptyTitle="No customers yet"
      emptyDescription="Customers appear here when they buy a package at your hotspot or your team adds them."
    />
  );
}
