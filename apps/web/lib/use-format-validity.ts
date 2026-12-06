"use client";

import { useTranslations } from "next-intl";
import { validityDisplay } from "@/lib/package-format";

/** "30 Days" / "Siku 30" — never a raw minute count. */
export function useFormatValidity(): (minutes: number | null | undefined) => string | null {
  const t = useTranslations("lists.packages.validityLabel");
  return (minutes) => {
    const parts = validityDisplay(minutes);
    return parts ? t(parts.unit, { count: parts.count }) : null;
  };
}
