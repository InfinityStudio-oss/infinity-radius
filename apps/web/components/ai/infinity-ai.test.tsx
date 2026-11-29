import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";
import { parseSSEBlock } from "@/lib/ai/client";

vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/env", () => ({ clientEnv: { NEXT_PUBLIC_API_BASE_URL: "http://api.test" } }));

import { InfinityAI } from "./infinity-ai";

const STATUS_ON = {
  enabled: true,
  reason: null,
  scope: "operator",
  customer_assistant_enabled: false,
  daily_limit: 100,
  used_today: 3,
};
const BRIEFING = {
  time_of_day: "evening",
  first_name: "Masanja",
  scope: "operator",
  cards: { revenue_today: "TZS 0.00", successful_payments_today: 0, failed_payments_today: 0, subscriptions_expiring_24h: 0, network_monitoring_connected: false },
  attention: [],
};

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(status < 400 ? { success: true, data } : data), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function sse(events: object[]) {
  const text = events.map((e) => `event: ${(e as { type: string }).type}\ndata: ${JSON.stringify(e)}\n\n`).join("");
  return new Response(
    new ReadableStream({
      start(controller) {
        // split mid-event to prove the parser buffers across chunks
        const bytes = new TextEncoder().encode(text);
        controller.enqueue(bytes.slice(0, 25));
        controller.enqueue(bytes.slice(25));
        controller.close();
      },
    }),
    { status: 200, headers: { "content-type": "text/event-stream" } },
  );
}

type Route = (url: string, init?: RequestInit) => Response | Promise<Response>;
let chatRoute: Route = () => sse([]);
const calls: { url: string; init?: RequestInit }[] = [];

beforeEach(() => {
  calls.length = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      if (url.endsWith("/ai/status")) return json(STATUS_ON);
      if (url.includes("/ai/briefing")) return json(BRIEFING);
      if (url.includes("/ai/suggestions")) {
        return json(url.includes("language=sw") ? ["Nionyeshe malipo yaliyofanikiwa leo"] : ["Show today's successful payments"]);
      }
      if (url.endsWith("/ai/chat")) return chatRoute(url, init);
      if (url.includes("/confirm")) return json({ proposal_id: "p1", status: "executed" });
      return json([]);
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function openDrawer(locale: "en" | "sw" = "en") {
  renderWithProviders(<InfinityAI enabled helpHref="/dashboard/management/support" />, { locale });
  const label = locale === "sw" ? "Uliza Infinity AI" : "Ask Infinity AI";
  const button = await screen.findByRole("button", { name: label });
  fireEvent.click(button);
  return screen.findByRole("dialog", { name: "Infinity AI" });
}

describe("Infinity AI", () => {
  it("renders nothing when AI is disabled", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ ...STATUS_ON, enabled: false, reason: "disabled" })));
    const { container } = renderWithProviders(<InfinityAI enabled helpHref="/help" />);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the Swahili greeting, briefing and suggestions", async () => {
    await openDrawer("sw");
    expect(await screen.findByText("Habari za jioni, Masanja")).toBeInTheDocument();
    expect(screen.getByText("Hakuna jambo linalohitaji hatua yako leo.")).toBeInTheDocument();
    expect(screen.getByText("Maswali Yanayopendekezwa")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Nionyeshe malipo yaliyofanikiwa leo" })).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Uliza Infinity AI chochote...")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mazungumzo Mapya" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tuma" })).toBeInTheDocument();
    expect(screen.getByText("Ufuatiliaji wa mtandao haujaunganishwa kwa sasa.")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\bai\.[a-z]+\./);
  });

  it("streams an answer with its sources, in English", async () => {
    chatRoute = () =>
      sse([
        { type: "meta", conversation_id: "c1", language: "en" },
        { type: "tool", name: "get_daily_metrics", status: "running" },
        { type: "tool", name: "get_daily_metrics", status: "done" },
        { type: "delta", text: "Nothing needs " },
        { type: "delta", text: "attention today." },
        { type: "done", message_id: "m1", sources: ["daily_metrics"], escalate: false },
      ]);
    await openDrawer("en");
    fireEvent.click(await screen.findByRole("button", { name: "Show today's successful payments" }));

    expect(await screen.findByText("Nothing needs attention today.")).toBeInTheDocument();
    expect(screen.getByText(/Based on: today's activity/)).toBeInTheDocument();
    const chat = calls.find((c) => c.url.endsWith("/ai/chat"));
    expect(JSON.parse(String(chat?.init?.body))).toMatchObject({ language: "en", stream: true });
    // the browser only ever calls the Infinity Billing API
    expect(calls.every((c) => c.url.startsWith("http://api.test/api/v1/ai"))).toBe(true);
  });

  it("shows the friendly bilingual error and a retry button", async () => {
    chatRoute = () => json({ success: false, error: { code: "ai_unavailable" } }, 503);
    await openDrawer("sw");
    const input = screen.getByPlaceholderText("Uliza Infinity AI chochote...");
    fireEvent.change(input, { target: { value: "habari" } });
    fireEvent.click(screen.getByRole("button", { name: "Tuma" }));

    expect(
      await screen.findByText("Infinity AI haipatikani kwa muda. Huduma zako za Infinity Billing zinaendelea kufanya kazi."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Jaribu tena/ })).toBeInTheDocument();
  });

  it("only sends a support request after explicit confirmation", async () => {
    const proposal = { proposal_id: "p1", action_type: "contact_support", subject: "Router down", message: "Kariakoo router is down." };
    chatRoute = () =>
      sse([
        { type: "meta", conversation_id: "c1", language: "en" },
        { type: "proposal", proposal },
        { type: "delta", text: "I've prepared a message for support." },
        { type: "done", message_id: "m1", sources: ["support"], escalate: true, proposals: [proposal] },
      ]);
    await openDrawer("en");
    fireEvent.change(screen.getByPlaceholderText("Ask Infinity AI anything..."), { target: { value: "router is down" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByText("Send this to Infinity Billing support?")).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/confirm"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Send to support" }));
    expect(await screen.findByText("Sent. Support will reply by email.")).toBeInTheDocument();
    const confirm = calls.find((c) => c.url.includes("/actions/p1/confirm"));
    expect(JSON.parse(String(confirm?.init?.body))).toEqual({ approve: true });
  });

  it("uses theme tokens and a responsive panel, no hard-coded colours", async () => {
    const dialog = await openDrawer("en");
    expect(dialog.className).toContain("bg-surface-container-lowest");
    expect(dialog.className).toContain("w-full");
    expect(dialog.className).toContain("sm:w-[440px]");
    expect(dialog.outerHTML).not.toMatch(/#[0-9a-fA-F]{3,6}\b|bg-\[#/);
  });

  it("parses SSE blocks", () => {
    expect(parseSSEBlock('event: delta\ndata: {"type":"delta","text":"hi"}')).toEqual({ type: "delta", text: "hi" });
    expect(parseSSEBlock("event: ping")).toBeNull();
  });
});
