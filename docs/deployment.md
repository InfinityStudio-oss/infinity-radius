# Deployment

Nothing is deployed yet — this documents the target topology for when it is.

| Component                    | Platform                         | Notes                                                 |
| ---------------------------- | -------------------------------- | ----------------------------------------------------- |
| `apps/web`                   | Vercel                           | Next.js. Env vars: see `apps/web/.env.example`        |
| `apps/api`                   | Railway                          | FastAPI. Env vars: see `apps/api/.env.example`        |
| `apps/worker`                | Railway (worker + beat services) | Celery. Env vars: see `apps/worker/.env.example`      |
| Redis                        | Railway (managed plugin)         | Shared by `worker`/`beat`                             |
| Supabase                     | Supabase Cloud                   | Auth, primary Postgres, RLS                           |
| `apps/network-agent`         | Dedicated Ubuntu VPS             | Not Railway. See `infrastructure/wireguard/README.md` |
| FreeRADIUS + RADIUS Postgres | Same Network VPS                 | See `infrastructure/freeradius/README.md`             |

See `infrastructure/railway/` for per-service Railway configs and
`docs/architecture.md` for how these talk to each other.

## Order of operations (first real deploy, once business modules exist)

1. Provision Supabase project; run Alembic migrations against it.
2. Provision the Network VPS; install WireGuard, FreeRADIUS, the Network
   Agent, and Nginx/Caddy in front of it.
3. Deploy `apps/api` and `apps/worker`/`beat` to Railway, pointed at
   Supabase Postgres, Redis, and the Network Agent's HTTPS endpoint.
4. Deploy `apps/web` to Vercel, pointed at Supabase and the Railway API URL.
5. Onboard the first router as a WireGuard peer.

## HTTP security headers

One source per app; never set the same header anywhere else (no `vercel.json`
headers, no per-route copies).

**Web** — `apps/web/lib/security-headers.ts`:

- `next.config.ts` sends the static set on every path: HSTS
  `max-age=31536000; includeSubDomains` (no `preload`), `nosniff`,
  `Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options:
  SAMEORIGIN`, and a least-privilege `Permissions-Policy`.
- `proxy.ts` sets the `Content-Security-Policy` per request with a fresh
  nonce; Next.js stamps it on its own scripts. That is why the root layout
  calls `connection()`: every page renders per request, since a prerendered
  page can't carry a nonce. A new inline `<script>` must take the nonce from
  `headers().get("x-nonce")` (see `app/(app)/layout.tsx`). JSON-LD data blocks
  aren't executed, so they need none.
- `connect-src` lists only the API and Supabase origins, derived from
  `NEXT_PUBLIC_API_BASE_URL` / `NEXT_PUBLIC_SUPABASE_URL`. Payment, SMS and
  AI providers are called server-to-server by the API and never belong in
  the CSP. A new browser-side origin needs a CSP entry, or it will be blocked.
- `/captive-portal` hands off to the hotspot router's own login page by
  posting a form to a LAN address (often plain http). Only that path gets
  `form-action 'self' http: https:` and no `upgrade-insecure-requests`.

**API** — `apps/api/app/middleware/security_headers.py`: a pure ASGI
middleware, outermost in `app/main.py`, adds HSTS, `nosniff`,
Referrer-Policy, a deny-all Permissions-Policy, `X-Frame-Options: DENY` and
`default-src 'none'; frame-ancestors 'none'` to every response. It keeps a
header a route already set and never touches CORS. Uncaught-exception 500s
bypass user middleware, so `unhandled_exception_handler` attaches the same
`SECURITY_HEADERS`. The (non-production) docs page is exempt from the CSP.

**HSTS preload** is deliberately off. Before adding it, confirm that every
current and future subdomain of infinitybilling.co.tz serves HTTPS only.
Then raise `max-age` to 63072000, add `preload`, and submit the domain at
hstspreload.org. Removal from the preload list takes months.

## Abuse protection and request hygiene

**Client IP.** Every per-IP limit (the global limiter, the AI per-IP quota,
sign-up and resend limits) keys on `app/core/client_ip.py`. Behind
Railway's proxy the socket peer is the proxy, so in `staging`/`production`
the API reads `X-Real-IP`, which Railway sets to the real client. Set
`CLIENT_IP_HEADER` to override the header name (for example after moving
behind Cloudflare, use `CF-Connecting-IP`). Development uses the socket
peer. A value that isn't a valid IP falls back to the socket peer.

**Per-flow limits** (`app/services/abuse_limits.py`, Redis fixed windows,
fail open):

| Flow | Limit |
|---|---|
| Sign-up | 10/hour per IP, 5/hour per email |
| Resend verification email | 10/hour per IP, 3/hour per email |
| SMS gateway test send | 10/hour per tenant |
| Payment/SMS gateway verify | 20/hour per gateway |

Emails are stored only as truncated SHA-256 hashes. `ABUSE_LIMITS_ENABLED=false`
turns these off (the test suite does this). Login and password reset go
from the browser straight to Supabase Auth, so their limits are Supabase's:
review them in the Supabase dashboard (Authentication → Rate Limits) and
consider enabling its CAPTCHA protection.

**Request bodies** are capped at 1 MiB (`app/middleware/body_limit.py`):
413 `payload_too_large`. Logo uploads keep their own 512 KB cap.

**Log redaction** (`app/core/redaction.py`) runs on every log line:
sensitive keys (authorization, cookie, password, token, secret, API key,
credential, signature, OTP, PIN…) become `[REDACTED]`, and bearer tokens,
JWTs and `key=value` secrets are scrubbed from free text. It is a safety
net, not permission to log secrets.

## Python dependency lock

`apps/api/requirements.lock` pins every transitive dependency, and the
Dockerfile installs with `pip install -c requirements.lock -e .`. After
changing `pyproject.toml`, regenerate it from a clean Python 3.12 venv:

    python -m venv /tmp/lockenv && /tmp/lockenv/bin/pip install -e apps/api
    /tmp/lockenv/bin/pip freeze --exclude-editable > apps/api/requirements.lock

Then keep the header comment and run `pip-audit -r apps/api/requirements.lock`.

## Key rotation

| Secret | How to rotate |
|---|---|
| `PAYMENT_CREDENTIALS_ENCRYPTION_KEY` | Comma-separated MultiFernet list; the first key encrypts. Prepend a new key and deploy. Old ciphertexts still open. Each gateway is re-sealed under the new key when its credentials are next saved. `credentials.rotate_ciphertext` exists for a bulk re-seal, but no job calls it yet. Remove the old key only after every row is re-sealed. |
| `SECRETS_ENCRYPTION_KEY` (router/RADIUS/WireGuard secrets) | **Single key, no rotation path yet.** Changing it makes every stored router secret unreadable. A rotation needs MultiFernet support in `app/core/crypto.py` plus a re-encryption job: build both before rotating. |
| Network Agent HMAC key | Agent accepts `AGENT_API_KEY_CURRENT` and `AGENT_API_KEY_PREVIOUS`. Set the new key as current and the old one as previous on the agent, switch the API, then clear previous. |
| Supabase service-role / JWT keys | Rotate in the Supabase dashboard, then update the Railway variable. The API verifies user JWTs against JWKS, so signing-key rotation needs no deploy. |
| Provider API keys (Selcom, SMS, AI) | Issue a new key at the provider, update the Railway variable, redeploy, then revoke the old key. |

Never rotate a production key without a tested rollback (keep the old
value until the new one is confirmed working).
