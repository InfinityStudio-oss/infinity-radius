"use client";

import type { StatusVariant } from "@infinity-radius/ui";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import type { PaymentGatewaysOverview } from "@/lib/payment-gateways";

/** Mirrors app.core.enums.WithdrawalStatus — the existing state machine. */
export const WITHDRAWAL_STATUS_VARIANT: Record<string, StatusVariant> = {
  DRAFT: "neutral",
  PENDING_APPROVAL: "pending",
  APPROVED: "pending",
  PROCESSING: "pending",
  AMBIGUOUS: "warning",
  SUCCESS: "success",
  FAILED: "danger",
  REJECTED: "danger",
  CANCELLED: "neutral",
  REVERSED: "warning",
};

export const WITHDRAWAL_STATUS_LABEL: Record<string, string> = {
  DRAFT: "Awaiting confirmation",
  PENDING_APPROVAL: "Awaiting approval",
  APPROVED: "Approved",
  PROCESSING: "Processing",
  AMBIGUOUS: "Under review",
  SUCCESS: "Completed",
  FAILED: "Failed",
  REJECTED: "Rejected",
  CANCELLED: "Cancelled",
  REVERSED: "Reversed",
};

export type WithdrawalAvailability = "loading" | "available" | "not_enabled" | "paused" | "unknown";

export const WITHDRAWAL_AVAILABILITY_MESSAGE: Record<Exclude<WithdrawalAvailability, "available" | "loading">, string> = {
  not_enabled:
    "Settlements for your account are managed directly through your payment provider, so withdrawals through Infinity Billing don't apply.",
  paused: "Withdrawals are temporarily paused by the platform. Your balance is unaffected.",
  unknown: "Withdrawal availability couldn't be checked. Please refresh the page.",
};

/**
 * Whether this tenant can request an Infinity Billing withdrawal right
 * now — the same rule the API enforces (fund-custody mode, then the
 * platform payout switch). The server remains the authority; this only
 * stops the UI offering an action that would be refused.
 */
export function useWithdrawalAvailability(): WithdrawalAvailability {
  const { state, data } = useApiQuery<{ data: PaymentGatewaysOverview }>("/api/v1/payment-gateways");
  if (state === "loading") return "loading";
  if (state === "error" || !data) return "unknown";
  return data.data.infinity_billing.withdrawals;
}
