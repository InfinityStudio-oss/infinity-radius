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

import NetworkOverviewPage from "@/app/(app)/dashboard/network/page";
import AddDevicePage from "@/app/(app)/dashboard/network/devices/add/page";
import NetworkHealthPage from "@/app/(app)/dashboard/network/diagnostics/page";
import PackagesPage from "@/app/(app)/dashboard/billing/packages/page";
import VouchersPage from "@/app/(app)/dashboard/billing/vouchers/page";
import { packagePayload } from "@/components/billing/package-form-dialog";
import { TENANT_NAV } from "@/components/workspace/nav-config";
import { accessPointStatus, routerStatus } from "@/lib/device-status";
import type { AccessPoint, RouterOverviewRow } from "@/lib/network";
import { speedDisplay, validityDisplay, validityForForm } from "@/lib/package-format";

// --- fixtures -------------------------------------------------------------------------

const ROUTER: RouterOverviewRow = {
  id: "r1",
  name: "Main MikroTik",
  model: "hAP ax2",
  firmware_version: null,
  location_id: null,
  location_name: "Sinza",
  management_ip: null,
  status: "online",
  last_seen_at: null,
  provisioning_status: "completed",
  active_sessions: null,
  radius_state: "configured",
  hotspot_state: "configured",
  network_agent_state: "provisioned",
  access_point_count: 0,
};

function routerOverview(agent: boolean, items: RouterOverviewRow[] = [ROUTER]) {
  return {
    success: true,
    data: {
      summary: {
        total: items.length,
        online: items.filter((r) => r.status === "online").length,
        offline: 0,
        unknown: 0,
        setup_incomplete: 0,
        network_agent_configured: agent,
        accounting_connected: false,
      },
      items,
    },
  };
}

const AP_OVERVIEW = {
  success: true,
  data: {
    summary: { total: 0, online: 0, offline: 0, unknown: 0, active_clients: null, pending_sync: 0 },
    items: [],
    vendors: [
      { vendor: "mikrotik", name: "MikroTik", inventory: "supported", live_status: "setup_required", live_status_source: "network_agent", note: "" },
      { vendor: "tp_link_omada", name: "TP-Link Omada EAP", inventory: "supported", live_status: "coming_soon", live_status_source: "omada_controller", note: "" },
    ],
    can_manage: true,
  },
};

const SESSIONS = {
  success: true,
  data: {
    summary: { active: 0, closed: 0, accounting_connected: false, data_source: "radius_accounting" },
    items: [],
    total: 0,
    page: 1,
    page_size: 1,
  },
};

const ME = (roles: string[]) => ({
  success: true,
  data: { id: "u1", email: null, full_name: null, tenant_id: "t1", tenant_name: "Mwanga WiFi", roles },
});

const list = (data: unknown[]) => ({ success: true, data, meta: { page: 1, page_size: 20, total: data.length, total_pages: 1 } });

function route(table: Record<string, unknown>) {
  fetchMock.mockImplementation((path: string) => {
    const hit = Object.keys(table)
      .sort((a, b) => b.length - a.length)
      .find((prefix) => path.startsWith(prefix));
    return hit ? Promise.resolve(table[hit]) : Promise.reject(new Error(`unexpected ${path}`));
  });
}

beforeEach(() => {
  fetchMock.mockReset();
  mutateMock.mockReset();
});

// --- pure helpers ---------------------------------------------------------------------

describe("package formatting", () => {
  it("never shows raw minutes", () => {
    expect(validityDisplay(43200)).toEqual({ count: 30, unit: "days" });
    expect(validityDisplay(10080)).toEqual({ count: 7, unit: "days" });
    expect(validityDisplay(1440)).toEqual({ count: 1, unit: "days" });
    expect(validityDisplay(720)).toEqual({ count: 12, unit: "hours" });
    expect(validityDisplay(180)).toEqual({ count: 3, unit: "hours" });
    expect(validityDisplay(45)).toEqual({ count: 45, unit: "minutes" });
    expect(validityDisplay(null)).toBeNull();
  });

  it("uses 1 Mbps = 1,000 kbps, like MikroTik rate limits", () => {
    expect(speedDisplay(5000)).toBe("5 Mbps");
    expect(speedDisplay(1500)).toBe("1.5 Mbps");
    expect(speedDisplay(512)).toBe("512 Kbps");
    expect(speedDisplay(1_000_000)).toBe("1 Gbps");
    expect(speedDisplay(null)).toBeNull();
  });

  it("edits with the largest exact unit and sends human units to the server", () => {
    expect(validityForForm(43200)).toEqual({ value: "1", unit: "months" });
    expect(validityForForm(10080)).toEqual({ value: "1", unit: "weeks" });
    expect(validityForForm(180)).toEqual({ value: "3", unit: "hours" });
    const body = packagePayload({
      name: " Monthly ",
      description: "",
      price: "15000",
      validityValue: "30",
      validityUnit: "days",
      downValue: "5",
      downUnit: "mbps",
      upValue: "",
      upUnit: "mbps",
      dataValue: "",
      dataUnit: "gb",
      sessions: "2",
      activation: "immediate",
      status: "active",
      access: ["hotspot", "pppoe"],
    });
    expect(body).toMatchObject({
      name: "Monthly",
      validity: { value: 30, unit: "days" },
      download_speed: { value: "5", unit: "mbps" },
      upload_speed_kbps: null,
      bytes_limit: null,
      simultaneous_sessions: 2,
      access_types: ["hotspot", "pppoe"],
    });
  });
});

