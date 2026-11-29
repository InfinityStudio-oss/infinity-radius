"use client";

import { useTranslations } from "next-intl";

import { useState } from "react";
import { SegmentedTabs } from "@infinity-radius/ui";
import { CollectionsTrendChart } from "@/components/dashboard/collections-trend-chart";
import { SessionTrendChart } from "@/components/dashboard/session-trend-chart";

const TABS = [
  { value: "collections", labelKey: "tabCollections" },
  { value: "sessions", labelKey: "tabSessions" },
] as const;

/**
 * A single chart area with a segmented tab switcher, matching the
 * screenshot's compact-tabs treatment — switching between the two real
 * trend datasets this backend actually has
 * (GET /api/v1/dashboard/collections-trend and .../session-trend). No
 * "Bandwidth"/"Voucher Sales" tab is offered: there is no real dataset
 * behind either yet, and this never fabricates one just to fill a tab.
 */
export function CollectionsUsagePanel() {
  const t = useTranslations("dashboard.widgets");
  const [tab, setTab] = useState<(typeof TABS)[number]["value"]>("collections");

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <span className="text-on-surface-variant text-xs font-semibold uppercase tracking-wide">
          {tab === "collections" ? t("collectionsLast14") : t("sessionsLast14")}
        </span>
        <SegmentedTabs options={TABS.map((o) => ({ value: o.value, label: t(o.labelKey) }))} value={tab} onChange={(v) => setTab(v as typeof tab)} />
      </div>
      {tab === "collections" ? <CollectionsTrendChart /> : <SessionTrendChart />}
    </div>
  );
}
