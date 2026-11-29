"use client";

import { useCallback } from "react";
import { useTranslations } from "next-intl";
import { humanize } from "@/lib/format";

export type StatusKind = "collection" | "withdrawal" | "generic" | "gateway" | "access" | "tenant";

/**
 * Stored status code -> localized label. Display only: the stored enum
 * value is never changed. Unknown codes fall back to a humanized form of
 * the code rather than a raw key.
 */
export function useStatusLabel() {
  const t = useTranslations("status");
  return useCallback(
    (kind: StatusKind, value: string | null | undefined): string => {
      if (!value) return "—";
      const key = kind === "generic" ? `${kind}.${value.toLowerCase()}` : `${kind}.${value}`;
      return t.has(key) ? t(key) : humanize(value);
    },
    [t],
  );
}
