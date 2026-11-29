"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { Construction } from "lucide-react";
import { useTranslations } from "next-intl";
import { PageHeader } from "@infinity-radius/ui";

interface ModuleUnavailableProps {
  title: string;
  description?: string;
  /** Plain statement of what's missing — shown instead of an empty list. */
  reason: string;
  /** Where the closest real information lives today, if anywhere. */
  alternative?: { href: string; label: string };
  actions?: ReactNode;
}

/**
 * For modules with no backend yet. Says so plainly instead of rendering an
 * empty table, which would wrongly suggest "you have no data".
 */
export function ModuleUnavailable({ title, description, reason, alternative, actions }: ModuleUnavailableProps) {
  const t = useTranslations("common");
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={title} description={description} actions={actions} />
      <div className="border-outline-variant/60 flex flex-col items-center rounded-2xl border border-dashed px-6 py-12 text-center">
        <Construction size={28} className="text-on-surface-variant" aria-hidden="true" />
        <p className="text-on-surface mt-3 font-semibold">{t("notAvailableTitle")}</p>
        <p className="text-on-surface-variant mt-1 max-w-md text-sm">{reason}</p>
        {alternative && (
          <Link href={alternative.href} className="text-primary mt-4 text-sm font-semibold hover:underline">
            {alternative.label} →
          </Link>
        )}
      </div>
    </div>
  );
}
