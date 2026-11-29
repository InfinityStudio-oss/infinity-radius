import { Database, HeartPulse, RadioTower, ServerCog } from "lucide-react";
import { getTranslations } from "next-intl/server";
import { PageHeader } from "@infinity-radius/ui";
import { OverviewMetricsGrid } from "@/components/shell/overview-metrics-grid";
import { AIProviderHealth } from "@/components/ai/ai-provider-health";

type HealthLabel = "radius" | "agents" | "database" | "gateway";

const SUBSYSTEMS = [
  {
    key: "radius_cluster",
    label: "radius" as HealthLabel,
    icon: <RadioTower size={18} />,
    accent: "secondary" as const,
  },
  {
    key: "network_agents",
    label: "agents" as HealthLabel,
    icon: <ServerCog size={18} />,
    accent: "tertiary" as const,
  },
  { key: "database", label: "database" as HealthLabel, icon: <Database size={18} />, accent: "primary" as const },
  {
    key: "payment_gateway",
    label: "gateway" as HealthLabel,
    icon: <HeartPulse size={18} />,
    accent: "warning" as const,
  },
];

export default async function SystemHealthPage() {
  const t = await getTranslations("admin.systemHealth");
  const metrics = SUBSYSTEMS.map((s) => ({ ...s, label: t(s.label) }));
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("description")} />
      <OverviewMetricsGrid overviewPath="/api/v1/super-admin/system-health" metrics={metrics} />
      <AIProviderHealth />
    </div>
  );
}
