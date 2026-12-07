"use client";

import { useTranslations } from "next-intl";
import { PageHeader } from "@infinity-radius/ui";
import { SubscriptionCenter } from "@/components/subscription/subscription-center";

export default function SubscriptionPage() {
  const t = useTranslations("subscription");
  return (
    <div className="flex max-w-6xl flex-col gap-6">
      <PageHeader title={t("title")} description={t("description")} />
      <SubscriptionCenter />
    </div>
  );
}
