"use client";

import { Activity } from "lucide-react";
import { ApiListPage } from "@/components/shell/api-list-page";
import { SESSION_COLUMNS, SESSION_SOURCE_NOTE, type SessionRow } from "@/lib/session-columns";

export default function SessionsPage() {
  return (
    <ApiListPage<SessionRow>
      title="Sessions"
      description="Every WiFi session on your network, current and past."
      apiPath="/api/v1/sessions"
      searchPlaceholder="Search session ID or IP address…"
      columns={SESSION_COLUMNS}
      emptyIcon={<Activity size={28} />}
      emptyTitle="No sessions recorded"
      emptyDescription={SESSION_SOURCE_NOTE}
    />
  );
}
