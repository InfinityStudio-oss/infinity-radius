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

import { PppoeUsers, type PppoeAccount } from "./pppoe-users";

const ACCOUNT: PppoeAccount = {
  id: "a1",
  username: "asha.home",
  customer_id: "c1",
  customer_name: "Asha Juma",
  customer_phone: "255712345678",
  package_id: "p1",
  package_name: "Home 10 Mbps",
  router_id: "r1",
  router_name: "Main MikroTik",
  status: "ACTIVE",
  radius_sync_status: "synced",
  radius_sync_error: null,
  expires_at: "2027-01-05T08:00:00Z",
  suspended_reason: null,
  notes: null,
  password_changed_at: "2026-12-05T08:00:00Z",
  created_at: "2026-12-05T08:00:00Z",
};

function route({
  setup = { transport: "network_agent", can_provision: true, can_query_routers: true, can_manage: true },
  accounts = [ACCOUNT],
  live = { state: "ok", sessions: [{ account_id: "a1", username: "asha.home", address: "10.0.0.5", uptime: "2h" }], unreachable_routers: [] },
}: Record<string, unknown> = {}) {
  fetchMock.mockImplementation((path: string) => {
    if (path.startsWith("/api/v1/pppoe/setup")) return Promise.resolve({ success: true, data: setup });
    if (path.startsWith("/api/v1/pppoe/sessions")) return Promise.resolve({ success: true, data: live });
    if (path.startsWith("/api/v1/pppoe")) return Promise.resolve({ success: true, data: accounts, meta: { total: 1 } });
    if (path.startsWith("/api/v1/customers"))
      return Promise.resolve({
        success: true,
        data: [{ id: "c1", first_name: "Asha", last_name: "Juma", phone: "255712345678", customer_number: "C1" }],
      });
    if (path.startsWith("/api/v1/packages")) return Promise.resolve({ success: true, data: [{ id: "p1", name: "Home 10 Mbps", status: "active" }] });
    if (path.startsWith("/api/v1/routers")) return Promise.resolve({ success: true, data: [{ id: "r1", name: "Main MikroTik" }] });
    return Promise.reject(new Error(`unexpected ${path}`));
  });
}

describe("PppoeUsers", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    mutateMock.mockReset();
  });

  it("lists subscribers with live status and searches the API", async () => {
    route();
    const user = userEvent.setup();
    renderWithProviders(<PppoeUsers />);
    expect(await screen.findByText("asha.home")).toBeInTheDocument();
    expect(screen.getByText("Home 10 Mbps")).toBeInTheDocument();
    expect(screen.getByLabelText("Online now")).toBeInTheDocument();
    await user.type(screen.getByRole("searchbox", { name: /Search username/ }), "asha");
    await waitFor(() =>
      expect(fetchMock.mock.calls.some(([p]) => String(p).includes("/api/v1/pppoe?search=asha"))).toBe(true),
    );
  });

  it("shows Setup Required instead of pretending RADIUS works", async () => {
    route({
      setup: { transport: "unavailable", can_provision: false, can_query_routers: false, can_manage: true },
      accounts: [{ ...ACCOUNT, status: "PENDING", radius_sync_status: "setup_required" }],
      live: { state: "setup_required", sessions: [], unreachable_routers: [] },
    });
    renderWithProviders(<PppoeUsers />);
    expect(await screen.findByText("Setup required")).toBeInTheDocument();
    expect(await screen.findByText("RADIUS: setup required")).toBeInTheDocument();
    // No disconnect without the Network Agent.
    const actions = screen.getByRole("combobox", { name: "Actions for asha.home" });
    expect(within(actions).queryByRole("option", { name: "Disconnect session" })).not.toBeInTheDocument();
  });

  it("creates a user and reveals the password exactly once", async () => {
    route();
    mutateMock.mockResolvedValueOnce({ success: true, data: { account: ACCOUNT, password: "Xy7pQ2mR9kTz" } });
    const user = userEvent.setup();
    renderWithProviders(<PppoeUsers />);
    await user.click(await screen.findByRole("button", { name: "New PPPoE user" }));
    const dialog = screen.getByRole("dialog", { name: "New PPPoE user" });
    await waitFor(() => expect(within(dialog).getAllByRole("option").length).toBeGreaterThan(3));
    await user.selectOptions(within(dialog).getByRole("combobox", { name: "Customer" }), "c1");
    await user.type(within(dialog).getByLabelText(/^Username/), "asha.home");
    await user.selectOptions(within(dialog).getByLabelText("Package"), "p1");
    await user.selectOptions(within(dialog).getByLabelText("Router"), "r1");
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith("/api/v1/pppoe", {
        accessToken: "tok",
        body: {
          customer_id: "c1",
          package_id: "p1",
          router_id: "r1",
          username: "asha.home",
          password: null,
          send_sms: false,
        },
      }),
    );
    expect(await screen.findByTestId("pppoe-password")).toHaveTextContent("Xy7pQ2mR9kTz");
    expect(screen.getByText(/never sent by SMS/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByText("Xy7pQ2mR9kTz")).not.toBeInTheDocument();
  });

  it("confirms before suspending and reports a RADIUS problem honestly", async () => {
    route();
    mutateMock.mockResolvedValueOnce({
      success: true,
      data: { ...ACCOUNT, status: "SUSPENDED", radius_sync_status: "failed" },
    });
    const user = userEvent.setup();
    renderWithProviders(<PppoeUsers />);
    await user.selectOptions(await screen.findByRole("combobox", { name: "Actions for asha.home" }), "suspend");
    expect(mutateMock).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Suspend" }));
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith("/api/v1/pppoe/a1/suspend", { accessToken: "tok", body: {} }),
    );
    expect(await screen.findByText(/RADIUS was not updated/)).toBeInTheDocument();
  });

  it("read-only roles get no create button or actions", async () => {
    route({ setup: { transport: "network_agent", can_provision: true, can_query_routers: true, can_manage: false } });
    renderWithProviders(<PppoeUsers />);
    expect(await screen.findByText("asha.home")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New PPPoE user" })).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: /Actions for/ })).not.toBeInTheDocument();
  });

  it("uses the Swahili labels", async () => {
    route();
    renderWithProviders(<PppoeUsers />, { locale: "sw" });
    expect(await screen.findByRole("heading", { name: "Watumiaji wa PPPoE" })).toBeInTheDocument();
    for (const label of ["Jina la Mtumiaji", "Kifurushi", "Router", "Mwisho wa Huduma", "Inatumika"]) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
    expect(document.body.textContent).not.toMatch(/pppoe\./);
  });
});
