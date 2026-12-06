import { fireEvent, screen, within } from "@testing-library/react";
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

import LiveSessionsPage from "@/app/(app)/dashboard/network/sessions/page";
import { disconnectTarget, type UnifiedLiveSessions, type UnifiedSessionRow } from "@/lib/network";

const HOTSPOT: UnifiedSessionRow = {
  id: "hotspot:r1:*1A",
  access_type: "hotspot",
  router_id: "r1",
  router_name: "Main MikroTik",
  site_name: "Sinza",
  session_id: "*1A",
  username: "255712345678",
  customer_id: "c1",
  customer_name: "Asha Juma",
  customer_phone: "255712345678",
  package_name: "Daily",
  subscription_id: "s1",
  subscription_status: "ACTIVE",
  pppoe_account_id: null,
  expires_at: "2026-12-07T10:00:00Z",
  ip_address: "10.5.50.20",
  mac_address: "AA:BB:CC:00:11:22",
  uptime: "1h30m",
  started_at: "2026-12-06T08:30:00Z",
  duration_seconds: 5400,
  bytes_in: 1048576,
  bytes_out: 2097152,
};

const PPPOE: UnifiedSessionRow = {
  ...HOTSPOT,
  id: "pppoe:r1:*2",
  access_type: "pppoe",
  session_id: "*2",
  username: "asha.home",
  package_name: "Home 10 Mbps",
  subscription_id: null,
  pppoe_account_id: "acc1",
  mac_address: "DE:AD:BE:EF:00:01",
  bytes_in: null,
  bytes_out: null,
};

const ANON: UnifiedSessionRow = {
  ...PPPOE,
  id: "pppoe:r1:*3",
  session_id: "*3",
  username: "someone-else",
  customer_id: null,
  customer_name: null,
  customer_phone: null,
  package_name: null,
  pppoe_account_id: null,
};

function live(over: Partial<UnifiedLiveSessions> = {}) {
  return {
    success: true,
    data: {
      state: "ok",
      missing: [],
      can_disconnect: true,
      unreachable_routers: [],
      fetched_at: "2026-12-06T10:00:00Z",
      summary: { total: 3, hotspot: 1, pppoe: 2 },
      items: [HOTSPOT, PPPOE, ANON],
      ...over,
    },
  };
}

beforeEach(() => {
  fetchMock.mockReset();
  mutateMock.mockReset();
});

