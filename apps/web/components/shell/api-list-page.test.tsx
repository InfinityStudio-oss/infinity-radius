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

import { ApiClientError } from "@/lib/api-client";
import { ApiListPage } from "./api-list-page";
import CustomersPage from "@/app/(app)/dashboard/customers/page";
import RoutersPage from "@/app/(app)/dashboard/network/routers/page";
import ActiveUsersPage from "@/app/(app)/dashboard/online-users/page";
import { ModuleUnavailable } from "./module-unavailable";

interface Row {
  id: string;
  name: string;
}

function envelope(rows: Row[], page = 1, totalPages = 1) {
  return { success: true, data: rows, meta: { page, page_size: 20, total: rows.length * totalPages, total_pages: totalPages } };
}

function renderList() {
  return renderWithProviders(
    <ApiListPage<Row>
      title="Things"
      apiPath="/api/v1/things"
      searchPlaceholder="Search things"
      columns={[{ key: "name", header: "Name" }]}
      emptyTitle="No things yet"
    />,
  );
}

describe("ApiListPage", () => {
  beforeEach(() => fetchMock.mockReset());

  it("loads the real endpoint with pagination params and renders rows", async () => {
    fetchMock.mockResolvedValue(envelope([{ id: "1", name: "Alpha" }]));
    renderList();

    expect(await screen.findByText("Alpha")).toBeInTheDocument();
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/things?page=1&page_size=20");
  });

  it("searches on the server after the user stops typing", async () => {
    fetchMock.mockResolvedValue(envelope([]));
    const user = userEvent.setup();
    renderList();
    await screen.findByText("No things yet");

    await user.type(screen.getByLabelText("Search things"), "alp");

    await waitFor(() => expect(fetchMock.mock.calls.at(-1)?.[0]).toBe("/api/v1/things?page=1&page_size=20&search=alp"), {
      timeout: 3000,
    });
    expect(await screen.findByText("No results", {}, { timeout: 3000 })).toBeInTheDocument();
    // Debounced: not one request per keystroke.
    expect(fetchMock.mock.calls.filter((c) => String(c[0]).includes("search=")).length).toBe(1);
  });

  it("pages through results", async () => {
    fetchMock.mockImplementation((path: string) =>
      Promise.resolve(path.includes("page=2") ? envelope([{ id: "2", name: "Beta" }], 2, 2) : envelope([{ id: "1", name: "Alpha" }], 1, 2)),
    );
    const user = userEvent.setup();
    renderList();
    await screen.findByText("Alpha");

    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Beta")).toBeInTheDocument();
    expect(screen.getByText(/Page 2 of 2/)).toBeInTheDocument();
  });

  it("stays on the page the user chose even if they click Next straight away", async () => {
    fetchMock.mockImplementation((path: string) =>
      Promise.resolve(path.includes("page=2") ? envelope([{ id: "2", name: "Beta" }], 2, 2) : envelope([{ id: "1", name: "Alpha" }], 1, 2)),
    );
    const user = userEvent.setup();
    renderList();
    await screen.findByText("Alpha");
    await user.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByText("Beta");

    // Outlast the search debounce: nothing typed, so the page must not reset.
    await new Promise((resolve) => setTimeout(resolve, 450));
    expect(screen.getByText("Beta")).toBeInTheDocument();
    expect(fetchMock.mock.calls.at(-1)?.[0]).toContain("page=2");
  });

  it("explains a permission refusal instead of a generic error", async () => {
    fetchMock.mockRejectedValue(new ApiClientError("Forbidden", 403));
    renderList();
    expect(await screen.findByText("You don't have access to this page")).toBeInTheDocument();
  });
});

describe("connected pages", () => {
  beforeEach(() => fetchMock.mockReset());

  it("Customers reads /api/v1/customers and shows names", async () => {
    fetchMock.mockResolvedValue({
      success: true,
      data: [
        {
          id: "c1",
          customer_number: "C-0001",
          first_name: "Amani",
          last_name: "Mushi",
          phone: "255712345678",
          email: null,
          username: null,
          status: "active",
          created_at: "2026-11-29T09:00:00Z",
        },
      ],
      meta: { page: 1, page_size: 20, total: 1, total_pages: 1 },
    });
    renderWithProviders(<CustomersPage />);
    expect(await screen.findByText("Amani Mushi")).toBeInTheDocument();
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/customers?page=1&page_size=20");
  });

  it("Active Users asks only for active sessions", async () => {
    fetchMock.mockResolvedValue(envelope([]));
    renderWithProviders(<ActiveUsersPage />);
    await screen.findByText("Nobody is connected right now");
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/sessions?page=1&page_size=20&status=active");
  });

  it("Routers says status is unmonitored without the Network Agent and keeps Add router", async () => {
    fetchMock.mockResolvedValue({
      success: true,
      data: {
        summary: {
          total: 0,
          online: 0,
          offline: 0,
          unknown: 0,
          setup_incomplete: 0,
          network_agent_configured: false,
          accounting_connected: false,
        },
        items: [],
      },
    });
    renderWithProviders(<RoutersPage />);
    expect(await screen.findByText(/Network Agent is not connected/i)).toBeInTheDocument();
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/routers/overview");
    expect(screen.getByRole("link", { name: "Add router" })).toHaveAttribute("href", "/dashboard/network/routers/add");
  });
});

describe("ModuleUnavailable", () => {
  it("says the module isn't available instead of showing an empty list", () => {
    renderWithProviders(
      <ModuleUnavailable
        title="Settlements"
        reason="Settlement reports aren't available yet."
        alternative={{ href: "/dashboard/finance/ledger", label: "View your ledger" }}
      />,
    );
    expect(screen.getByText("Not available yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /view your ledger/i })).toHaveAttribute("href", "/dashboard/finance/ledger");
  });
});
