"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { PageHeader, SegmentedTabs } from "@infinity-radius/ui";
import { LiveSessionsTable } from "@/components/network/live-sessions-table";
import { UnifiedLiveSessions } from "@/components/network/unified-live-sessions";

/** Live now: hotspot + PPPoE as routers report them. History: what RADIUS
 *  accounting has recorded (including ended sessions). */
export default function LiveSessionsPage() {
  const t = useTranslations("network.sessions");
  const tu = useTranslations("network.unified");
  const [tab, setTab] = useState("live");
  return (
    <div className="flex flex-col gap-5">
      <PageHeader title={t("title")} description={tu("description")} />
      <SegmentedTabs
        className="self-start"
        options={[
          { value: "live", label: tu("tabs.live") },
          { value: "history", label: tu("tabs.history") },
        ]}
        value={tab}
        onChange={setTab}
      />
      {tab === "live" ? <UnifiedLiveSessions /> : <LiveSessionsTable />}
    </div>
  );
}
