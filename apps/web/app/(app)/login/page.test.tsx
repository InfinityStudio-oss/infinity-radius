import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const push = vi.fn();
const refresh = vi.fn();
const signInWithPassword = vi.fn();
const apiFetchMock = vi.fn();

vi.mock("next/navigation", () => ({ useRouter: () => ({ push, refresh }) }));
vi.mock("next/image", () => ({
  // eslint-disable-next-line @next/next/no-img-element
  default: (props: Record<string, unknown>) => <img alt={String(props.alt ?? "")} />,
}));
vi.mock("@/lib/supabase/client", () => ({
  createClient: () => ({ auth: { signInWithPassword } }),
}));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiFetch: (...args: unknown[]) => apiFetchMock(...args) };
});

import { ThemeRoot } from "@/components/providers/preferences-provider";
import { renderWithProviders } from "@/test/render";
import LoginPage from "./page";

async function signIn(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText(/^email$/i), "owner@isp.co.tz");
  await user.type(screen.getByLabelText(/^password$/i), "correct-horse");
  await user.click(screen.getByRole("button", { name: /^sign in$/i }));
}

describe("LoginPage", () => {
  beforeEach(() => {
    push.mockReset();
    refresh.mockReset();
    signInWithPassword.mockReset();
    apiFetchMock.mockReset();
    localStorage.clear();
    document.cookie = "ib_session_alive=; Max-Age=0; Path=/";
  });

  it("renders an accessible sign-in form", () => {
    renderWithProviders(<LoginPage />);
    expect(screen.getByRole("heading", { name: /welcome back/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/^email$/i)).toHaveAttribute("type", "email");
    expect(screen.getByLabelText(/^password$/i)).toHaveAttribute("type", "password");
    expect(screen.getByRole("link", { name: /forgot password/i })).toHaveAttribute("href", "/forgot-password");
    expect(screen.getByRole("checkbox", { name: /remember me/i })).toBeChecked();
  });

  it("toggles password visibility", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LoginPage />);
    const password = screen.getByLabelText(/^password$/i);

    await user.click(screen.getByRole("button", { name: /show password/i }));
    expect(password).toHaveAttribute("type", "text");
    await user.click(screen.getByRole("button", { name: /hide password/i }));
    expect(password).toHaveAttribute("type", "password");
  });

  it("routes a tenant user to the dashboard after a successful sign-in", async () => {
    signInWithPassword.mockResolvedValue({ data: { session: { access_token: "tok" } }, error: null });
    apiFetchMock.mockResolvedValue({ data: { roles: ["TENANT_OWNER"], tenant_status: "ACTIVE" } });
    const user = userEvent.setup();
    renderWithProviders(<LoginPage />);

    await signIn(user);

    await waitFor(() => expect(push).toHaveBeenCalledWith("/dashboard"));
    expect(signInWithPassword).toHaveBeenCalledWith({ email: "owner@isp.co.tz", password: "correct-horse" });
  });

  it("routes a super admin to the super admin console", async () => {
    signInWithPassword.mockResolvedValue({ data: { session: { access_token: "tok" } }, error: null });
    apiFetchMock.mockResolvedValue({ data: { roles: ["SUPER_ADMIN"], tenant_status: null } });
    const user = userEvent.setup();
    renderWithProviders(<LoginPage />);

    await signIn(user);

    await waitFor(() => expect(push).toHaveBeenCalledWith("/super-admin"));
  });

  it("shows a friendly message for wrong credentials and does not navigate", async () => {
    signInWithPassword.mockResolvedValue({ data: {}, error: { message: "Invalid login credentials" } });
    const user = userEvent.setup();
    renderWithProviders(<LoginPage />);

    await signIn(user);

    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password.");
    expect(push).not.toHaveBeenCalled();
  });

  it("records an opt-out when Remember me is unchecked", async () => {
    signInWithPassword.mockResolvedValue({ data: { session: { access_token: "tok" } }, error: null });
    apiFetchMock.mockResolvedValue({ data: { roles: ["TENANT_OWNER"], tenant_status: "ACTIVE" } });
    const user = userEvent.setup();
    renderWithProviders(<LoginPage />);

    await user.click(screen.getByRole("checkbox", { name: /remember me/i }));
    await signIn(user);

    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(localStorage.getItem("ib.auth.remember")).toBe("0");
    expect(document.cookie).toContain("ib_session_alive=1");
  });

  it("renders in Kiswahili when the language is Swahili", () => {
    renderWithProviders(<LoginPage />, { locale: "sw" });
    expect(screen.getByRole("heading", { name: "Karibu tena" })).toBeInTheDocument();
    expect(screen.getByLabelText("Barua pepe")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ingia" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Umesahau nenosiri?" })).toBeInTheDocument();
  });

  it("switches language from the header and persists it in a cookie", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LoginPage />);
    await user.click(screen.getByRole("radio", { name: "sw" }));
    expect(document.cookie).toContain("ib-locale=sw");
    expect(refresh).toHaveBeenCalled();
  });

  it("toggles the theme immediately and remembers it", async () => {
    const user = userEvent.setup();
    const { container } = renderWithProviders(
      <ThemeRoot lang="en-TZ">
        <LoginPage />
      </ThemeRoot>,
    );
    const root = container.querySelector("[data-theme]");
    expect(root).toHaveAttribute("data-theme", "light");

    await user.click(screen.getByRole("button", { name: /switch to dark theme/i }));

    expect(root).toHaveAttribute("data-theme", "dark");
    expect(document.cookie).toContain("ib-theme=dark");
  });
});
