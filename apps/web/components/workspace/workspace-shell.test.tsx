import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const fetchMock = vi.fn();
vi.mock("next/image", () => ({
  // eslint-disable-next-line @next/next/no-img-element
  default: (props: Record<string, unknown>) => <img alt={String(props.alt ?? "")} />,
}));
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiFetch: (...args: unknown[]) => fetchMock(...args) };
});

import { renderWithProviders } from "@/test/render";
import { WorkspaceShell } from "./workspace-shell";

const NOTIFICATIONS = [
  {
    id: "payment:1:FAILED",
    type: "payment_failed",
    occurred_at: new Date().toISOString(),
    amount: "25000.00",
    currency: "TZS",
    status: "FAILED",
    name: null,
    customer: "2557*****678",
    expires_at: null,
  },
];

function serve(roles: string[], extra: Record<string, unknown> = {}) {
  fetchMock.mockImplementation((path: string) => {
    if (path === "/api/v1/auth/me") {
      return Promise.resolve({
        data: {
          id: "user-1",
          email: "owner@isp.co.tz",
          full_name: "Amani Mushi",
          tenant_id: "t1",
          tenant_name: "ABC Internet Ltd",
          tenant_status: "ACTIVE",
          roles,
        },
      });
    }
    if (path === "/api/v1/workspace/notifications") return Promise.resolve({ data: { items: NOTIFICATIONS } });
    if (path.startsWith("/api/v1/workspace/search")) {
      return Promise.resolve({
        data: {
          hits: [
            { type: "customer", id: "c1", title: "John Mussa", subtitle: "CUS-00123", status: "active", amount: null, currency: null },
            { type: "payment", id: "p1", title: "col-abc", subtitle: null, status: "COMPLETED", amount: "25000.00", currency: "TZS" },
          ],
        },
      });
    }
    return Promise.resolve(extra[path] ?? { data: [] });
  });
}

