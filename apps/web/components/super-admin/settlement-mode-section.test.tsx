import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const fetchMock = vi.fn();
const mutateMock = vi.fn();

vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => fetchMock(...args),
    apiMutate: (...args: unknown[]) => mutateMock(...args),
  };
});

import { ApiClientError } from "@/lib/api-client";
import { SettlementModeSection } from "./settlement-mode-section";

const PATH = "/api/v1/tenants/t1/settlement-config";

function serve(data: unknown) {
  fetchMock.mockResolvedValue({ success: true, data });
}

describe("SettlementModeSection", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    mutateMock.mockReset();
  });

  it("shows direct settlement as the default when the tenant was never configured", async () => {
    serve(null);
    renderWithProviders(<SettlementModeSection tenantId="t1" payoutEnabled={false} />);
    const section = await screen.findByRole("region", { name: "Settlement mode" });
    expect(await within(section).findByText(/default — never changed/)).toBeInTheDocument();
    expect(within(section).getByRole("radio", { name: /Direct settlement/ })).toHaveAttribute("aria-checked", "true");
    expect(within(section).getByRole("radio", { name: /Platform-managed wallet/ })).toHaveAttribute("aria-checked", "false");
    expect(fetchMock.mock.calls[0]?.[0]).toBe(PATH);
  });

  it("switches to the managed wallet only after a written reason and confirmation", async () => {
    serve(null);
    mutateMock.mockResolvedValue({ success: true, data: {} });
    const onChanged = vi.fn();
    const user = userEvent.setup();
    renderWithProviders(<SettlementModeSection tenantId="t1" payoutEnabled={false} onChanged={onChanged} />);

    await user.click(await screen.findByRole("radio", { name: /Platform-managed wallet/ }));
    expect(screen.getByText("Switch from Direct settlement to Platform-managed wallet?")).toBeInTheDocument();
    expect(screen.getByText(/legally agreed/)).toBeInTheDocument();
    // Payout switch is off: say so.
    expect(screen.getByText(/Payout switch \(below\) is off/)).toBeInTheDocument();

    const confirm = screen.getByRole("button", { name: "Switch to Platform-managed wallet" });
    expect(confirm).toBeDisabled();
    expect(mutateMock).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText(/Reason/), "Agreed with tenant");
    expect(confirm).toBeEnabled();
    await user.click(confirm);

    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith(PATH, {
        accessToken: "tok",
        body: { mode: "platform_managed_wallet", notes: "Agreed with tenant" },
      }),
    );
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: /Switch to/ })).not.toBeInTheDocument();
  });

  it("cancel discards the pending change without calling the API", async () => {
    serve(null);
    const user = userEvent.setup();
    renderWithProviders(<SettlementModeSection tenantId="t1" payoutEnabled />);
    await user.click(await screen.findByRole("radio", { name: /Platform-managed wallet/ }));
    expect(screen.queryByText(/Payout switch \(below\) is off/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText(/Switch from/)).not.toBeInTheDocument();
    expect(mutateMock).not.toHaveBeenCalled();
  });

  it("shows the server's refusal when the wallet still holds funds", async () => {
    serve({
      id: "c1",
      mode: "platform_managed_wallet",
      effective_from: "2026-12-05T08:00:00Z",
      notes: "Agreed with tenant",
    });
    mutateMock.mockRejectedValue(
      new ApiClientError("This tenant's Infinity Billing wallet still holds funds.", 422),
    );
    const user = userEvent.setup();
    renderWithProviders(<SettlementModeSection tenantId="t1" payoutEnabled />);

    expect(await screen.findByText("“Agreed with tenant”")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /Direct settlement/ }));
    expect(screen.getByText(/refused while the wallet still holds funds/)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/Reason/), "Tenant asked to settle directly");
    await user.click(screen.getByRole("button", { name: "Switch to Direct settlement" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("still holds funds");
  });

  it("renders in Kiswahili", async () => {
    serve(null);
    renderWithProviders(<SettlementModeSection tenantId="t1" payoutEnabled />, { locale: "sw" });
    expect(await screen.findByRole("region", { name: "Mfumo wa malipo kwa mteja" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Pochi inayosimamiwa na jukwaa/ })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/admin\.(review|infrastructure)\./);
  });
});