describe("unified device status", () => {
  it("a router row alone is never Online: no agent means Setup required", () => {
    expect(routerStatus(ROUTER, false)).toBe("SETUP_REQUIRED");
    expect(routerStatus({ ...ROUTER, network_agent_state: "setup_required" }, true)).toBe("SETUP_REQUIRED");
    expect(routerStatus({ ...ROUTER, provisioning_status: "in_progress" }, true)).toBe("PROVISIONING");
    expect(routerStatus(ROUTER, true)).toBe("ONLINE");
    expect(routerStatus({ ...ROUTER, status: "unknown" }, true)).toBe("UNKNOWN");
    expect(routerStatus({ ...ROUTER, status: "degraded" }, true)).toBe("DEGRADED");
  });

  it("access points report sync pending and setup required honestly", () => {
    const ap = { sync_state: "setup_required", status: "unknown" } as AccessPoint;
    expect(accessPointStatus(ap, false)).toBe("SETUP_REQUIRED");
    expect(accessPointStatus({ ...ap, sync_state: "pending" }, true)).toBe("SYNC_PENDING");
    expect(accessPointStatus({ ...ap, status: "online" }, true)).toBe("ONLINE");
  });
});

describe("navigation", () => {
  it("groups Network & Access into overview, devices, access services, experience and diagnostics", () => {
    const keys = TENANT_NAV.map((s) => s.key);
    const start = keys.indexOf("network");
    expect(keys.slice(start, start + 5)).toEqual(["network", "devices", "accessServices", "experience", "networkDiagnostics"]);
    const hrefs = TENANT_NAV.flatMap((s) => s.items.map((i) => i.href));
    expect(new Set(hrefs).size).toBe(hrefs.length); // no page listed twice
  });
});

// --- pages ----------------------------------------------------------------------------

describe("Network overview", () => {
  it("shows Setup required instead of fake online counts when the agent is missing", async () => {
    route({
      "/api/v1/routers/overview": routerOverview(false),
      "/api/v1/access-points": AP_OVERVIEW,
      "/api/v1/sessions/live": SESSIONS,
      "/api/v1/pppoe": list([{ id: "p1" }, { id: "p2" }]),
    });
    renderWithProviders(<NetworkOverviewPage />);
    expect(await screen.findByText("Network infrastructure: setup required")).toBeInTheDocument();
    expect(screen.getByText("Main MikroTik")).toBeInTheDocument();
    const row = screen.getByText("Main MikroTik").closest("tr") as HTMLElement;
    expect(within(row).getByText("Setup required")).toBeInTheDocument();
    expect(within(row).queryByText("Online")).not.toBeInTheDocument();
    expect(screen.getByText("Connected Routers").parentElement).toHaveTextContent("Unavailable");
    expect(screen.getByText("PPPoE Users").parentElement).toHaveTextContent("2");
  });

  it("renders in Kiswahili", async () => {
    route({
      "/api/v1/routers/overview": routerOverview(false),
      "/api/v1/access-points": AP_OVERVIEW,
      "/api/v1/sessions/live": SESSIONS,
      "/api/v1/pppoe": list([]),
    });
    renderWithProviders(<NetworkOverviewPage />, { locale: "sw" });
    expect(await screen.findByText("Ruta Zilizounganishwa")).toBeInTheDocument();
    expect(screen.getByText("Ongeza Kifaa")).toBeInTheDocument();
    expect(screen.getAllByText("Usanidi Unahitajika").length).toBeGreaterThan(0);
  });
});

