import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const fetchMock = vi.fn();
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiFetch: (...args: unknown[]) => fetchMock(...args) };
});

import AccessPointsPage from "@/app/(app)/dashboard/network/access-points/page";
import TpLinkEapsPage from "@/app/(app)/dashboard/network/tp-link/page";
import { LiveSessionsTable } from "./live-sessions-table";

const VENDORS = [
  { vendor: "mikrotik", name: "MikroTik", inventory: "supported", live_status: "setup_required", live_status_source: "network_agent", note: "" },
  { vendor: "tp_link_omada", name: "TP-Link Omada EAP", inventory: "supported", live_status: "coming_soon", live_status_source: "omada_controller", note: "" },
];

function overview(items: unknown[] = []) {
  return {
    success: true,
    data: {
      summary: { total: items.length, online: 0, offline: 0, unknown: items.length, active_clients: null, pending_sync: 0 },
      items,
      vendors: VENDORS,
      can_manage: true,
    },
  };
}

describe("network pages", () => {
  beforeEach(() => fetchMock.mockReset());

  it("Access Points shows No data for clients rather than zero", async () => {
    fetchMock.mockResolvedValue(overview());
    renderWithProviders(<AccessPointsPage />);
    expect(await screen.findByText("No access points yet")).toBeInTheDocument();
    expect(screen.getByText("No data")).toBeInTheDocument();
    expect(screen.getByText("Setup required")).toBeInTheDocument();
  });

  it("TP-Link page is Coming soon and shows the honest empty state", async () => {
    fetchMock.mockResolvedValue(overview());
    renderWithProviders(<TpLinkEapsPage />);
    expect(await screen.findByText("No TP-Link EAPs Connected")).toBeInTheDocument();
    expect(screen.getByText("Omada controller sync is coming soon")).toBeInTheDocument();
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/access-points?vendor=tp_link_omada");
  });

  it("Live Sessions says accounting is not connected instead of showing zeros", async () => {
    fetchMock.mockResolvedValue({
      success: true,
      data: {
        summary: { active: 0, closed: 0, accounting_connected: false, data_source: "radius_accounting" },
        items: [],
        total: 0,
        page: 1,
        page_size: 25,
      },
    });
    renderWithProviders(<LiveSessionsTable routerId="r1" />);
    expect(await screen.findByText("RADIUS accounting is not connected")).toBeInTheDocument();
    expect(screen.queryByText("Active now")).not.toBeInTheDocument();
    expect(fetchMock.mock.calls[0]?.[0]).toContain("router_id=r1");
  });
});
