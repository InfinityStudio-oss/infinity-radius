"use client";

import { useTranslations } from "next-intl";
import { PageHeader } from "@infinity-radius/ui";
import { PreferencesSettings } from "@/components/preferences/preferences-settings";
import { AIKnowledgeSettings } from "@/components/ai/ai-knowledge-settings";

export default function SettingsPage() {
  const t = useTranslations("settings");
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <PageHeader title={t("title")} description={t("description")} />
      <PreferencesSettings />
      <AIKnowledgeSettings />
    </div>
  );
}
