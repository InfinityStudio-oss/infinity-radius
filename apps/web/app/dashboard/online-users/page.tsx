"use client";

import { UserRoundCheck } from "lucide-react";
import { ApiListPage } from "@/components/shell/api-list-page";
import { SESSION_COLUMNS, SESSION_SOURCE_NOTE, type SessionRow } from "@/lib/session-columns";

const ACTIVE = { status: "active" };

export default function ActiveUsersPage() {
  return (
    <ApiListPage<SessionRow>
      title="Active Users"
      description="Customers connected to your WiFi right now."
      apiPath="/api/v1/sessions"
      query={ACTIVE}
      searchPlaceholder="Search session ID or IP address…"
      columns={SESSION_COLUMNS.filter((c) => c.key !== "ended_at")}
      emptyIcon={<UserRoundCheck size={28} />}
      emptyTitle="Nobody is connected right now"
      emptyDescription={SESSION_SOURCE_NOTE}
    />
  );
}