describe("Add Device", () => {
  it("offers four device types and never presents Omada as operational", async () => {
    route({ "/api/v1/routers/overview": routerOverview(false), "/api/v1/access-points": AP_OVERVIEW });
    renderWithProviders(<AddDevicePage />);
    expect(await screen.findByText("The Network Agent is not connected yet. You can register a device now, but it will show Setup Required until the agent verifies it.")).toBeInTheDocument();
    for (const title of ["MikroTik Router", "Access Point", "TP-Link Omada EAP", "RADIUS / PPPoE NAS"]) {
      expect(screen.getByRole("heading", { name: title })).toBeInTheDocument();
    }
    const omada = screen.getByRole("heading", { name: "TP-Link Omada EAP" }).closest("li") as HTMLElement;
    expect(within(omada).getByText("Coming soon")).toBeInTheDocument();
    expect(within(omada).getByRole("link", { name: /Start setup/ })).toHaveAttribute(
      "href",
      "/dashboard/network/access-points?add=tp_link_omada",
    );
    const mikrotik = screen.getByRole("heading", { name: "MikroTik Router" }).closest("li") as HTMLElement;
    expect(within(mikrotik).getByText("Setup required")).toBeInTheDocument();
    expect(within(mikrotik).getByRole("link", { name: /Start setup/ })).toHaveAttribute("href", "/dashboard/network/routers/add");
  });
});

describe("Network health", () => {
  it("lists safe checks and per-router results without secrets", async () => {
    route({ "/api/v1/routers/overview": routerOverview(false) });
    const { container } = renderWithProviders(<NetworkHealthPage />);
    expect(await screen.findByText("Per-router checks")).toBeInTheDocument();
    expect(container.querySelector('[data-check="agent"]')).toHaveAttribute("data-result", "missing");
    expect(container.querySelector('[data-check="radius"]')).toHaveAttribute("data-result", "missing");
    expect(container.querySelector('[data-check="provisioning"]')).toHaveAttribute("data-result", "ok");
    // Secrets are only ever summarised as a state, never shown.
    const row = screen.getByText("Main MikroTik").closest("tr") as HTMLElement;
    expect(within(row).getByText("Provisioned")).toBeInTheDocument();
    expect(within(row).getAllByText("Configured")).toHaveLength(2);
    expect(within(row).getByText("Setup required")).toBeInTheDocument();
  });
});

const PACKAGE = {
  id: "pk1",
  name: "Monthly Unlimited",
  description: null,
  price_tzs: "15000.00",
  duration_minutes: 43200,
  bytes_limit: null,
  download_speed_kbps: 5000,
  upload_speed_kbps: 5000,
  simultaneous_sessions: 1,
  activation_type: "immediate",
  status: "active",
  access_types: ["hotspot", "pppoe"],
};

describe("Packages", () => {
  it("shows human validity, speeds and access types, with edit for managers", async () => {
    route({ "/api/v1/auth/me": ME(["TENANT_ADMIN"]), "/api/v1/packages": list([PACKAGE]) });
    renderWithProviders(<PackagesPage />);
    expect(await screen.findByText("Monthly Unlimited")).toBeInTheDocument();
    expect(screen.getByText("30 Days")).toBeInTheDocument();
    expect(screen.getAllByText("5 Mbps")).toHaveLength(2);
    expect(screen.getByText("Hotspot · PPPoE")).toBeInTheDocument();
    expect(screen.queryByText("43200")).not.toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Edit Monthly Unlimited" })).toBeInTheDocument();
  });

  it("hides create/edit from roles that cannot manage packages", async () => {
    route({ "/api/v1/auth/me": ME(["CASHIER"]), "/api/v1/packages": list([PACKAGE]) });
    renderWithProviders(<PackagesPage />);
    expect(await screen.findByText("Monthly Unlimited")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Create Package/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Edit/ })).not.toBeInTheDocument();
  });

  it("creates a package with human units", async () => {
    route({ "/api/v1/auth/me": ME(["TENANT_OWNER"]), "/api/v1/packages": list([]) });
    mutateMock.mockResolvedValue({ success: true, data: PACKAGE });
    renderWithProviders(<PackagesPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Create Package/ }));
    fireEvent.change(screen.getByLabelText("Package name"), { target: { value: "Weekly" } });
    fireEvent.change(screen.getByLabelText("Price (TZS)"), { target: { value: "5000" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Validity" }), { target: { value: "7" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Download" }), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Package created.");
    const [path, options] = mutateMock.mock.calls[0] as [string, { method: string; body: Record<string, unknown> }];
    expect(path).toBe("/api/v1/packages");
    expect(options.method).toBe("POST");
    expect(options.body).toMatchObject({
      name: "Weekly",
      price_tzs: "5000",
      validity: { value: 7, unit: "days" },
      download_speed: { value: "3", unit: "mbps" },
      access_types: ["hotspot", "voucher", "pppoe"],
    });
    expect(options.body).not.toHaveProperty("upload_speed_kbps");
  });

  it("shows Kiswahili validity", async () => {
    route({ "/api/v1/auth/me": ME(["TENANT_ADMIN"]), "/api/v1/packages": list([PACKAGE]) });
    renderWithProviders(<PackagesPage />, { locale: "sw" });
    expect(await screen.findByText("Siku 30")).toBeInTheDocument();
    expect(screen.getByText("Vifurushi")).toBeInTheDocument();
  });
});

