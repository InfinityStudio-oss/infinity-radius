"use client";

import { StatusBadge } from "@infinity-radius/ui";
import { presentCollectionStatus } from "@/lib/collections/status";
import { useCollectionStatusText } from "@/lib/collections/use-collection-status-text";

export interface CollectionStatusBadgeProps {
  status: string | null | undefined;
  pulse?: boolean;
}

/**
 * Renders any Collection status — including one this build doesn't know —
 * without ever falling back to something that reads as success.
 */
export function CollectionStatusBadge({ status, pulse }: CollectionStatusBadgeProps) {
  const presentation = presentCollectionStatus(status);
  const statusText = useCollectionStatusText();
  return (
    <StatusBadge
      variant={presentation.variant}
      label={statusText(status).label}
      pulse={pulse ?? presentation.isPolling}
    />
  );
}
