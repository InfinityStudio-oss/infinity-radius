/**
 * Types and display helpers for the tenant Payment Gateways page. Mirrors
 * apps/api/app/schemas/payment_gateways.py. There is intentionally no type
 * here that can hold a credential VALUE coming back from the API — only
 * masked hints — so the UI cannot display a secret it was never sent.
 */
import type { StatusVariant } from "@infinity-radius/ui";

export interface CredentialFieldDef {
  key: string;
  label: string;
  secret: boolean;
  required: boolean;
  help_text: string | null;
  input_type: string;
  max_length: number;
}

export interface ProviderDef {
  key: string;
  name: string;
  category: string;
  description: string;
  availability: "available" | "coming_soon";
  capabilities: string[];
  environments: string[];
  requires_webhook: boolean;
  credential_fields: CredentialFieldDef[];
}

export type GatewayStatus =
  | "unverified"
  | "connected"
  | "invalid_credentials"
  | "provider_unavailable"
  | "configuration_incomplete";

export interface TenantGateway {
  id: string;
  provider: string;
  provider_name: string;
  display_name: string;
  environment: string;
  status: GatewayStatus;
  is_enabled: boolean;
  is_default: boolean;
  can_collect: boolean;
  capabilities: string[];
  credential_fields: CredentialFieldDef[];
  credential_hints: Record<string, string>;
  webhook_url: string | null;
  last_verified_at: string | null;
  last_webhook_at: string | null;
  credentials_rotated_at: string | null;
  created_at: string;
}

export interface InfinityBillingGateway {
  collections_enabled: boolean;
  settlement_mode: "direct_merchant_settlement" | "platform_managed_wallet";
  withdrawals: "available" | "not_enabled" | "paused";
  is_default: boolean;
}

export interface PaymentGatewaysOverview {
  credential_storage_available: boolean;
  can_manage: boolean;
  choice: {
    collection_gateway: "infinity_billing" | "tenant_gateway";
    gateway_id: string | null;
    explicit: boolean;
  };
  infinity_billing: InfinityBillingGateway;
  gateways: TenantGateway[];
}

export interface VerificationResult {
  outcome: "connected" | "invalid_credentials" | "provider_unavailable" | "configuration_incomplete";
  message: string;
  gateway: TenantGateway;
}

export const GATEWAY_STATUS: Record<GatewayStatus, { label: string; variant: StatusVariant }> = {
  connected: { label: "Connected", variant: "success" },
  unverified: { label: "Not verified", variant: "pending" },
  invalid_credentials: { label: "Invalid credentials", variant: "danger" },
  provider_unavailable: { label: "Provider unavailable", variant: "warning" },
  configuration_incomplete: { label: "Configuration incomplete", variant: "warning" },
};

export const WITHDRAWALS_LABEL: Record<InfinityBillingGateway["withdrawals"], string> = {
  available: "Available",
  paused: "Temporarily paused",
  not_enabled: "Settled directly",
};

export const CAPABILITY_LABEL: Record<string, string> = {
  collections: "Collections",
  status_check: "Status checks",
  webhooks: "Webhooks",
  refunds: "Refunds",
  payouts: "Payouts",
  balance: "Balance",
  mobile_money: "Mobile money",
  card: "Cards",
  bank: "Bank",
};

export function formatDateTime(value: string | null): string {
  if (!value) return "Never";
  return new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}