// The first render compiles the icon set; give the suite headroom.
describe("WorkspaceShell", { timeout: 60_000 }, () => {
  beforeEach(() => {
    fetchMock.mockReset();
    localStorage.clear();
  });

  it("shows tenant identity, role and translated navigation", async () => {
    serve(["TENANT_OWNER"]);
    renderWithProviders(<WorkspaceShell variant="tenant">page</WorkspaceShell>, { locale: "sw" });

    expect(await screen.findByText("ABC Internet Ltd")).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Menyu kuu" });
    expect(within(nav).getByRole("link", { name: "Dashibodi" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Utoaji wa Fedha" })).toBeInTheDocument();
    expect(screen.getByText("Mmiliki")).toBeInTheDocument(); // role, localized
    // White-label: the sidebar carries the ISP's own name, not the platform logo.
    expect(screen.getByRole("link", { name: "ABC Internet Ltd" })).toHaveAttribute("href", "/dashboard");
    expect(screen.getByText("AI")).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /Infinity Billing/i })).not.toBeInTheDocument();
  });

  it("hides modules the role cannot use", async () => {
    serve(["NETWORK_TECHNICIAN"]);
    renderWithProviders(<WorkspaceShell variant="tenant">page</WorkspaceShell>);

    const nav = screen.getByRole("navigation", { name: "Main navigation" });
    await screen.findByText("Network Operator");
    expect(within(nav).getByRole("link", { name: "MikroTik Routers" })).toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "Payments" })).not.toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "Withdrawals" })).not.toBeInTheDocument();
  });

  it("collapses the sidebar to icons and remembers it", async () => {
    serve(["TENANT_OWNER"]);
    const user = userEvent.setup();
    renderWithProviders(<WorkspaceShell variant="tenant">page</WorkspaceShell>);

    await user.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toHaveAttribute("aria-pressed", "true");
    expect(document.cookie).toContain("ib-sidebar=compact");
    // Labels stay available to screen readers and as tooltips.
    expect(screen.getByRole("link", { name: "Customers" })).toHaveAttribute("title", "Customers");
  });

  it("opens the command palette with Ctrl+K and searches tenant data on the server", async () => {
    serve(["TENANT_OWNER"]);
    const user = userEvent.setup();
    renderWithProviders(<WorkspaceShell variant="tenant">page</WorkspaceShell>);
    await screen.findByText("ABC Internet Ltd");

    await user.keyboard("{Control>}k{/Control}");
    const palette = screen.getByRole("dialog", { name: "Command palette" });
    await user.type(within(palette).getByRole("combobox"), "john");

    expect(await within(palette).findByText("John Mussa")).toBeInTheDocument();
    expect(within(palette).getByText(/Customer · CUS-00123 · Active/)).toBeInTheDocument();
    expect(within(palette).getByText(/Payment · TZS.25,000 · Completed/)).toBeInTheDocument();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/v1/workspace/search?q=john", expect.anything()));
  });

  it("only offers palette actions the role may perform", async () => {
    serve(["NETWORK_TECHNICIAN"]);
    const user = userEvent.setup();
    renderWithProviders(<WorkspaceShell variant="tenant">page</WorkspaceShell>);
    await screen.findByText("Network Operator");

    await user.keyboard("{Control>}k{/Control}");
    const palette = screen.getByRole("dialog", { name: "Command palette" });
    expect(within(palette).getByRole("option", { name: "Add router" })).toBeInTheDocument();
    expect(within(palette).queryByRole("option", { name: "Collect payment" })).not.toBeInTheDocument();
    expect(within(palette).queryByRole("option", { name: "Request withdrawal" })).not.toBeInTheDocument();
  });

  it("shows unread notifications and marks them read", async () => {
    serve(["TENANT_OWNER"]);
    const user = userEvent.setup();
    renderWithProviders(<WorkspaceShell variant="tenant">page</WorkspaceShell>);

    const bell = await screen.findByRole("button", { name: "Notifications" });
    await waitFor(() => expect(within(bell).getByText("1")).toBeInTheDocument());
    await user.click(bell);
    const panel = screen.getByRole("region", { name: "Notifications" });
    expect(within(panel).getByText("Payment failed")).toBeInTheDocument();
    expect(within(panel).getByText(/TZS.25,000 from 2557\*\*\*\*\*678/)).toBeInTheDocument();

    await user.click(within(panel).getByRole("button", { name: "Mark all as read" }));
    await waitFor(() => expect(within(bell).queryByText("1")).not.toBeInTheDocument());
  });

  it("launcher and profile menu respect the user and include sign out", async () => {
    serve(["ACCOUNTANT"]);
    const user = userEvent.setup();
    renderWithProviders(<WorkspaceShell variant="tenant">page</WorkspaceShell>);
    await screen.findByText("Finance");

    await user.click(screen.getByRole("button", { name: "Modules" }));
    const launcher = screen.getByRole("region", { name: "Modules" });
    expect(within(launcher).getByRole("link", { name: "Withdrawals" })).toBeInTheDocument();
    expect(within(launcher).queryByRole("link", { name: "Payments" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Account: Amani Mushi/ }));
    const profile = screen.getByRole("region", { name: /Account: Amani Mushi/ });
    expect(within(profile).getByText("Finance · ABC Internet Ltd")).toBeInTheDocument();
    expect(within(profile).getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    for (const name of ["Standard", "Light", "Dark"]) {
      expect(within(profile).getByRole("radio", { name })).toBeInTheDocument();
    }
  });

  it("Super Admin mode has no tenant search or tenant notifications", async () => {
    serve(["SUPER_ADMIN"]);
    const user = userEvent.setup();
    renderWithProviders(<WorkspaceShell variant="admin">page</WorkspaceShell>);
    await screen.findAllByText("Platform Admin");
    expect(screen.getByRole("link", { name: "Platform Admin" })).toHaveAttribute("href", "/super-admin");
    expect(screen.queryByRole("img", { name: /Infinity Billing/i })).not.toBeInTheDocument();

    expect(screen.queryByRole("button", { name: "Notifications" })).not.toBeInTheDocument();
    await user.keyboard("{Control>}k{/Control}");
    await user.type(within(screen.getByRole("dialog")).getByRole("combobox"), "tenants");
    expect(within(screen.getByRole("dialog")).getByRole("option", { name: "Tenants" })).toBeInTheDocument();
    expect(fetchMock.mock.calls.some((c) => String(c[0]).includes("/workspace/search"))).toBe(false);
  });
});
