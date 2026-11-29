/**
 * Infinity AI client. Talks only to the Infinity Billing API — never to an
 * LLM provider. No AI keys exist in the browser.
 */
import { clientEnv } from "@/lib/env";

export type AILanguage = "en" | "sw";

export interface AIStatus {
  enabled: boolean;
  reason: string | null;
  scope: "operator" | "super_admin";
  customer_assistant_enabled: boolean;
  daily_limit: number;
  used_today: number;
}

export interface AIProposal {
  proposal_id: string;
  action_type: string;
  subject: string;
  message: string;
}

export interface AIBriefing {
  time_of_day: "morning" | "afternoon" | "evening";
  first_name: string | null;
  scope: string;
  cards: Record<string, string | number | boolean>;
  attention: { code: string; count: number }[];
}

export interface AIConversation {
  id: string;
  title: string;
  language: string;
  created_at: string;
  updated_at: string;
}

export interface AIStoredMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources: string[];
  language: string | null;
  created_at: string;
}

export type AIStreamEvent =
  | { type: "meta"; conversation_id: string; language: AILanguage }
  | { type: "delta"; text: string }
  | { type: "tool"; name: string; status: "running" | "done" }
  | { type: "proposal"; proposal: AIProposal }
  | {
      type: "done";
      message_id: string;
      sources: string[];
      escalate: boolean;
      proposals?: AIProposal[];
      blocked?: string;
    }
  | { type: "error"; code: string; message: string };

export class AIRequestError extends Error {
  constructor(
    public readonly code: string,
    public readonly status: number,
  ) {
    super(code);
    this.name = "AIRequestError";
  }
}

const base = () => `${clientEnv.NEXT_PUBLIC_API_BASE_URL}/api/v1/ai`;

function headers(token: string, json = false): Record<string, string> {
  const h: Record<string, string> = { Accept: "application/json", Authorization: `Bearer ${token}` };
  if (json) h["Content-Type"] = "application/json";
  return h;
}

async function errorFrom(response: Response): Promise<AIRequestError> {
  let code = "ai_unavailable";
  try {
    const body = (await response.json()) as { error?: { code?: string } };
    code = body.error?.code ?? code;
  } catch {
    // non-JSON error body: keep the generic code
  }
  return new AIRequestError(code, response.status);
}

export async function aiGet<T>(path: string, token: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${base()}${path}`, { headers: headers(token), signal });
  if (!response.ok) throw await errorFrom(response);
  return ((await response.json()) as { data: T }).data;
}

export async function aiSend<T>(
  path: string,
  token: string,
  body: unknown,
  method: "POST" | "DELETE" = "POST",
): Promise<T | null> {
  const response = await fetch(`${base()}${path}`, {
    method,
    headers: headers(token, body !== undefined),
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) throw await errorFrom(response);
  if (response.status === 204) return null;
  return ((await response.json()) as { data: T }).data;
}

/** Parses one SSE block ("event: x\ndata: {...}") into an event. */
export function parseSSEBlock(block: string): AIStreamEvent | null {
  const data = block
    .split("\n")
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trim())
    .join("");
  if (!data) return null;
  try {
    return JSON.parse(data) as AIStreamEvent;
  } catch {
    return null;
  }
}

/**
 * POSTs a message and streams the answer. Resolves when the stream ends;
 * aborting `signal` stops generation (the server keeps what was shown).
 */
export async function streamChat(
  token: string,
  body: { message: string; conversation_id?: string | null; language: AILanguage },
  onEvent: (event: AIStreamEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const response = await fetch(`${base()}/chat`, {
    method: "POST",
    headers: { ...headers(token, true), Accept: "text/event-stream" },
    body: JSON.stringify({ ...body, stream: true }),
    signal,
  });
  if (!response.ok) throw await errorFrom(response);
  if (!response.body) throw new AIRequestError("ai_unavailable", 0);

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const event = parseSSEBlock(buffer.slice(0, boundary));
      buffer = buffer.slice(boundary + 2);
      if (event) onEvent(event);
      boundary = buffer.indexOf("\n\n");
    }
  }
  const tail = parseSSEBlock(buffer);
  if (tail) onEvent(tail);
}
