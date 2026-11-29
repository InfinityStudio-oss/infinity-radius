"use client";

import { useCallback } from "react";
import { useTranslations } from "next-intl";
import { isKnownCollectionStatus } from "@/lib/collections/status";

/** Localized label + explanatory message for a Collection status. Stored
 * status values are untouched; unknown statuses get the "needs review" copy. */
export function useCollectionStatusText() {
  const t = useTranslations("payments.collections.statusUi");
  return useCallback(
    (status: string | null | undefined) => {
      const key = status && isKnownCollectionStatus(status) && t.has(`${status}.label`) ? status : "UNKNOWN";
      return { label: t(`${key}.label`), message: t(`${key}.message`) };
    },
    [t],
  );
}