const VOUCHER = (over: Record<string, unknown>) => ({
  id: "v1",
  batch_id: "b1",
  code: "IBAAAA1111",
  status: "UNUSED",
  lifecycle: "AVAILABLE",
  package_name: "Daily",
  customer_name: null,
  redeemed_at: null,
  expires_at: null,
  bytes_used: null,
  created_at: "2026-12-01T08:00:00Z",
  ...over,
});

describe("Vouchers", () => {
  it("shows one clear lifecycle per code and only offers revoke on available codes", async () => {
    route({
      "/api/v1/auth/me": ME(["TENANT_ADMIN"]),
      "/api/v1/vouchers/batches": list([]),
      "/api/v1/vouchers/codes": list([
        VOUCHER({}),
        VOUCHER({ id: "v2", code: "IBBBBB2222", status: "USED", lifecycle: "ACTIVE", customer_name: "Asha Juma", bytes_used: 1048576 }),
        VOUCHER({ id: "v3", code: "IBCCCC3333", status: "USED", lifecycle: "EXPIRED" }),
      ]),
    });
    renderWithProviders(<VouchersPage />);
    expect(await screen.findByText("IBAAAA1111")).toBeInTheDocument();
    const available = screen.getByText("IBAAAA1111").closest("tr") as HTMLElement;
    const active = screen.getByText("IBBBBB2222").closest("tr") as HTMLElement;
    const expired = screen.getByText("IBCCCC3333").closest("tr") as HTMLElement;
    expect(within(available).getByText("Available")).toBeInTheDocument();
    expect(await within(available).findByRole("button", { name: "Revoke IBAAAA1111" })).toBeInTheDocument();
    expect(within(available).getByRole("link", { name: /Print/ })).toHaveAttribute("href", "/dashboard/billing/vouchers/print/b1");
    expect(within(active).getByText("Active")).toBeInTheDocument();
    expect(within(active).getByText("Asha Juma")).toBeInTheDocument();
    expect(within(active).getByText("1.0 MB")).toBeInTheDocument();
    expect(within(active).queryByRole("button")).not.toBeInTheDocument();
    expect(within(expired).getByText("Expired")).toBeInTheDocument();
    expect(within(expired).queryByRole("button")).not.toBeInTheDocument();
  });

  it("revokes after confirmation", async () => {
    route({
      "/api/v1/auth/me": ME(["TENANT_OWNER"]),
      "/api/v1/vouchers/batches": list([]),
      "/api/v1/vouchers/codes": list([VOUCHER({})]),
    });
    mutateMock.mockResolvedValue({ success: true, data: VOUCHER({ status: "VOID", lifecycle: "REVOKED" }) });
    renderWithProviders(<VouchersPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Revoke IBAAAA1111" }));
    expect(screen.getByText("Code IBAAAA1111 will stop working immediately. This cannot be undone.")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Revoke" }).at(-1) as HTMLElement);
    await screen.findByText("Voucher revoked.");
    expect(mutateMock.mock.calls[0]?.[0]).toBe("/api/v1/vouchers/codes/v1/revoke");
  });

  it("cashiers can print but not revoke", async () => {
    route({
      "/api/v1/auth/me": ME(["CASHIER"]),
      "/api/v1/vouchers/batches": list([]),
      "/api/v1/vouchers/codes": list([VOUCHER({})]),
    });
    renderWithProviders(<VouchersPage />);
    const row = (await screen.findByText("IBAAAA1111")).closest("tr") as HTMLElement;
    expect(await within(row).findByRole("link", { name: /Print/ })).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: /Revoke/ })).not.toBeInTheDocument();
  });

  it("explains the lifecycle in Kiswahili", async () => {
    route({
      "/api/v1/auth/me": ME(["TENANT_ADMIN"]),
      "/api/v1/vouchers/batches": list([]),
      "/api/v1/vouchers/codes": list([VOUCHER({ status: "VOID", lifecycle: "REVOKED" })]),
    });
    renderWithProviders(<VouchersPage />, { locale: "sw" });
    expect(await screen.findByText("Mzunguko wa vocha")).toBeInTheDocument();
    expect(screen.getAllByText("Imebatilishwa").length).toBeGreaterThan(0);
  });
});