describe("unified live sessions", () => {
  it("says exactly what is missing instead of an empty table", async () => {
    fetchMock.mockResolvedValue(live({ state: "setup_required", missing: ["network_agent", "routers"], items: [] }));
    renderWithProviders(<LiveSessionsPage />);
    expect(await screen.findByText("Live sessions: setup required")).toBeInTheDocument();
    expect(screen.getByText("The Network Agent is not connected, so routers cannot be asked who is online.")).toBeInTheDocument();
    expect(screen.getByText("No router has finished its WireGuard setup yet.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/sessions/unified");
  });

  it("lists hotspot and PPPoE sessions with honest traffic", async () => {
    fetchMock.mockResolvedValue(live({ unreachable_routers: ["Tower 2"] }));
    renderWithProviders(<LiveSessionsPage />);
    const hotspot = (await screen.findByText("255712345678", { selector: "span.font-mono" })).closest("tr") as HTMLElement;
    expect(within(hotspot).getByText("Hotspot")).toBeInTheDocument();
    expect(within(hotspot).getByText("Daily")).toBeInTheDocument();
    expect(within(hotspot).getByText("↓ 1.0 MB · ↑ 2.0 MB")).toBeInTheDocument();
    expect(within(hotspot).getByText("1h 30m")).toBeInTheDocument();
    const ppp = screen.getByText("asha.home").closest("tr") as HTMLElement;
    expect(within(ppp).getByText("PPPoE")).toBeInTheDocument();
    expect(within(ppp).getByText("Not reported")).toBeInTheDocument();
    const anon = screen.getByText("someone-else").closest("tr") as HTMLElement;
    expect(within(anon).getByText("Not a known customer")).toBeInTheDocument();
    expect(screen.getByText("Could not reach: Tower 2. Their sessions are not included.")).toBeInTheDocument();
  });

  it("filters by access type", async () => {
    fetchMock.mockResolvedValue(live());
    renderWithProviders(<LiveSessionsPage />);
    await screen.findByText("asha.home");
    fireEvent.click(screen.getAllByRole("button", { name: "PPPoE" })[0] as HTMLElement);
    expect(screen.getByText("asha.home")).toBeInTheDocument();
    expect(screen.getByText("someone-else")).toBeInTheDocument();
    expect(screen.queryByText("255712345678", { selector: "span.font-mono" })).not.toBeInTheDocument();
  });

  it("only enables Disconnect where network control exists", async () => {
    fetchMock.mockResolvedValue(live());
    renderWithProviders(<LiveSessionsPage />);
    const hs = await screen.findByRole("button", { name: "Disconnect 255712345678" });
    expect(hs).toBeEnabled();
    expect(screen.getByRole("button", { name: "Disconnect asha.home" })).toBeEnabled();
    const anon = screen.getByRole("button", { name: "Disconnect someone-else" });
    expect(anon).toBeDisabled();
    expect(anon).toHaveAttribute("title", "Network control unavailable");
  });

  it("disables every Disconnect for view-only roles", async () => {
    fetchMock.mockResolvedValue(live({ can_disconnect: false }));
    renderWithProviders(<LiveSessionsPage />);
    const buttons = await screen.findAllByRole("button", { name: /^Disconnect / });
    expect(buttons).toHaveLength(3);
    for (const b of buttons) expect(b).toBeDisabled();
  });

  it("disconnects a hotspot session through the router after confirmation", async () => {
    fetchMock.mockResolvedValue(live());
    mutateMock.mockResolvedValue({ success: true, data: { disconnected: true, detail: null } });
    renderWithProviders(<LiveSessionsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Disconnect 255712345678" }));
    expect(screen.getByText("Asha Juma will be logged out of Main MikroTik now. They can log in again while their package is valid.")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Disconnect" }).at(-1) as HTMLElement);
    await screen.findByText("Session disconnected.");
    expect(mutateMock).toHaveBeenCalledWith("/api/v1/sessions/hotspot/disconnect", {
      accessToken: "tok",
      body: { router_id: "r1", session_id: "*1A" },
    });
  });

  it("shows session details without fabricating PPPoE traffic", async () => {
    fetchMock.mockResolvedValue(live());
    renderWithProviders(<LiveSessionsPage />);
    const ppp = (await screen.findByText("asha.home")).closest("tr") as HTMLElement;
    fireEvent.click(within(ppp).getByRole("button", { name: "Details" }));
    const dialog = screen.getByRole("dialog", { name: "Session details" });
    expect(within(dialog).getByText("RADIUS, via Main MikroTik")).toBeInTheDocument();
    expect(within(dialog).getByText("PPPoE account")).toBeInTheDocument();
    expect(within(dialog).getByText("Routers don't report traffic for PPPoE sessions here.")).toBeInTheDocument();
  });

  it("routes disconnects to the right owned endpoint", () => {
    expect(disconnectTarget(PPPOE)).toEqual({ path: "/api/v1/pppoe/acc1/disconnect" });
    expect(disconnectTarget(ANON)).toBeNull();
    expect(disconnectTarget(HOTSPOT)?.path).toBe("/api/v1/sessions/hotspot/disconnect");
  });

  it("renders in Kiswahili", async () => {
    fetchMock.mockResolvedValue(live());
    renderWithProviders(<LiveSessionsPage />, { locale: "sw" });
    expect(await screen.findByText("Waliounganishwa sasa")).toBeInTheDocument();
    expect(screen.getByText("Sasa hivi")).toBeInTheDocument();
  });
});
