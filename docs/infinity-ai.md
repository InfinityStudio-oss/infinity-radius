# Infinity AI

Bilingual (English / Kiswahili) assistant built into Infinity Billing. The
browser talks only to the Infinity Billing API; the LLM provider is called
server-side with a server-side key.

## Configuration (Railway API service only)

| Variable | Default | Purpose |
|---|---|---|
| `AI_ENABLED` | `false` | Platform kill switch. `false` hides Infinity AI everywhere. |
| `AI_PROVIDER` | `openai` | Provider implementation (`app/services/ai/registry.py`). |
| `OPENAI_API_KEY` | — | Server-side secret. Never in the web app, Git, the database or tenant settings. |
| `AI_MODEL` | — | Model id. No default: an unset model means "not configured". |
| `AI_DAILY_MESSAGES_PER_USER` | `100` | Per-user allowance per UTC day. |
| `AI_DAILY_MESSAGES_PER_TENANT` | `500` | Per-tenant allowance per UTC day (Super Admin can override per tenant). |
| `AI_BURST_PER_USER_PER_MINUTE` | `8` | Short-window burst limit. |
| `AI_MAX_TOOL_ROUNDS` | `4` | Tool-call rounds per answer (cost cap). |
| `AI_MAX_OUTPUT_TOKENS` | `1200` | Output cap per model call. |
| `CUSTOMER_AI_ENABLED` | `false` | Customer-facing assistant. Keep off until customer identity verification and a privacy review exist. |

Nothing is needed on Vercel: the web app has no AI variables.

## How it works

* `app/services/ai/assistant_service.py` — per request: switches and limits →
  reply language → deterministic refusal of dangerous requests (secrets,
  raw SQL, other tenants, money movement) without calling the model →
  bounded tool loop → store visible exchange + metrics row.
* `app/services/ai/tools/` — the only data access the model has. Read-only,
  parameterized queries, tenant from the verified session, roles mirrored
  from the matching REST endpoints, PII masked, output size-capped.
* `app/services/ai/actions.py` — the model can only *propose* an action
  (today: a message to Infinity Billing support). The user confirms; RBAC
  is re-checked; the action runs; it is audited. Financial and destructive
  actions cannot be registered.
* Network data: when the Network Agent isn't configured, router tools say
  "Network monitoring is not currently connected" and never claim a
  router is online or offline.

## Data stored

`ai_conversations`, `ai_messages` (visible text only), `ai_action_proposals`,
`ai_usage_events` (metrics only, never prompt text), `ai_tenant_settings`,
`ai_knowledge_entries` (tenant-written FAQ/support info). Users can delete
their conversations from the panel.

## Super Admin

* System Health → **AI Provider**: status (Healthy / Degraded / Offline),
  requests, error rate, latency, last success, and a live "Check now".
* `PUT /api/v1/ai/admin/tenants/{tenant_id}/settings` — enable/disable a
  tenant or set its daily allowance.
