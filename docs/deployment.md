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
