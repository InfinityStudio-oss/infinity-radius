import { Suspense } from "react";
import { act, fireEvent, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const fetchMock = vi.fn();
const mutateMock = vi.fn();
const pushMock = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: pushMock, replace: vi.fn(), refresh: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/dashboard/network/access-points",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => fetchMock(...args),
    apiMutate: (...args: unknown[]) => mutateMock(...args),
  };
});

import AccessPointSetupPage from "@/app/(app)/dashboard/network/access-points/[id]/setup/page";
import AccessPointsPage from "@/app/(app)/dashboard/network/access-points/page";
import { stepSet, type AccessPointSetupGuide } from "@/lib/ap-setup";

const READY: AccessPointSetupGuide = {
  access_point_id: "ap-1234567890",
  name: "Lobby AP",
  vendor: "tp_link_omada",
  management_type: "standalone",
  mac_address: "AA:BB:CC:DD:EE:FF",
  ready: true,
  checks: [
    { key: "router_linked", ok: true, blocking: true },
    { key: "router_hotspot", ok: true, blocking: true },
    { key: "router_radius", ok: true, blocking: true },
    { key: "network_agent", ok: true, blocking: true },
    { key: "mac_recorded", ok: true, blocking: false },
  ],
  uplink: {
    router_id: "r1",
    router_name: "Main MikroTik",
    bridge_interface: "bridge-hotspot",
    client_network: "10.5.50.0/24",
    gateway_ip: "10.5.50.1",
    dns_servers: "1.1.1.1, 8.8.8.8",
  },
  authentication: {
    mode: "router_hotspot_radius",
    nas_router_name: "Main MikroTik",
    nas_address: "10.90.0.7",
    auth_port: 1812,
    accounting_port: 1813,
    shared_secret: "configured",
  },
  captive_portal_url: "https://www.infinitybilling.co.tz/captive-portal",
  walled_garden_domains: ["www.infinitybilling.co.tz", "api.example"],
  router_commands:
    '/ip/hotspot/ip-binding add mac-address=AA:BB:CC:DD:EE:FF type=bypassed comment="Infinity Billing AP: Lobby AP"',
};

const NOT_READY: AccessPointSetupGuide = {
  ...READY,
  mac_address: null,
  ready: false,
  // No router linked, so nothing downstream of it is set up either.
  checks: READY.checks.map((c) => ({ ...c, ok: false })),
  uplink: null,
  authentication: { ...READY.authentication, nas_router_name: null, nas_address: null, shared_secret: "not_configured" },
  router_commands: null,
};

async function renderGuide(guide: AccessPointSetupGuide, locale: "en" | "sw" = "en") {
  fetchMock.mockResolvedValue({ success: true, data: guide });
  await act(async () => {
    renderWithProviders(
      <Suspense fallback={null}>
        <AccessPointSetupPage params={Promise.resolve({ id: guide.access_point_id })} />
      </Suspense>,
      { locale },
    );
  });
}

beforeEach(() => {
  fetchMock.mockReset();
  mutateMock.mockReset();
  pushMock.mockReset();
});

describe("AP setup guide", () => {
  it("shows real network, RADIUS and portal settings without any secret", async () => {
    await renderGuide(READY);
    expect(await screen.findByText("Ready to connect")).toBeInTheDocument();
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/access-points/ap-1234567890/setup-guide");
    expect(screen.getByText("Main MikroTik: a port in bridge-hotspot")).toBeInTheDocument();
    expect(screen.getByText("10.5.50.0/24")).toBeInTheDocument();
    expect(screen.getByText("10.90.0.7")).toBeInTheDocument();
    expect(screen.getByText("1812")).toBeInTheDocument();
    expect(screen.getByText("1813")).toBeInTheDocument();
    expect(screen.getByText("Set on the router. Not needed on the access point.")).toBeInTheDocument();
    expect(screen.getByText("https://www.infinitybilling.co.tz/captive-portal")).toBeInTheDocument();
    expect(screen.getByText(READY.router_commands as string)).toBeInTheDocument();
    // No reveal control for a secret exists on this page.
    expect(screen.queryByRole("button", { name: /reveal|show secret/i })).not.toBeInTheDocument();
  });

  it("uses vendor-specific steps (TP-Link standalone)", async () => {
    await renderGuide(READY);
    expect(await screen.findByText("Use the EAP in standalone mode (not adopted by an Omada controller).")).toBeInTheDocument();
  });

  it("explains what is missing instead of pretending it is ready", async () => {
    await renderGuide(NOT_READY);
    expect(await screen.findByText("Setup required")).toBeInTheDocument();
    const linked = document.querySelector('[data-check="router_linked"]') as HTMLElement;
    expect(linked).toHaveAttribute("data-ok", "false");
    expect(within(linked).getByText("Edit the access point and choose the router it plugs into.")).toBeInTheDocument();
    expect(screen.getByText("Not set yet: finish the router's RADIUS step.")).toBeInTheDocument();
    expect(screen.getByText("Add this access point's MAC address to get the router command.")).toBeInTheDocument();
    expect(screen.getAllByText("Not set yet").length).toBeGreaterThan(0);
  });

  it("renders in Kiswahili", async () => {
    await renderGuide(READY, "sw");
    expect(await screen.findByText("Tayari kuunganishwa")).toBeInTheDocument();
    expect(screen.getByText("Imewekwa kwenye ruta. Haihitajiki kwenye access point.")).toBeInTheDocument();
  });

  it("picks the right step list", () => {
    expect(stepSet({ vendor: "tp_link_omada", management_type: "controller_managed" })).toEqual({ key: "controller", count: 3 });
    expect(stepSet({ vendor: "mikrotik", management_type: "router_managed" })).toEqual({ key: "mikrotik", count: 4 });
    expect(stepSet({ vendor: "other", management_type: "standalone" })).toEqual({ key: "other", count: 4 });
  });
});

describe("AP registration", () => {
  it("goes straight to the setup guide after registering", async () => {
    fetchMock.mockImplementation((path: string) =>
      Promise.resolve(
        path.startsWith("/api/v1/access-points")
          ? {
              success: true,
              data: {
                summary: { total: 0, online: 0, offline: 0, unknown: 0, active_clients: null, pending_sync: 0 },
                items: [],
                vendors: [],
                can_manage: true,
              },
            }
          : path.startsWith("/api/v1/routers/overview")
            ? { success: true, data: { summary: {}, items: [] } }
            : { success: true, data: [], meta: { page: 1, page_size: 100, total: 0, total_pages: 0 } },
      ),
    );
    mutateMock.mockResolvedValue({ success: true, data: { id: "new-ap" } });
    renderWithProviders(<AccessPointsPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Add access point/i }));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getAllByRole("textbox")[0] as HTMLElement, { target: { value: "Lobby AP" } });
    fireEvent.submit(dialog.querySelector("form") as HTMLFormElement);
    await vi.waitFor(() => expect(pushMock).toHaveBeenCalledWith("/dashboard/network/access-points/new-ap/setup"));
  });
});
