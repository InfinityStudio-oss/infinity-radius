"use client";

import { useTranslations } from "next-intl";

/** Payments that settle in the tenant's OWN provider account — never in
 * the Infinity Billing wallet. Mirrors TENANT_GATEWAY_PAYMENT_PROVIDERS in
 * apps/api/app/services/tenant_gateway_collections.py. */
export const OWN_GATEWAY_PROVIDERS = new Set(["INFINITYPAY"]);

export function isOwnGatewayPayment(provider: string | null | undefined): boolean {
  return Boolean(provider && OWN_GATEWAY_PROVIDERS.has(provider));
}

/** Every provider value the API can store, for filters. */
export const PAYMENT_PROVIDER_VALUES = ["SELCOM_COLLECTION", "INFINITYPAY"] as const;

/** Localized label for transactions.payment_provider ("—" when unknown/empty). */
export function useProviderLabel(): (value: string | null | undefined) => string {
  const t = useTranslations("payments.providers");
  return (value) => {
    if (!value) return "—";
    return t.has(value) ? t(value) : value;
  };
}
