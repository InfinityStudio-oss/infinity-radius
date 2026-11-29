import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const fetchMock = vi.fn();
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiFetch: (...args: unknown[]) => fetchMock(...args) };
});

import PaymentsPage from "./page";

const ROW = {
  id: "t1",
  reference: "col-abc123",
  transaction_type: "CAPTIVE_PORTAL",
  payment_provider: "SELCOM_COLLECTION",
  payer_phone_masked: "2557*****101",
  amount: "1500.00",
  currency: "TZS",
  status: "COMPLETED",
  activation_status: "FAILED",
  provider_reference: "MP123",
  created_at: "2026-11-29T09:00:00Z",
  completed_at: "2026-11-29T09:01:00Z",
};

function respond(rows: unknown[]) {
  return { data: rows, meta: { page: 1, page_size: 20, total: rows.length, total_pages: 1 } };
}

describe("PaymentsPage", () => {
  beforeEach(() => fetchMock.mockReset());

  it("loads real payments from the tenant payments API", async () => {
    fetchMock.mockResolvedValue(respond([ROW]));
    renderWithProviders(<PaymentsPage />);

    expect((await screen.findAllByText("col-abc123")).length).toBeGreaterThan(0);
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/payments?page=1&page_size=20");
    // Paid but access failed: both answers visible, never merged.
    expect(screen.getAllByText("Failed").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Infinity Billing Gateway").length).toBeGreaterThan(0);
  });

  it("sends filters to the API and explains an empty filtered result", async () => {
    fetchMock.mockResolvedValueOnce(respond([ROW])).mockResolvedValue(respond([]));
    const user = userEvent.setup();
    renderWithProviders(<PaymentsPage />);
    await screen.findAllByText("col-abc123");

    await user.selectOptions(screen.getByLabelText("Type"), "COLLECTION");

    await waitFor(() =>
      expect(fetchMock.mock.calls.at(-1)?.[0]).toBe(
        "/api/v1/payments?page=1&page_size=20&transaction_type=COLLECTION",
      ),
    );
    expect(await screen.findByText("No payments match these filters")).toBeInTheDocument();
  });

  it("renders in Kiswahili with mapped status and type labels", async () => {
    fetchMock.mockResolvedValue(respond([ROW]));
    renderWithProviders(<PaymentsPage />, { locale: "sw" });

    expect(await screen.findByRole("heading", { name: "Malipo" })).toBeInTheDocument();
    expect((await screen.findAllByText("Imekamilika")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Hotspot").length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/payments\.(columns|filters|types)\./);
  });
});
