import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const fetchMock = vi.fn();
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiFetch: (...args: unknown[]) => fetchMock(...args) };
});

import { ApiClientError } from "@/lib/api-client";
import { PaymentGatewayPanel } from "./payment-gateway-panel";

describe("PaymentGatewayPanel", () => {
  beforeEach(() => fetchMock.mockReset());

  it("shows the Infinity Billing Gateway when the tenant has no own default", async () => {
    fetchMock.mockResolvedValue({
      data: {
        credential_storage_available: true,
        can_manage: true,
        choice: { collection_gateway: "infinity_billing", gateway_id: null, explicit: false },
        infinity_billing: {
          collections_enabled: true,
          settlement_mode: "direct_merchant_settlement",
          withdrawals: "not_enabled",
          is_default: true,
        },
        gateways: [],
      },
    });
    renderWithProviders(<PaymentGatewayPanel />);

    expect(await screen.findByText("Infinity Billing Gateway")).toBeInTheDocument();
    expect(screen.getByText("Active")).toBeInTheDocument();
    expect(screen.getByText("Withdrawals: Settled directly")).toBeInTheDocument();
  });

  it("renders nothing for staff without access to payment settings", async () => {
    fetchMock.mockRejectedValue(new ApiClientError("Forbidden", 403));
    const { container } = renderWithProviders(<PaymentGatewayPanel />);

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
