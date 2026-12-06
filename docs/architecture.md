# Architecture

## Services

- **`apps/web`** — Next.js (App Router) frontend on Vercel. Public marketing
  shell, `/login`, `/super-admin/*`, `/dashboard/*`, `/portal/*`,
  `/captive-portal/*`. Authenticates via Supabase Auth (cookie-based
  sessions through `@supabase/ssr`).
- **`apps/api`** — FastAPI on Railway. The only writer to the primary
  Supabase Postgres database via SQLAlchemy 2 (async) + Alembic. Verifies
  Supabase-issued JWTs on every request and enforces tenant/RBAC checks.
- **`apps/api`'s Celery worker/beat** — two separate Railway services
  (`infinity-radius-worker`, `infinity-radius-beat`), both built from the
  same `apps/api` root directory/Dockerfile as the web service, with their
  Start Command overridden to `celery -A app.core.celery_app worker
  --loglevel=INFO --concurrency=2` and `... beat --loglevel=INFO`
  respectively. They run `app.core.celery_app` (not a separate app) because
  the registered tasks need the API's own DB/service layer — see
  `app/tasks/reconciliation.py`. `apps/worker` is an unused, dependency-free
  skeleton package kept for a possible future job that genuinely doesn't
  need the API's DB layer; nothing runs from it today.
- **`apps/network-agent`** — FastAPI service on a separate, dedicated
  Network VPS (not Railway). The only component that speaks to MikroTik
  routers, over a WireGuard tunnel. Reached from `apps/api` over HTTPS with
  a shared API key.

## Data stores

- **Supabase Postgres** — primary application database (tenants, users,
  billing, wallets, etc.), governed by Row Level Security policies plus
  FastAPI-side tenant validation as a second layer.
- **RADIUS Postgres** — separate database on the Network VPS, owned by
  FreeRADIUS (`radcheck`, `radacct`, `nas`, ...). Kept independent because
  of very different write volume/access patterns.
- **Redis** — Celery broker/result backend on Railway.

## Local RADIUS development database

`app/services/radius_sync.py` talks to `RADIUS_DATABASE_URL` directly with
raw SQL against the stock FreeRADIUS schema — it's a genuinely separate
Postgres database from `DATABASE_URL` (real Supabase), never a schema
inside it, because production points them at two different machines (the
primary app database on Supabase; RADIUS on the Network VPS, owned by
FreeRADIUS itself). Locally, both need to exist, but there's no VPS yet —
so the RADIUS schema lives in its own database (`radius`) on the same
local Postgres instance already used for the primary app's test database
(`infinity_radius`).

**One-time setup** (from `apps/api`):

```bash
python -m scripts.setup_local_radius_db
```

This is idempotent — safe to re-run any time. It:

1. Creates the `radius` database on local Postgres if it doesn't exist.
2. Creates a dedicated, least-privilege `radius_app` role (generating a
   real local password) — the API never connects to this database as the
   Postgres superuser, matching how production should also never let
   FreeRADIUS's Postgres role be a superuser.
3. Applies `infrastructure/freeradius/schema/0001_radius_schema.sql`
   (`radcheck`/`radreply`/`radgroupcheck`/`radgroupreply`/`radusergroup`/
   `radacct`/`radpostauth`/`nas` — the same file a real FreeRADIUS instance
   uses, so there's exactly one schema source of truth).
4. Grants `radius_app` exactly the privileges the app needs on those
   tables — nothing more.
5. Writes the resulting `RADIUS_DATABASE_URL` into `apps/api/.env`
   directly, so the local password is never printed to a terminal or
   pasted anywhere.
6. Verifies the connection *as `radius_app`* (not the superuser) and
   confirms every expected table is reachable.

`app/core/config.py` also fails fast at startup if `RADIUS_DATABASE_URL`
and `DATABASE_URL` are ever accidentally set to the same database —
catching a copy/paste mistake before the two schemas could collide.

**Verify the connection** without running the full test suite:

```bash
python -c "from app.core.config import get_settings; s = get_settings(); \
print('radius db configured:', s.radius_database_url is not None)"
```

**Run the RADIUS-dependent tests** (a real integration suite — no
database calls are mocked):

```bash
pytest tests/test_radius_sync.py tests/test_captive_portal_payments.py
```

**Reset only the local RADIUS database** (never touches Supabase or
`infinity_radius`) if it ever gets into a bad state:

```bash
psql -U postgres -h localhost -c "DROP DATABASE radius;"
psql -U postgres -h localhost -c "DROP ROLE IF EXISTS radius_app;"
python -m scripts.setup_local_radius_db
```

## Migration Safety

**Never run a bare `alembic upgrade head` against production without
explicit operator authorization — and now you don't have to worry about
doing so by accident.** Two prior incidents had a bare `alembic upgrade
head`, run locally, resolve `DATABASE_URL` to the real production
Supabase database — even though the same `.env`'s `ENVIRONMENT` said
"development". Both migrations happened to be additive/harmless, but
nothing actually stopped a destructive one. That's now enforced in code —
see `app/core/migration_safety.py` and `alembic/env.py` (the one path
every Alembic invocation goes through, bare CLI included, so there is no
way to bypass this by skipping a wrapper script).

**How target classification works** (`classify_database_target`):
`DATABASE_URL`'s hostname is the primary signal — `localhost`/`127.0.0.1`
classifies as `local`, anything else classifies as `production` by
default. `ENVIRONMENT` is deliberately *not* trusted alone (it's exactly
what lied in both incidents). `Settings.database_migration_target` is an
explicit escape hatch for the rare case a genuinely-safe non-localhost
target (e.g. a future staging host) needs to be named directly.

**The gate**: any target other than `local`/`test` requires
`ALLOW_PRODUCTION_MIGRATIONS=true` (`Settings.allow_production_migrations`,
default `false`). Without it, `alembic/env.py` raises
`MigrationBlockedError` and exits non-zero *before* anything opens a
database connection — no partial migration, no accidental write. The
error message names the classification, never the connection string,
host, database name, or credential.

### LOCAL — migrating your own dev database

Nothing special — `DATABASE_URL` in `apps/api/.env` should already point
at your local Postgres, so:

```bash
alembic upgrade head
# or, equivalently:
python -m scripts.migrate upgrade head
```

### TEST — how the test suite handles migrations

`tests/conftest.py` pins `DATABASE_URL` to local Postgres via
`os.environ.setdefault` before any app module imports, overriding
whatever a real `.env` has — the test suite can never touch production no
matter what's locally configured. Apply migrations to the test database
the same way as LOCAL, once, before running `pytest` (the suite itself
never runs migrations).

### PRODUCTION — the exact controlled procedure

1. Confirm the migration is genuinely needed and additive where possible
   (see each existing migration's docstring for the established style).
2. From a shell with the **real** production `DATABASE_URL` (Railway's
   own environment, or a local shell with it explicitly exported — never
   rely on whatever happens to be in a local `.env`):
   ```bash
   ALLOW_PRODUCTION_MIGRATIONS=true alembic upgrade head
   ```
3. **Immediately unset `ALLOW_PRODUCTION_MIGRATIONS`** afterward — on
   Railway, remove the variable (or set it back to `false`) right after
   the migration job finishes. Do not leave it permanently `true` on any
   service; it should exist only for the duration of the one migration
   command/job.
4. Verify with `alembic current` (still requires the same authorization
   while checking against production — this is read-only but the guard
   doesn't distinguish read from write, which is the conservative choice).

**Never** run a bare `alembic upgrade head` against production without
this explicit authorization — that is precisely the mistake this guard
exists to make structurally impossible.

## Router communication path

```
FastAPI (Railway) --HTTPS--> Network Agent (VPS) --WireGuard--> MikroTik RouterOS 7
```

Railway never opens a connection directly to a router's IP address. This
keeps router-facing credentials and the RouterOS API surface confined to a
single, purpose-built service.

`apps/api` sends the Network Agent only a router UUID (`app/integrations/network_agent/client.py`);
the agent alone resolves that UUID to a real WireGuard tunnel address and
RouterOS credentials (`apps/network-agent/app/core/router_registry.py`) —
there is no code path on either side that accepts an arbitrary caller-
supplied host. Every request between the two is HMAC-SHA256 signed over
method+path+timestamp+nonce+body (`app/integrations/network_agent/signing.py`
/ `apps/network-agent/app/core/security.py`), rejected outside a small
clock-skew window, and checked against an in-memory nonce cache for replay
protection; the signing key supports zero-downtime rotation (current +
previous secret both accepted). A Caddy reverse proxy
(`infrastructure/caddy/Caddyfile`) terminates TLS in front of the agent and
an IP allowlist (`apps/network-agent/app/core/ip_allowlist.py`) restricts
callers to Railway's static outbound IPs — both are defense in depth on
top of, never instead of, the request signature. `verify=False` is not a
parameter either side's HTTP client accepts.

MikroTik routers authenticate hotspot customers against FreeRADIUS
(`infrastructure/freeradius`) over the same WireGuard tunnel — 1812/UDP
for authentication, 1813/UDP for accounting — never over the public
internet (FreeRADIUS binds only to the WireGuard interface).

## Captive portal

A hotspot's walled-garden login redirect (generated by the Add Router
Wizard, `apps/web/app/dashboard/network/routers/add`) carries: `router=
<signed-token>`, `mac=<client-mac>`, `dst=<destination>`, and `login=
<router's-own-local-login-url>` — never a tenant id, never a raw router
id. The token (`app/core/router_token.py`) is Fernet-encrypted +
authenticated, so `apps/web`'s public `/captive-portal` page and
`apps/api`'s unauthenticated `/api/v1/public/captive-portal/*` endpoints
can resolve router -> tenant server-side without the client ever holding —
or being able to forge — that mapping. The walled garden itself allows
only two tenant-agnostic platform domains (`PUBLIC_CAPTIVE_PORTAL_DOMAIN`,
`PUBLIC_API_DOMAIN`) — never a wildcard like `*.supabase.co` — so an
unauthenticated hotspot client can reach the login page and pay/check
status, and nothing else.

The full flow: the portal loads the tenant's real branding and ACTIVE
packages, a customer picks one and enters a Tanzanian phone number
(`+255`), which creates a real `Transaction` + `PENDING` `Subscription`
and returns a second, independently-keyed signed token
(`app/core/transaction_token.py`) — the *only* thing the payment-waiting
screen holds, polled every 2-5s, so a client can never read or enumerate
anyone else's transaction row. On completion,
`CaptivePortalService.mark_transaction_completed` activates the
subscription and provisions real RADIUS credentials
(`app/services/radius_sync.py` — a dedicated engine against
`RADIUS_DATABASE_URL`, syncing the package's `Mikrotik-Rate-Limit`/
`Session-Timeout`/`Simultaneous-Use` into its `radgroupreply`/
`radgroupcheck` group), and the browser auto-submits a hidden form to the
router's own `login` URL to complete hotspot re-authentication — the
router then redirects the browser to `dst` itself.

## Payments

Selcom **Collection** (customer payments) is fully implemented against
Selcom Mobile Checkout and validated on real production payments — see
"Selcom Mobile Checkout Collection" below. The provider-generic half of
it lives in `apps/api/app/services/selcom_payment_provider.py`
(`SelcomPaymentProvider`), which owns signing, order creation, the STK
push, the authenticated order-status state machine and webhook handling,
and knows nothing about which business flow a payment belongs to. Each
flow supplies a `SelcomPaymentFlow` (its `transaction_type`, reference
prefix, audit/log namespaces) and a `finalize_payment` callback; the
tenant Collection flow's façade is `app/services/collections.py`.

`POST /api/v1/webhooks/selcom-collection/checkout` is the single
Collection callback. It verifies a real signature and is then treated as
a SIGNAL ONLY — an authenticated order-status query this process signs
itself is what actually finalizes anything.

Selcom **Disbursement** (provider payouts) still sits behind the older
`apps/api/app/integrations/selcom/`:

```
client.py          # SelcomClient facade — .disbursement
disbursement.py    # create_disbursement / query_disbursement
authentication.py  # outbound request auth — TODO(selcom-docs)
signatures.py      # outbound request signing + inbound webhook verification — TODO(selcom-docs)
schemas.py         # Infinity Billing's own field names, not Selcom's wire format
exceptions.py      # SelcomNotConfiguredError vs SelcomNotImplementedError, etc.
config.py          # SelcomConfig + selcom_config_from_settings()
```

No endpoint path, auth header, signature format, or webhook field name is
invented anywhere in that package — every place Selcom's official
documentation needs to be mapped in is a `TODO(selcom-docs)` that raises
`SelcomNotImplementedError` (distinct from `SelcomNotConfiguredError`,
which just means credentials are unset) until it's filled in for real.
Note that production payouts run through the separate, real
`app/integrations/selcom_business/` integration; this legacy package
covers only the older, unimplemented disbursement path.

A matching legacy Collection stub (`collection.py`) and its
`POST /api/v1/webhooks/selcom/collection` route were **removed** once the
Mobile Checkout integration replaced them: they could never verify a
callback, so nothing could ever be marked paid through them.

**Captive-portal payments are not wired to any provider yet.**
`CaptivePortalService.initiate_payment` creates the `Transaction` and a
PENDING `Subscription`, then returns `provider_not_configured` without
contacting anyone. `mark_transaction_completed` — which activates the
subscription, splits the gross amount into the tenant's `PLATFORM_FEE`
and `TENANT_SHARE` ledger entries and credits its pending balance
(`WalletService.process_collection`, row-locked), syncs RADIUS, and
writes the audit trail — is real and tested
(`apps/api/tests/test_captive_portal_payments.py`), but is reachable only
from tests until that wiring lands.

The captive portal never sends an authoritative payment amount — the
charged amount always comes from the server-resolved `package.price_tzs`,
looked up from `package_id` after the router token resolves the tenant;
see `CaptivePortalService.initiate_payment`.

## Payment gateways

Three payment concepts exist and are kept apart in the database, services,
UI and accounting:

| Concept | Who pays whom | Where it lives |
|---|---|---|
| Platform subscription | A tenant pays Infinity Billing for the SaaS | Not implemented yet (no backend) |
| **Infinity Billing Gateway** | Customers pay through the platform's own Selcom integration | `app/services/collections.py`, `selcom_payment_provider.py`, wallet/ledger, payouts |
| **Tenant-owned gateway** | Customers pay into the tenant's own merchant account via an adapter | `app/payment_gateways/`, `tenant_payment_gateways` |

**Adapters.** `app/payment_gateways/base.py` defines `PaymentGatewayAdapter`
(`verify_credentials`, `create_payment`, `check_payment_status`,
`verify_webhook`, `normalize_status`, `refund_payment`, `get_balance`,
`request_payout`, `health_check`). Every provider declares its capabilities;
any undeclared capability raises `CapabilityNotSupportedError`. Each adapter
also declares its credential fields (key, label, secret or not, required),
and the tenant UI renders the connect form from that schema. Provider
statuses map onto the existing `CollectionStatus`; an unknown status is
`AMBIGUOUS`, never assumed to be success or failure.

**Registry.** `registry.py` holds a **closed catalog**: only the codes in
`SUPPORTED_PROVIDER_CODES` may be registered (the production registry
refuses anything else). Three levels: AVAILABLE (adapter, verified end to
end), BETA (adapter; connect and verify, limits in `status_note`) and
COMING_SOON (no adapter, no fields, no capabilities). Adapters live in
`app/payment_gateways/adapters/` and are written only from the provider's
official documentation; each module docstring cites its source.

| Code | Status | Credential fields | Verification (never charges) | Webhooks | Environments |
|---|---|---|---|---|---|
| `SELCOM_BYO` | Beta | API base URL (selcommobile.com https only), API key, API secret, Vendor ID | signed `GET /v1/checkout/list-orders` for today; only resultcode 000 = connected | not accepted (verification undocumented); status via order-status | production |
| `AZAMPAY` | Beta | app name, Client ID, Client secret | `POST /AppRegistration/GenerateToken` (sandbox authenticator): 200 + accessToken = connected, 423 invalid | none | sandbox only (production hosts unpublished) |
| `INFINITYPAY` | Beta | secret key (`sk_test_`/`sk_live_`, must match environment), optional webhook signing secret | `GET /v1/collections/{random uuid}`: 404 = connected, 401 invalid, 403 scope/IP | `X-Infinity-Signature` HMAC-SHA256 hex of raw body; dedupe on `X-Infinity-Delivery` | sandbox, production |
| `DALIPAY` | Beta | public key + secret key (`gw_pk_/gw_sk_` + `test`/`production`, must match environment) | `GET /api/v1/collections/{random uuid}/status` on `app.dalipay.co.tz` (observed host, not published): 404 = connected, 401 invalid, 403 IP/KYC | not accepted yet | sandbox (test keys), production |
| `SONICPESA` | Beta | API key, API secret | `POST /payment/order_status` for an order id that can't exist: 404 = connected, 401/403 invalid | not accepted yet | production (no sandbox) |
| `CLICKPESA` | Beta | Client ID, API key | `POST /third-parties/generate-token` | not accepted (checksum key source undocumented); status via payments API | production (no sandbox) |
| `SNIPPE` | Beta | API key (`snp_`), optional webhook signing key | `GET /v1/payments/balance` (also shown to the tenant via `GET /payment-gateways/{id}/balance`, display only, never the wallet) | `X-Webhook-Signature` = HMAC-SHA256 hex of `"{X-Webhook-Timestamp}.{raw body}"`, older than 5 min refused; dedupe on event `id` | production (no sandbox) |

`INFINITYPAY` and `SNIPPE` declare `collections`, so only they can become
the default (owned, enabled, credentials saved, verified, collections, and
the platform switch on; `routing.gateway_can_collect`). Snippe sets
`requires_customer_details`: it refuses a payment without the customer's
first name, last name and email. The staff request-payment dialog (via
`GET /collections/requirements`) and the hotspot portal (via the public
config's `requires_customer_details`) ask for them; a linked customer
record supplies missing values, typed values only fill that record's empty
fields, and the values are stored on the attempt
(`transactions.payer_first_name/last_name/email`) so every replay sends an
identical body. They are never invented, never audited and never returned
by read schemas. Snippe payouts are not implemented.
SELCOM_BYO is separate from the Infinity Billing Gateway: it never reads
the platform's Selcom settings; it shares only the signing function.

**Credentials.** Each gateway's credentials are one Fernet token
(`credentials.py`, MultiFernet) under `PAYMENT_CREDENTIALS_ENCRYPTION_KEY`.
That is a dedicated key, separate from `SECRETS_ENCRYPTION_KEY`; it is
comma-separated for rotation, with the first key encrypting. The sealed
payload records the tenant, gateway and provider, and opening it checks
all three, so a ciphertext copied to another row will not decrypt there.
The API is write-only: responses carry masked hints (`••••7Y3K`, the last
four characters for values of 12+ characters), and non-secret fields such
as account numbers are shown in full. Secrets are never logged, audited,
or shown to Super Admin. Without the key, saving fails closed (503) and
nothing is stored. Generate a key with:
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`

**Tables** (migration `e5a1c2d9f804`, additive): `tenant_payment_gateways`
and `tenant_payment_preferences`. The preference's default gateway is a
composite FK `(default_gateway_id, tenant_id)`, so a tenant can never point
at another tenant's gateway. Both tables have RLS enabled with no policies,
so they are reachable only through the API.

**Routing** (`routing.py`). Resolution order: an explicitly requested
gateway, then the tenant's saved choice, then (no saved choice) the
Infinity Billing Gateway, exactly as before this feature existed. There is
**no fallback**: a disabled, unverified or non-collecting tenant gateway
fails loudly. The existing Selcom collection and captive-portal entry
points call `require_infinity_billing_route` before any persistence, so a
tenant whose default is its own gateway is refused, never silently charged
through Infinity Billing. A gateway can become the default only when it is
verified (`connected`), enabled, and its adapter supports collections. The
current default cannot be disabled or removed.

**Webhooks.** `POST /api/v1/webhooks/payment-gateways/{provider}/{public_reference}`
(the provider segment must match the integration; the older
`/webhooks/gateways/{public_reference}` still works). The public reference
is random and unguessable, never a tenant UUID. Only providers whose
webhook signatures are documented (`webhook_support = signed`) get a URL. The
adapter verifies the signature with that tenant's own secret; a verified
event is stored in `payment_webhooks` (provider `tenant_gateway:<key>`)
and deduplicated by the provider's event id. Webhooks are recorded but are
**not authoritative**: finalizing a tenant-gateway payment will go through
the provider's status API once a collecting adapter exists.

**Tenant-gateway collections** (`app/services/tenant_gateway_collections.py`,
InfinityPay only). `POST /api/v1/collections` resolves the tenant's route
once: the Infinity Billing route runs the unchanged Selcom code; the tenant
route pushes through the tenant's own provider. Never a fallback either way.

- **Kill switch** `TENANT_GATEWAY_COLLECTIONS_ENABLED` (default off). Off ⇒
  `gateway_can_collect` is false ⇒ no tenant gateway can be the default,
  and an existing tenant default refuses collections (never re-routes).
- **Persist first.** The CREATED row (`payment_provider=INFINITYPAY`,
  `gateway_id`) is committed before InfinityPay is called.
- **One prompt per attempt.** `Idempotency-Key` = our `reference`; the
  wallet-push body is built only from stored columns
  (`{amount, currency, phone, reference}`). An unanswered push (timeout,
  5xx, 409) is AMBIGUOUS and the sweep replays the identical request within
  10 minutes; InfinityPay replays its original answer, so no second prompt.
  Older than that ⇒ REQUIRES_REVIEW (a late prompt would confuse the payer).
- **Truth = authenticated lookup.** `GET /v1/collections/{collection_id}`
  is the only thing that moves status. A verified webhook only triggers that
  lookup. The lookup's amount/currency must equal ours, else REQUIRES_REVIEW.
- **State machine.** processing/pending_review ⇒ PENDING; successful ⇒
  COMPLETED; failed/cancelled ⇒ FAILED with `provider_resultcode` =
  `failure_reason_code`; reversed ⇒ REQUIRES_REVIEW. An `expired` failure
  stays in the sweep for 24 h and may become COMPLETED (InfinityPay's
  documented late success); any other contradiction of a final state ⇒
  REQUIRES_REVIEW. Unknown statuses change nothing. Open > 2 h ⇒
  REQUIRES_REVIEW.
- **Money.** A completed tenant-gateway payment settles in the tenant's own
  InfinityPay account: **no wallet credit, no ledger entry**. Dashboard
  "Today's Collections" (ledger-based) therefore excludes these payments.
- **Sweep.** `list_reconcilable_collections` returns Selcom rows plus
  tenant-gateway rows; the worker reconciles both through the same internal
  HMAC endpoint, which dispatches on `payment_provider` (credentials stay in
  the API service).
- **Disconnect** is refused while any of the gateway's payments is
  unresolved; afterwards `transactions.gateway_id` becomes NULL and the
  record stays.
- **Captive portal (hotspot) purchases** follow the same route. On the
  tenant-gateway route the attempt row and the consumed single-use session
  commit together before the push; COMPLETED marks `activation_status`
  PENDING in the same transaction, and the existing provider-agnostic
  activation sweep (`app/services/captive_activation.py`) grants access. No
  wallet credit. An unanswered push shows the customer "still confirming —
  do NOT pay again". Selcom being closed never routes a purchase to the
  tenant gateway, and vice versa.
- **Schema:** migration `b7d3f1a2c905` (additive: `transactions.gateway_id`,
  `transactions.provider_status`, partial index).

**Withdrawals.** These apply only to the Infinity Billing Gateway, and only
when the tenant's custody mode is `PLATFORM_MANAGED_WALLET` (Super Admin
controlled) and platform payouts are on. The existing withdrawal state
machine is unchanged. For tenant-owned gateways, settlement is the
provider's own unless an adapter declares `payouts`.

**Permissions.** Viewing needs `GATEWAY_VIEW_ROLES` (owner, admin,
accountant). Connecting, verifying, rotating, enabling, disabling, removing
and setting the default need `GATEWAY_MANAGE_ROLES` (owner, admin). All of
these actions are audited (`payment_gateway.*`) with field names and
outcomes only, never values.

## Authorization model

Two layers, defense in depth — see `docs/rls-policies.md` for the full
reference:

1. **Supabase RLS** — row-level policies on every tenant-scoped table,
   keyed by `public.current_tenant_id()`, which reads `public.profiles`
   (never a JWT claim).
2. **FastAPI tenant validation** — `apps/api/app/core/security.py` verifies
   the JWT signature to learn WHO is calling (`sub`), then resolves
   `tenant_id` and role(s) fresh from `profiles`/`profile_roles` on every
   request. A `tenant_id` supplied by the client — in a request body, query
   param, or even inside a signed JWT's `app_metadata` — is never accepted
   as authoritative on its own; the database row is.

RBAC role checks (`SUPER_ADMIN`, `TENANT_OWNER`, `TENANT_ADMIN`,
`ACCOUNTANT`, `NETWORK_TECHNICIAN`, `CUSTOMER_CARE`, `CASHIER`, and
`CUSTOMER` prepared for the customer-portal auth phase — see
`apps/api/app/core/roles.py`) sit on top of both layers.

## Money

All monetary values are `NUMERIC` in Postgres and `Decimal` in Python —
never `float`. Over the wire (API <-> frontend), amounts are decimal
strings, not JSON numbers, so no precision is lost to floating-point
rounding. See `packages/types/src/money.ts`.

## Tenant finance accounting

`ledger_entries` is the financial source of truth. `tenant_wallets` is only
ever a summarized current-state cache derived from it — five independently
moving buckets (`available_balance_tzs`, `pending_balance_tzs`,
`reserved_balance_tzs`, `frozen_balance_tzs`, `total_disbursed_tzs`), never
edited directly. Every method that changes a wallet balance
(`app/services/wallet.py`'s `WalletService`) takes a `SELECT ... FOR UPDATE`
row lock on the wallet before reading it, so concurrent operations on the
same tenant's wallet serialize instead of racing into a lost update, and
writes an immutable `LedgerEntry` justifying exactly what changed.

`ledger_entries.entry_type` is one of eight values, enforced by a Postgres
CHECK constraint and mirrored in `app.core.enums.LedgerEntryType`:
`COLLECTION`, `TENANT_SHARE`, `PLATFORM_FEE`, `REFUND`, `REVERSAL`,
`DISBURSEMENT`, `DISBURSEMENT_REVERSAL`, `ADJUSTMENT`. Each entry also
carries a `direction` (`credit`/`debit`, explicit — never inferred from
`entry_type`) and a `wallet_bucket` (which of the five wallet columns
moved, `NULL` for entries that don't move a tenant-owned bucket at all,
like the informational `COLLECTION` record and `PLATFORM_FEE`).

Platform commission is never hard-coded. Each tenant has its own
commercial terms row (`tenant_commercial_terms` — commission rate,
versioned: changing a rate deactivates the old row and inserts a new one,
so history is never overwritten; a partial unique index enforces exactly
one active row per tenant), managed only by a super admin via
`POST /api/v1/tenants/{tenant_id}/commercial-terms`
(`app/services/commercial_terms.py`). `WalletService.process_collection`
fails closed with a `DomainValidationError` if a tenant has no active
commercial terms configured, rather than assuming a default rate.

On a completed customer payment, `WalletService.process_collection` splits
the gross amount using the tenant's own active commercial terms: the
platform fee is quantized to 2dp (`ROUND_HALF_UP`, `app.core.money.
quantize_tzs`) and the tenant share is the remainder by subtraction, so the
two always sum exactly to the gross amount. Three ledger entries are
written in the same locked transaction — an informational `COLLECTION`
record of the gross amount, a `PLATFORM_FEE` record of what the platform
keeps, and the `TENANT_SHARE` entry that actually credits the tenant's
`pending` balance. `CaptivePortalService.mark_transaction_completed` calls
this on every completed payment.

Money moves through the buckets like this:

```
COLLECTION (gross) -> split -> PLATFORM_FEE (kept) + TENANT_SHARE -> pending
pending  -> settle_pending ------------------------------------> available
available -> reserve_for_withdrawal -----------------------------> reserved
reserved -> complete_disbursement (DISBURSEMENT entry) ----> total_disbursed
total_disbursed -> reverse_disbursement (DISBURSEMENT_REVERSAL) --> available
```

`settle_pending` (pending -> available) and `reserve_for_withdrawal`
(available -> reserved, held for an in-flight `Withdrawal`) don't get their
own ledger entry type — `settlement_logs` and `withdrawals.status` are the
source of truth for those two specific moves, the same way the 8-type
vocabulary doesn't include "settlement" or "reserve". `record_refund` and
`record_reversal` are the tested (but not yet externally triggered — no
refund provider integration exists yet) primitives for a `REFUND` (debits
`available`) and a `REVERSAL` (debits `pending`, for a collection later
found bad before it settled). `complete_disbursement`/`reverse_disbursement`
are real and driven end to end by the withdrawal lifecycle below.

No frontend ever computes a balance, and no endpoint ever accepts a raw new
balance value. The only way to manually correct a wallet is
`POST /api/v1/tenants/{tenant_id}/wallet/adjustments` (super admin only) —
a signed delta against one named bucket with a mandatory reason, recorded
as an immutable `ADJUSTMENT` ledger entry attributed to the acting admin.

## Selcom Disbursement architecture

Whether — and how — Infinity Billing ever disburses a tenant's funds is
gated by two independent switches, because the platform must never assume
it legally or commercially holds tenant money:

1. **Settlement mode** (`app.core.enums.SettlementMode`, per tenant,
   versioned exactly like commercial terms — `tenant_settlement_config`,
   `app/services/settlement_config.py`, managed only by a super admin via
   `/api/v1/tenants/{tenant_id}/settlement-config`). A tenant with no
   explicit row is **`direct_merchant_settlement`** — the safe default:
   Selcom settles directly with the tenant's own merchant account, and
   Infinity Billing's wallet is informational only.
   `PayoutService.request_withdrawal` refuses to run for any tenant not
   explicitly switched to **`platform_managed_wallet`**.
2. **`Settings.selcom_disbursement_enabled`** (`app/core/config.py`,
   platform-wide, defaults to `False`) — an explicit business/legal
   approval gate, independent of whether Selcom credentials happen to be
   configured (`SelcomConfig.is_configured`). Checked both when a
   withdrawal is requested and again immediately before submission, so
   flipping it off mid-flight can't be raced.

### Withdrawal lifecycle (threshold-gated Super Admin approval)

Three tables: `withdrawals` (the request itself), `withdrawal_destinations`
(mobile money/bank/Selcom targets a tenant configured, each carrying a
canonical `destination_code` — `app.core.enums.DestinationCode`, the one
source of Selcom FI codes), `withdrawal_events` (an immutable, ordered log
of every status transition — distinct from `ledger_entries`, which only
records money movement).

`withdrawals.status` is one of ten values (`app.core.enums.WithdrawalStatus`),
enforced by a Postgres CHECK constraint:

```
DRAFT -> APPROVED -> PROCESSING -> SUCCESS                 (<= threshold, auto)
                                 -> AMBIGUOUS -> SUCCESS/FAILED  (resultcode 999, query-resolved)
                                 -> FAILED
DRAFT -> PENDING_APPROVAL -> APPROVED -> PROCESSING -> ...  (> threshold, SUPER_ADMIN)
                           -> REJECTED                      (SUPER_ADMIN declines)
DRAFT -> CANCELLED                     (2FA exhausted/expired, or requester cancels)
SUCCESS -> REVERSED                    (super admin only, exceptional)
```

**Approval is a pure amount threshold**
(`Settings.selcom_withdrawal_approval_threshold_tzs`, default `100000`,
server-side only — never a frontend control): `amount <= threshold` skips
human approval entirely; `amount > threshold` requires a `SUPER_ADMIN` —
**never** a tenant user, and never the requester. `approval_required` is
computed once, at request time, and persisted on the row so a later
threshold change never rewrites a past withdrawal's history. 2FA
(`app/services/two_factor.py`) is unrelated to approval and unchanged —
it confirms the *requester's own* identity, independent of who (if anyone)
later reviews the amount.

The full flow (`app/services/payouts.py`'s `PayoutService`), every step
row-locked (`WithdrawalRepository.get_by_id_for_update`) and every
transition written as a `WithdrawalEvent` + an `audit_logs` entry:

1. **`request_withdrawal`** (`TENANT_OWNER` only) — verifies settlement
   mode, the disbursement flag, and the tenant's `payout_enabled` feature
   flag (`tenant_feature_flags` — approval status never overrides this),
   then row-locks and reserves the amount (`WalletService.
   reserve_for_withdrawal`, `available -> reserved`) *before* anything
   else, computes and stores `approval_required`, and issues a one-time
   2FA challenge. A server-generated `idempotency_key` (never
   client-supplied) is stamped on the row once, here, and never
   regenerated — it becomes Selcom's own `transId`.
2. **`confirm_two_factor`** (requester only) — verifies the code. On
   success: `approval_required` withdrawals move to `PENDING_APPROVAL`
   and a Super Admin review email goes out (Resend,
   `send_admin_withdrawal_review_email`); everything else moves straight
   to `APPROVED` and calls `_submit_to_selcom` immediately — no human step
   at all. A wrong code's attempt-increment is committed even though the
   HTTP response is a 422 — only a genuinely exhausted/expired challenge
   auto-cancels the withdrawal and releases the reservation.
3. **`approve_withdrawal` / `reject_withdrawal`** (`SUPER_ADMIN` only —
   `app/api/v1/admin_withdrawals.py`, cross-tenant lookup) — reject
   releases the reservation; approve immediately attempts submission.
4. **`_submit_to_selcom`** — never re-entrant (same "never retry payout
   submission blindly" guarantee as before). Re-verifies the destination
   via `GET /v1/account/lookup` (a fresh `transId`) immediately before
   transferring — the resulting `accountName` is the *only* source of
   `verified_recipient_name`, never a client-supplied value — then moves
   to `PROCESSING` and calls `POST /v1/transaction/process` exactly once
   with `purpose="FT"`. A transport-level failure (timeout/connection
   error) never marks the row FAILED and never resubmits — it queries
   Selcom with the same `transId` instead (`_reconcile_locked`).
5. **`_apply_provider_result`** — interprets a Selcom resultcode
   (`000`=SUCCESS, `111`/`927`=INPROGRESS, `999`=AMBIGUOUS, anything else
   =FAIL — `interpret_resultcode`) from any of three sources: the direct
   `transaction/process` response, a reconciliation `transaction/query`,
   or a webhook-triggered query. SUCCESS calls
   `WalletService.complete_disbursement` (`reserved -> total_disbursed`,
   a `DISBURSEMENT` entry) and cross-checks the provider-reported amount
   against the withdrawal before finalizing — a mismatch becomes
   `AMBIGUOUS`, never a silent finalize. INPROGRESS leaves it `PROCESSING`.
   AMBIGUOUS is never retried — only resolved by a later query. FAIL
   releases the reservation. Idempotent throughout: only acts while
   status is `PROCESSING`/`AMBIGUOUS`.
6. **`reverse_withdrawal`** (super admin only, under
   `/api/v1/tenants/{tenant_id}/withdrawals/{withdrawal_id}/reverse`,
   unchanged) — the exceptional path for an already-`SUCCESS`'d
   disbursement that turns out to be wrong: `WalletService.
   reverse_disbursement` (`total_disbursed -> available`, a
   `DISBURSEMENT_REVERSAL` entry) and the withdrawal moves to `REVERSED`.

### Selcom Business API (`app/integrations/selcom_business/`)

The real, RSA-SHA256-signed transport (developer.selcom.business) —
distinct from `app/integrations/selcom/` (the older, still-unimplemented
Collection API module, untouched). `client.py` implements all four
documented endpoints (`account/lookup`, `transaction/process`,
`transaction/query`, `balance`); `signing.py` builds the exact canonical
string (`timestamp=<iso8601-ms>&field1=value1&...`, fields in
`signed-fields` header order) and signs it with
`cryptography`'s PKCS#1 v1.5; `schemas.py` holds the request/response
shapes and `interpret_resultcode`; `errors.py` the exception hierarchy.
`client.build_url` defensively strips a trailing `/v1` from the
configured base URL before joining a path — the public docs display the
production base AS `https://api.selcom.business/v1` while also
documenting `/v1/...` paths, which would otherwise double up.

**Callback is a signal, never authoritative** — the public docs describe
no callback signature/authentication scheme. `POST
/api/v1/webhooks/selcom-business/disbursement` only extracts
`reference_id`, looks up the matching withdrawal, and calls
`PayoutService.reconcile_withdrawal`, which re-verifies via an
authenticated `GET /v1/transaction/query` before anything is ever
finalized — the callback payload's own `status`/`amount` claims are never
trusted directly. A periodic Celery Beat task
(`app/tasks/reconciliation.py`, every 2 minutes, registered on `apps/api`'s
own `celery_app` — it needs the API's DB/service layer, unlike
`apps/worker`) sweeps every `PROCESSING`/`AMBIGUOUS` withdrawal the same
way, as a safety net for a missed or never-sent callback. This endpoint is
publicly reachable over HTTPS at the Railway URL below with no auth
required (by design — Selcom can't authenticate to it any other way; the
re-verification against Selcom's own signed API is what makes that safe),
and only ever queries, never resubmits, on any input. This callback is
**inbound** (Selcom → Railway web/backend) — it is unrelated to the
outbound IP whitelist discussion below entirely; an inbound HTTPS request
to a publicly reachable endpoint never consumes or depends on an outbound
whitelist slot on either side.

The same sweep also runs `PayoutService.maybe_alert_stale` on anything
still unresolved after the query — ONE Super Admin email (Resend) once a
withdrawal has been `PROCESSING`/`AMBIGUOUS` past
`WITHDRAWAL_PROCESSING_ALERT_MINUTES`/`WITHDRAWAL_AMBIGUOUS_ALERT_MINUTES`
(defaults 30/15), then a `WITHDRAWAL_STALE_ALERT_COOLDOWN_MINUTES` cooldown
(default 60) before it will alert again — deduplicated via the most recent
`withdrawal.stale_alert_sent` audit row for that withdrawal, no new table.
Never a payout-retry prompt; the email is explicit that only re-querying is
safe. Each sweep also writes one `withdrawal.reconciliation_swept` audit
row (`scanned`/`resolved`/`still_pending`/`failed`/`alerted` counts) — the
data behind `GET /api/v1/super-admin/reconciliation-health`, a real,
credential-free operational-visibility endpoint whose `last_run_at`
freshness is the actual signal that Beat+Worker are alive and executing,
not just deployed.

For a `PROCESSING`/`AMBIGUOUS` withdrawal an operator wants resolved right
now rather than waiting up to 120s, `POST
/api/v1/admin/withdrawals/{id}/requery` (SUPER_ADMIN only) runs that same
query-only reconciliation on demand. There is deliberately no
"resubmit"/"resend payout" action anywhere in this API — manually retrying
`transaction/process` is never exposed, by design.

### Production hardening (sandbox remains active — see below)

**Sandbox/production separation** — `SelcomBusinessConfig.
base_url_matches_environment` (`app/integrations/selcom_business/config.py`)
fails closed (`SelcomBusinessMisconfiguredError`) if
`SELCOM_BUSINESS_BASE_URL`'s host doesn't match
`SELCOM_BUSINESS_ENVIRONMENT` — a sandbox host always contains "sandbox";
production must be exactly `api.selcom.business`. Checked on every real
request (`require_configured()`) and once at process boot
(`validate_selcom_startup_config`, called from both `app/main.py` and
`app/core/celery_app.py`) so a mismatch is caught immediately, not on the
first real withdrawal.

**Production payout triple gate** — a real disbursement requires ALL
THREE, independently: `SELCOM_BUSINESS_ENVIRONMENT=production` AND
`SELCOM_DISBURSEMENT_ENABLED=true` AND `SELCOM_PRODUCTION_PAYOUTS_ENABLED=
true` (new; defaults `false`). Flipping environment to "production" — even
together with disbursement_enabled — is never, by itself, enough to submit
a real payout; see `PayoutService._submit_to_selcom`.

**Withdrawal safety limits** (`app/services/payouts.py.
_enforce_withdrawal_limits`) — `WITHDRAWAL_MIN_AMOUNT_TZS`,
`WITHDRAWAL_MAX_SINGLE_AMOUNT_TZS`, `WITHDRAWAL_DAILY_LIMIT_TZS`,
`WITHDRAWAL_DAILY_COUNT_LIMIT` — every one defaults to unset/unenforced
(no product policy has been decided yet); the enforcement code exists and
is tested now so activating one later needs only a Railway variable, not a
deploy. Daily totals use a UTC calendar-day boundary and count every
withdrawal status except `CANCELLED`/`REJECTED`/`FAILED`
(`WithdrawalRepository.daily_totals`) — an operator should confirm this
exact counting policy before relying on it as the final word.

**Environment variable least privilege** — after Option B, only
`infinity-radius` (web) holds Selcom credentials
(`SELCOM_BUSINESS_API_KEY`/`SELCOM_BUSINESS_PRIVATE_KEY_B64`/
`SELCOM_BUSINESS_ACCOUNT_NUMBER`/`SELCOM_BUSINESS_BASE_URL`) — verified
removed from `infinity-radius-worker` (see "Network model" below).
`infinity-radius-worker` still holds Resend credentials (it sends the
stale-withdrawal alert email) and now also
`INTERNAL_WORKER_WEB_HMAC_KEY`/`INTERNAL_WEB_BASE_URL` (its only way to
reach Selcom, indirectly, via web). `infinity-radius-beat` holds neither
Selcom nor Resend credentials — it only ever schedules the task by name,
never executes its body — plus none of `SUPABASE_SECRET_KEY`/
`SUPER_ADMIN_REVIEW_EMAIL`/`NETWORK_AGENT_*` either.

**Selcom provider balance** — `POST /admin/diagnostics/selcom-business/
provider-balance` (SUPER_ADMIN only) exposes developer.selcom.business's
own Balance endpoint result, explicitly labeled "Selcom Provider Balance"
and never confused with a tenant's wallet balance (an entirely separate
concept — see `app/services/wallet.py`). Masks the configured account
number to its last 4 digits even for Super Admin. Unlike
`diagnose_selcom_business` (account-lookup, which uses a hardcoded
sandbox-only test account and refuses to run outside sandbox), this
check is safe in EITHER environment — it always queries whichever
`SELCOM_BUSINESS_ACCOUNT_NUMBER` is actually configured, never a fake
one — so it's the intended non-money-moving production connectivity
check (see the production activation runbook below). Never exposed to
any tenant route.

**Broader withdrawal visibility** — `GET /admin/withdrawals/all`
(SUPER_ADMIN only, optionally `?status=PROCESSING` etc.) lists every
withdrawal across every tenant and status — `DRAFT`, `PENDING_APPROVAL`,
`PROCESSING`, `AMBIGUOUS`, `SUCCESS`, `FAILED`, `REJECTED`, `CANCELLED`,
`REVERSED` — distinct from the narrower `GET /admin/withdrawals` approval
queue (`PENDING_APPROVAL` only, unchanged). The Super Admin disbursements
page now has tabs for each status plus a reconciliation-health banner and
a per-row "Re-query Provider" action for `PROCESSING`/`AMBIGUOUS` rows —
never a resubmit/resend action, which does not exist anywhere in this
API.

### Network model — which service needs which Selcom whitelist

**Option B is implemented (live-verified in sandbox).** The Celery worker
no longer calls Selcom directly for anything — every real
`SelcomBusinessClient` call site now runs only in the web/backend process:

| Call site | Method | Operation | Runtime |
|---|---|---|---|
| `admin_diagnostics.py` | `diagnose_selcom_business` | `account/lookup` | web (SUPER_ADMIN diagnostic) |
| `admin_diagnostics.py` | `selcom_provider_balance` | `balance` | web (SUPER_ADMIN diagnostic) |
| `payouts.py` | `preview_lookup` | `account/lookup` | web (tenant preview, read-only) |
| `payouts.py` | `_submit_to_selcom` | `account/lookup` + `transaction/process` | web only (`confirm_two_factor`, `approve_withdrawal`) — the only path that can move money |
| `payouts.py` | `_reconcile_locked` (via `reconcile_withdrawal` or the new `reconcile_if_pending`) | `transaction/query` | web only — reached by the disbursement webhook, the Super Admin manual `/requery`, **and** `app/api/v1/internal_disbursements.py` (the worker's only path to Selcom, over an internal HMAC-authenticated request) |

`infinity-radius-beat` never imports `SelcomBusinessClient` — it only
schedules the task by name onto Redis. `infinity-radius-worker` no longer
imports it either (see `app/tasks/reconciliation.py`'s module docstring
and `tests/test_reconciliation_task.py::test_reconciliation_module_never_
imports_selcom_business`, a structural test asserting this at the AST
level, not just by convention):

```
Before: web → Selcom; worker → Selcom
After:  web → Selcom; worker → internal HMAC-authenticated endpoint → web → Selcom
```

The worker still owns "which withdrawal needs reconciling and when"
(`PayoutService.list_reconcilable_withdrawals`, a pure DB read) and still
runs the stale-alert check (`maybe_alert_stale`, pure DB + Resend) — only
the actual outbound HTTP call to Selcom moved into web/backend.

**Internal worker → web authentication** (`app/core/internal_auth.py`,
`app/api/v1/internal_disbursements.py`, `app/integrations/internal_web/
client.py`):

- Route: `POST /api/v1/internal/disbursements/reconcile`, body
  `{"withdrawal_id": "<uuid>"}` only — no `transId`, amount, destination,
  or force-flag ever comes from the worker. Response is equally minimal:
  `{"withdrawal_id", "status", "reconciled"}` — no credentials, no
  signature, no raw provider payload.
- Auth: a dedicated HMAC-SHA256 scheme, never the tenant JWT, never the
  Super Admin JWT, and never Railway private networking alone (a request
  reaching this route by hostname is not by itself proof of identity — the
  signature is checked regardless of network path). Canonical string:
  `timestamp\nnonce\nMETHOD\npath\nsha256(body)`, the same convention
  `app/integrations/network_agent/signing.py` already uses for Railway →
  VPS signing, but with its own dedicated secret
  (`INTERNAL_WORKER_WEB_HMAC_KEY`) — never shared with that or any other
  integration's key.
- Replay protection: a 90-second default timestamp tolerance
  (`INTERNAL_REQUEST_MAX_SKEW_SECONDS`) plus a per-request nonce, checked
  atomically against Redis (`SET NX EX`) so a stolen/replayed signed
  request — even one that's still inside the timestamp window — is
  rejected the second time it's used. Constant-time signature comparison
  (`hmac.compare_digest`) throughout.
- Authorization logic lives in `PayoutService.reconcile_if_pending`
  (reused by nothing else duplicating its provider-status-mapping code):
  loads the withdrawal, reconciles (queries Selcom) only if it's still
  `PROCESSING`/`AMBIGUOUS`, and is a safe no-op — no Selcom call at all —
  for any terminal status. `transaction/process` is structurally
  unreachable from this path; `test_internal_disbursements.py` asserts a
  0 call-count for it on every scenario, not just the happy path.
- Transport: worker reaches web over Railway private networking
  (`INTERNAL_WEB_BASE_URL`, the web service's actual `RAILWAY_PRIVATE_
  DOMAIN`-based URL — see Environment variables below), but that's a
  transport choice, not the security boundary; the HMAC check runs
  regardless of whether the route happens to also be technically reachable
  publicly (no CORS is configured for it, and it is never called by any
  browser-facing code).

**Static Outbound IPs — live-reconfirmed via `railway outbound-network
static-ip status`, not assumed:**

- `infinity-radius` (web): enabled, `208.77.244.241`, `152.55.184.241`,
  `152.55.185.190` — the ONLY IPs Selcom ever sees traffic from now.
- `infinity-radius-worker`: still enabled (left as-is; disabling it is an
  operator decision, not automated by this change) — but **no longer
  required for Selcom whitelisting**. Its addresses, for reference only:
  `208.77.244.240`, `152.55.184.240`, `152.55.185.189`.
- `infinity-radius-beat`: not needed and not enabled — it makes no Selcom
  calls, and never did.

| Service | Selcom usage | Static IP required for Selcom | Collection whitelist | Disbursement whitelist |
|---|---|---|---|---|
| `infinity-radius` | Collection (future) + Disbursement | Yes | Yes | Yes |
| `infinity-radius-worker` | None (asks web via internal HMAC endpoint) | **No** | No | **No** |
| `infinity-radius-beat` | None | No | No | No |
| Vercel (frontend) | None | No | No | No |
| DigitalOcean Network VPS | None (Selcom is never reached from there) | No | No | No |

**Collection whitelist** (future — Collection API is not implemented in
this codebase): web/backend IPs only — `208.77.244.241`, `152.55.184.241`,
`152.55.185.190`.

**Disbursement whitelist (final, current, real)**: web's 3 IPs only —
`208.77.244.241`, `152.55.184.241`, `152.55.185.190`. **Worker's IPs
(`208.77.244.240`, `152.55.184.240`, `152.55.185.189`) are explicitly NOT
required for any Selcom whitelist after this change** — they were only
ever needed under the pre-Option-B architecture. Collection and
Disbursement whitelists are now identical, comfortably inside Selcom
sandbox's observed 5-IP whitelist cap (the concrete constraint that
motivated implementing Option B — see history below).

**If Railway ever changes web's static IPs** (networking reconfiguration,
service recreation, IP reallocation) — re-run `railway outbound-network
static-ip status` against `infinity-radius` and update the Selcom
whitelist(s) BEFORE relying on it for provider calls again. Worker's IPs
no longer need tracking for this purpose at all.

### History: why Option B was implemented (decision gate, now resolved)

Selcom's sandbox portal caps whitelist entries at 5 IPs. Before Option B,
the architecture needed 6 (web's 3 + worker's 3, a genuinely different,
non-overlapping set) — one short of the cap. Two options were evaluated:

- **Option A** — ask Selcom to raise the production whitelist limit and
  keep both web and worker calling Selcom directly. Never pursued; not
  needed once Option B proved sufficient.
- **Option B** (chosen and implemented) — centralize all Selcom egress in
  web/backend; worker asks web via an internal HMAC-authenticated
  endpoint instead of calling Selcom itself. See "Network model" above
  for the implemented design.

This section is kept for historical context only — the decision is
resolved, Option B is implemented, and the whitelist requirement above
("Network model") is the current, authoritative answer.

**Custom API domain** — none exists yet; the public backend URL remains
`https://infinity-radius-production.up.railway.app` (used as-is for the
disbursement callback). A custom domain can be added later if desired —
not invented here.

**Production activation runbook — prepared, NOT executed.** No step below
has been run; `SELCOM_BUSINESS_ENVIRONMENT` remains `sandbox` and
`SELCOM_PRODUCTION_PAYOUTS_ENABLED` remains `false`.

1. Obtain real production Selcom Business credentials (API key, RSA
   private key, account number) from Selcom.
2. Re-check Railway's *current* static outbound IPs for `infinity-radius`
   (web) only — do not trust the list printed here without re-verifying.
   `infinity-radius-worker`'s IPs are NOT needed for this (Option B —
   see "Network model" above); do not whitelist them.
3. Whitelist web's 3 IPs in the production Selcom disbursement
   application. **This is already comfortably inside the 5-IP cap the
   sandbox portal shows** — still worth confirming the production portal's
   own limit, but "continue without whitelisting" is a sandbox-only
   accommodation and should not be relied on for production regardless.
4. Configure the production callback URL in the Selcom portal (same path,
   `/api/v1/webhooks/selcom-business/disbursement`, against the real
   production backend URL).
5. Enter production Selcom credentials directly into Railway Variables on
   `infinity-radius` (web) only — `infinity-radius-worker` does not need
   them and should not receive them. Never GitHub, Vercel, frontend, docs,
   chat, or logs.
6. Verify the environment/base-URL pairing
   (`SELCOM_BUSINESS_ENVIRONMENT=production` with the real
   `https://api.selcom.business` base URL) — `validate_selcom_startup_config`
   will refuse to boot on a mismatch, which is the intended safety net,
   not a bug to work around.
7. Keep `SELCOM_PRODUCTION_PAYOUTS_ENABLED=false` initially even after the
   above — credentials configured with payouts still off is the correct,
   safe state to verify connectivity from.
8. If Selcom's API supports a non-money-moving connectivity check (e.g.
   `account/lookup` against a real but harmless account), run one to
   confirm signing/auth/IP-whitelist all work before touching the payout
   gate.
9. Get explicit operator sign-off that production activation is
   deliberately intended right now.
10. Set `SELCOM_PRODUCTION_PAYOUTS_ENABLED=true`.
11. Perform ONE small, controlled real withdrawal: an internal/owner test
    tenant, an operator-approved small amount, a verified destination
    account the operator actually controls, real email OTP, below the
    100,000 TZS Super Admin threshold unless specifically testing that
    flow separately, with a Super Admin actively watching logs/dashboard.
12. Verify end to end: `transaction/process` result, `transaction/query`
    reconciliation, the callback (if Selcom sends one), ledger entries,
    the Resend confirmation, and that Celery reconciliation picked it up
    correctly if it wasn't instant.
13. If anything doesn't match expectations, set
    `SELCOM_PRODUCTION_PAYOUTS_ENABLED=false` again immediately — the kill
    switch is designed to be fast and requires no deploy.

None of this has been executed as part of this task.

**Abort conditions** — stop and set `SELCOM_PRODUCTION_PAYOUTS_ENABLED=
false` immediately (never manually edit a financial DB row to "fix" it)
if, during the first real payout, any of: a provider configuration
mismatch, an unexpected base URL, an IP-whitelist rejection, an RSA
signature failure, a wallet inconsistency, an unexpected duplicate
provider request, an unknown/unrecognized status, reconciliation being
unavailable, a callback amount mismatch, a ledger mismatch, or any OTP
security issue.

**Success criteria** — the first real payout is successful only if:
exactly one withdrawal was created, exactly one reservation, exactly one
provider `transId`, the provider accepted/completed it, a provider receipt
was recorded, the wallet amount and `total_disbursed` are both correct,
the reservation returned to exactly zero, exactly one final ledger debit
exists, the OTP was genuinely verified, no secret leaked anywhere, the
audit trail is complete, and the callback/reconciliation path proved
idempotent (a repeat produced no second effect).

**High-value (>100,000 TZS) production test — separate, later, only after
the small test above succeeds cleanly.** Expected sequence: funds reserve
→ OTP email → OTP verified → `PENDING_APPROVAL` (provider_reference stays
`null`) → Resend Super Admin email → Super Admin reviews and approves →
exactly one `transaction/process` call → provider completion → ledger
finalization. A separate reject test (same setup, Super Admin rejects
instead) should also be run once, confirming the reservation releases and
Selcom is never called. Neither has been executed as part of this task.

**Pre-payout checklist** — require ALL of the following true before
`SELCOM_PRODUCTION_PAYOUTS_ENABLED` is ever set `true`:

- [ ] Selcom production credentials configured (Railway only)
- [ ] Production base URL correct and environment-paired
  (`validate_selcom_startup_config` passing)
- [ ] `infinity-radius` (web)'s *current* static outbound IPs whitelisted
  in the production Selcom portal (re-check — don't trust a historical
  list; worker's IPs are not needed, see "Network model" above)
- [ ] `INTERNAL_WORKER_WEB_HMAC_KEY` set on both `infinity-radius` and
  `infinity-radius-worker`, and `INTERNAL_WEB_BASE_URL` set on
  `infinity-radius-worker` to web's real Railway private URL
- [ ] Production callback configured in the Selcom portal
- [ ] Backend (`infinity-radius`), Worker, Beat, Redis, Supabase, Resend
  all healthy
- [ ] `alembic current` confirms production is at head, no unapplied
  migration, migration safety guard active
- [ ] OTP delivery tested (a real email received)
- [ ] Test tenant has sufficient available wallet balance
- [ ] Withdrawal destination account verified
- [ ] Withdrawal limit policy explicitly approved by the operator (see
  below — currently NOT decided)
- [ ] Production Selcom provider balance sufficient (if/when balance
  visibility exists — see below)
- [ ] `SELCOM_DISBURSEMENT_ENABLED=true`
- [ ] `SELCOM_BUSINESS_ENVIRONMENT=production`
- [ ] `SELCOM_PRODUCTION_PAYOUTS_ENABLED=false` initially, even with
  everything else above true
- [ ] Explicit operator final sign-off obtained

Only after every box above is checked may
`SELCOM_PRODUCTION_PAYOUTS_ENABLED` be set `true` — and not as part of
this task.

**Operator monitoring checklist** for the first payout (never expose a
secret while watching): Railway web logs, Worker logs, Beat logs, the
Super Admin dashboard, `GET /super-admin/reconciliation-health`, the
withdrawal's own event history, the Selcom Business portal's own
transaction view, and the wallet/ledger state.

### Production incident: transaction/query amount includes the provider charge (2026-09-19)

The first real production disbursement (TZS 5,000 principal, TZS 150
Selcom transfer charge, both confirmed via the authenticated
`account/lookup` call at submission time) was accepted by Selcom
(`transaction/process` resultcode `111`, in progress) and later reported
COMPLETED by an authenticated `transaction/query` (resultcode `000`) —
but `data.amount` came back as **5150.00**, not the 5000.00 principal.
The then-existing amount check compared only for exact equality against
`withdrawal.amount` and correctly refused to finalize on trust, moving
the withdrawal to `AMBIGUOUS` rather than guessing — funds stayed
reserved, nothing was double-counted, no resubmission occurred.

**Documented vs. observed Selcom semantics**: Selcom's public webhook
callback documentation describes `amount` as the principal transfer
amount, with `charges` returned as a separate field. `transaction/query`
is only documented as returning a transaction amount, with no separate
query-side charges field. The real production response did not match
this — it appears (one observed transaction; not yet confirmed by
Selcom support) that `transaction/query`'s `data.amount` can report the
total debited amount (principal + Selcom's own transfer charge) rather
than the principal alone.

**Fix** (`app/services/payouts.py.match_provider_amount`,
`app/core/enums.ProviderAmountMatch`): a finalization now succeeds only
if the provider-reported amount is EXACTLY one of two forms — never a
tolerance, percentage band, or `>=` comparison:

- `PRINCIPAL_EXACT` — `provider_amount == withdrawal.amount`
- `PRINCIPAL_PLUS_STORED_PROVIDER_CHARGE` — `provider_amount ==
  withdrawal.amount + withdrawal.provider_charge`, where
  `provider_charge` is *only* the value already stored on this specific
  withdrawal from its own authenticated `account/lookup` at submission
  time (`PayoutService._submit_to_selcom`) — never a charge asserted by
  an inbound callback payload, never client-supplied, never freshly
  computed. If `provider_charge` is unset, only the exact-principal form
  is valid. A negative stored charge is never trusted either way.

The withdrawal principal that gets finalized (the wallet debit,
`total_disbursed`) is always `withdrawal.amount` — 5,000 in this case —
never the provider-reported total, even when that total is what
justified the match. The Selcom charge stays separately recorded on
`withdrawal.provider_charge`; no platform policy exists yet to pass it
on to the tenant.

Two more fail-safe checks were added alongside it, in the same
never-finalize-on-mismatch style: a **currency** check
(`provider_currency == withdrawal.currency`) and a **transId** check
(`provider_trans_id == withdrawal.idempotency_key`) — both defense in
depth (this process only ever queries/submits using its own
idempotency_key), both skipped (not enforced) when the provider response
simply doesn't include that field, same as the pre-existing amount
check's own behavior when no amount is returned at all.

Which form matched is recorded on the `withdrawal.success` audit log
entry (`metadata.amount_match`) — `PRINCIPAL_EXACT` or
`PRINCIPAL_PLUS_STORED_PROVIDER_CHARGE` — so a real discrepancy stays
auditable after the fact rather than silently absorbed.

**Operator follow-up prepared for Selcom support** (not yet sent/answered
— the fix does not depend on a response, since we have a real observed
production transaction either way): *"GET /v1/transaction/query returned
`data.amount` as principal + transfer charge for a COMPLETED
disbursement, while the public callback documentation describes `amount`
as the principal transfer amount excluding charges (with `charges`
separate). Please confirm the intended semantic of
`transaction/query`'s `data.amount` when transaction charges apply, and
whether this differs from the callback payload's `amount` field."*

**No schema migration was needed or made** — `withdrawals.provider_charge`
already existed (populated since the original disbursement
implementation) and was sufficient on its own.

### Withdrawal limit policy — operator decision required

`WITHDRAWAL_MIN_AMOUNT_TZS`, `WITHDRAWAL_MAX_SINGLE_AMOUNT_TZS`,
`WITHDRAWAL_DAILY_LIMIT_TZS`, `WITHDRAWAL_DAILY_COUNT_LIMIT` are all
implemented, tested, and currently **unset (disabled)** — confirmed live
on Railway. No operator has yet made a real product/risk decision on
these four values. This platform will not silently activate one.

The four decisions needed:

| # | Decision | Variable |
|---|---|---|
| A | Minimum single withdrawal | `WITHDRAWAL_MIN_AMOUNT_TZS` |
| B | Maximum single withdrawal | `WITHDRAWAL_MAX_SINGLE_AMOUNT_TZS` |
| C | Maximum a tenant may withdraw in one day (sum) | `WITHDRAWAL_DAILY_LIMIT_TZS` |
| D | Maximum withdrawals a tenant may make in one day (count) | `WITHDRAWAL_DAILY_COUNT_LIMIT` |

**OPTIONAL STARTING PROPOSAL — Infinity Billing internal risk-control
suggestion only, NOT a Selcom limit, NOT active, NOT in Railway, and
requires explicit operator approval before it becomes any of those:**

- Minimum: TZS 5,000
- Maximum single: TZS 2,000,000
- Daily amount: TZS 5,000,000
- Daily count: 5

These are starting-point suggestions for the operator to accept, adjust,
or reject — not a decision this codebase has made on anyone's behalf.

Run locally against the sandbox base URL first
(`SELCOM_BUSINESS_ENVIRONMENT=sandbox`) — no production disbursement until
signing, lookup, process, query, and callback/reconciliation are all
verified working end to end.

### Withdrawal OTP — real email delivery via Resend

`app/services/two_factor.py` generates a cryptographically secure 6-digit
OTP (`secrets.randbelow`) and stores only an HMAC-SHA256 hash of it, keyed
by `Settings.otp_verification_secret` — never a bare/unsalted hash, since a
6-digit code's keyspace (1M values) would otherwise be brute-forceable
offline from a DB leak alone. The raw code is handed directly to
`ResendEmailService.send_withdrawal_otp_email` (`app/services/payouts.py`'s
`_issue_and_send_otp`) and never persisted, logged, or returned by any API
response — `WithdrawalRequestResult`/`WithdrawalOtpResendResult` only ever
carry `otp_sent`/`masked_email`/`expires_in_seconds`.

The email always goes to the requester's own **verified** email —
resolved server-side from `profiles.email` + `tenant_verifications
.email_verified_at` (the same Supabase-confirmed address the rest of the
onboarding flow already trusts), never a frontend-supplied destination.
An unverified email fails the withdrawal closed with a generic message
before any funds are ever reserved.

Configurable via `WITHDRAWAL_OTP_TTL_SECONDS` (default 600),
`WITHDRAWAL_OTP_MAX_ATTEMPTS` (5), `WITHDRAWAL_OTP_RESEND_COOLDOWN_SECONDS`
(60), and `WITHDRAWAL_OTP_MAX_SENDS` (5) — a resend always invalidates the
previous code (issue_challenge overwrites the stored hash/expiry/attempt
counter atomically under the withdrawal's row lock), and an OTP that's
expired or has exhausted its attempts cancels the withdrawal outright
(releasing the reservation) rather than leaving it stuck. `WithdrawalRead`
exposes only `two_factor_confirmed_at` (a timestamp, not the code) — the
one thing a reviewing Super Admin is allowed to know about 2FA state.

SMS is out of scope — email via Resend is the only channel.

## Selcom Mobile Checkout Collection architecture

**Customer/subscriber payments into a tenant's wallet** via mobile-money
STK push — `https://developers.selcommobile.com/` (`#authentication`,
`#checkout-api`, `#create-order-minimal`,
`#process-order-wallet-pull-payment`). Deliberately a completely separate
integration from Selcom Business Disbursement above: own credentials
(`SELCOM_COLLECTION_*`, never `SELCOM_BUSINESS_*`), own signing scheme,
own client/config/errors/schemas package
(`app/integrations/selcom_collection/`), own service
(`app/services/collections.py`), own webhook route
(`POST /api/v1/webhooks/selcom-collection/checkout`), own Celery task.
Neither integration imports from the other. Per the operator, **no
sandbox exists for these credentials** — every configured value is
inherently production, unlike Disbursement's sandbox/production split.

### Authentication

Digest-based, not RSA-only like Business:

```
Authorization: SELCOM <Base64(api_key)>
Timestamp:     ISO 8601 with a UTC offset, e.g. "2026-09-19T12:00:00+00:00"
Digest-Method: HS256 | RS256
Digest:        Base64(HMAC_SHA256(signing_string, api_secret))          [HS256]
               Base64(RSA_SHA256_PKCS1v15(signing_string, private_key)) [RS256]
Signed-Fields: comma-separated field names, in the exact order used to
               build the signing string (timestamp is always implicit
               and first, never itself listed)

signing_string = f"timestamp={timestamp}&{field1}={value1}&{field2}={value2}..."
```

`app/integrations/selcom_collection/signing.py` implements both the
outbound signer (`sign_request`, used by the client for every call) and
the inbound verifier (`verify_webhook_request`, used only by the webhook
route) — genuinely independent of `selcom_business/signing.py`, sharing
only the underlying `cryptography.hazmat` RSA primitive conceptually,
never a class or secret.

**Documentation conflicts observed** (both worth an operator follow-up to
Selcom support, neither blocks this implementation since the concrete
worked examples resolve them unambiguously):

1. **Signed-Fields sample vs. actual payload.** Both the
   `create-order-minimal` and `webhook-callback` sections' sample headers
   list a `Signed-Fields` value that doesn't match the fields shown in
   that same section's own example payload. Resolved by following the
   docs' own *stated rule* (Signed-Fields = the actual fields sent, in
   the order sent) rather than copying an inconsistent sample.
2. **Timestamp format.** The Authentication section's own worked example
   uses full ISO 8601 with a UTC offset (`"2019-02-26T09:30:46+03:00"`);
   every individual endpoint's curl sample instead shows the literal
   placeholder `"{timestamp in yyyy-dd-mm H:i:s format}"` — a different,
   non-ISO shape, and internally inconsistent even in its own field order
   (`yyyy-dd-mm` is neither `Y-m-d` nor `d-m-Y`). Resolved by following
   the Authentication section's concrete, unambiguous example; a
   placeholder string is not evidence of a real format. UTC offset is
   used specifically (not local time) to avoid DST/locale ambiguity —
   the docs constrain the *shape*, not the *zone*.
3. **`phone` vs `msisdn`.** `order-status`'s worked JSON example calls a
   field `phone`; the field-description table directly below it calls
   the same concept `msisdn`. `OrderStatusData` accepts both defensively
   (`schemas.py`'s `_accept_msisdn_alias`), preferring `phone` if both are
   somehow present, inventing neither.

Two bugs were caught by the test suite before any credential was ever
configured and fixed the same day (2026-09-19), both in
`verify_webhook_request` and both would have made every genuinely valid
webhook fail verification in production:

- A stray, unconditional `raise SelcomCollectionAPIError(...)` left over
  from copy-pasting `compute_digest_for_verification`'s
  unsupported-digest-method branch sat after the real digest-match check,
  so even a **correct** signature fell through to an unconditional raise
  instead of returning. Caught by
  `test_verify_webhook_request_accepts_a_genuinely_valid_signature`.
- `app/api/v1/webhooks.py` builds `headers = dict(request.headers)` from
  an ASGI `Request`, whose headers are always lowercase on the wire —
  but `verify_webhook_request`'s header lookups used the exact-case
  constants (`"Authorization"`, `"Timestamp"`, ...), so a real request's
  headers would never match. Fixed by lowercasing both sides of every
  lookup inside `verify_webhook_request`, so it works regardless of the
  caller's header casing. Caught by
  `test_verify_webhook_request_accepts_lowercase_header_keys`.

### Two independent kill switches

Mirrors `SELCOM_PRODUCTION_PAYOUTS_ENABLED`'s role for Disbursement, but
as two gates instead of one, since Collection additionally needs a
general "implemented and configured" switch distinct from "allowed to
send a live STK":

- `SELCOM_COLLECTION_ENABLED` — the general feature gate.
- `SELCOM_COLLECTION_PRODUCTION_ENABLED` — the second gate; since no
  sandbox exists, this is the only thing standing between "configured"
  and "will actually push a real STK to a real phone."

Both default `false`. `initiate_collection` checks both before ever
constructing a `SelcomCollectionClient`. Credential validation itself
(`SelcomCollectionConfig.require_configured`) is deliberately **lazy** —
never checked at import/`app/main.py` startup time, unlike Disbursement's
`validate_selcom_startup_config` — a direct response to the real
2026-09-19 incident where a malformed Disbursement credential crashed the
entire web service at boot. A bad Collection credential can now only ever
break Collection requests, and only once `SELCOM_COLLECTION_ENABLED` is
even on.

### Flow

1. `initiate_collection` (`POST /api/v1/collections`) creates a local
   `Transaction` row first (status `CREATED`, globally-unique
   `reference = f"col-{uuid4().hex}"` — generated before Selcom is ever
   contacted, so a webhook can resolve it before the tenant is known),
   then calls `create-order-minimal`, then immediately `wallet-payment`
   (the actual STK/wallet-pull push) — in that order, so a failure at
   either step leaves an honest, already-persisted `FAILED` row rather
   than nothing. A successful `wallet-payment` response (resultcode
   `111`) only means Selcom accepted the request; the transaction moves
   to `STK_SENT`, never `COMPLETED`, at this point.
2. **The wallet is only ever credited by one function**,
   `CollectionService._apply_order_status`, and only ever from a value
   this process obtained itself via its own authenticated
   `GET /v1/checkout/order-status` call — never from an inbound webhook's
   own claims. Finalization requires an **exact** match (no tolerance) on
   `transid`, `order_id`, and `amount` against what this transaction
   itself recorded; any mismatch moves the transaction to `AMBIGUOUS`
   rather than crediting on a guess — the same
   never-trust-a-callback's-own-claims principle as
   `app/services/payouts.py`, deliberately non-negotiable from day one
   given the real Disbursement amount-shape incident above. On a genuine
   `COMPLETED` match, it calls the pre-existing, unmodified
   `WalletService.process_collection` (no new ledger types invented) —
   the same commission-split path every other collection already uses —
   then transitions to `COMPLETED`.
3. The webhook (`POST /api/v1/webhooks/selcom-collection/checkout`) is
   signature-verified (see above) and, per Selcom's own docs, **only ever
   fires on a successful transaction** — so it is used purely as a SIGNAL
   to go run step 2's authenticated query, never as a source of truth for
   failure/cancellation. An unverified signature is saved (audit trail)
   but never acted on.
4. `app/tasks/collections.py`'s
   `infinity_radius.reconcile_pending_collections` Celery Beat task
   (every 180s — Selcom's own general guidance to wait ~3 minutes before
   polling an unresolved transaction) is the safety net for everything
   else: `CREATED`/`STK_SENT`/`PENDING`/`INPROGRESS`/`AMBIGUOUS` orders
   that never got a webhook at all (declined, cancelled, expired, lost
   callback). Option B network centralization applies exactly as it does
   for Disbursement: the worker holds zero Selcom Collection credentials
   and never imports `app.integrations.selcom_collection` — it only
   decides *which* orders need reconciliation (a pure DB read) and asks
   web's own HMAC-authenticated internal endpoint
   (`POST /internal/collections/reconcile`,
   `app/api/v1/internal_collections.py`) to actually query Selcom, reusing
   the same `InternalWebClient`/`INTERNAL_WORKER_WEB_HMAC_KEY` Disbursement
   already uses — not a second internal secret.

### Database

`transactions` gained seven columns (migration
`d155f04b789e_selcom_collection_columns`, `down_revision=9c1e5f4a2d7b`):
`collection_transid`, `payer_phone`, `provider_resultcode`,
`provider_message`, `stk_requested_at`, `completed_at`, `failed_at`, plus
`status`'s server default changing from `"pending"` to `"CREATED"`. No new
tables — the existing `transactions`/`payment_webhooks` tables were
sufficient. **This migration has been applied to the local test database
only, never to production** — it must be applied to Railway's production
Postgres by an operator (`alembic upgrade head` against
`DATABASE_URL`) before Collection can be used at all, independent of and
prior to either kill switch being turned on.

### Config variables (names only — see `.env.example`, never set here)

`SELCOM_COLLECTION_BASE_URL`, `SELCOM_COLLECTION_API_KEY`,
`SELCOM_COLLECTION_API_SECRET` (HS256), `SELCOM_COLLECTION_PRIVATE_KEY_B64`
(RS256), `SELCOM_COLLECTION_DIGEST_METHOD`, `SELCOM_COLLECTION_VENDOR`,
`SELCOM_COLLECTION_ENABLED`, `SELCOM_COLLECTION_PRODUCTION_ENABLED`. Web
service only — never worker, beat, Vercel, the Network Agent, or
MikroTik, and never a `NEXT_PUBLIC_SELCOM_COLLECTION_*` frontend variable
(none should ever exist).

### Collection identifiers — three distinct things, never conflated

A Collection order involves three different identifiers. Conflating two of
them sent a genuinely successful TZS 1,000 production payment to
`AMBIGUOUS` on 2026-09-19, leaving a real customer payment uncredited
until the fix shipped:

| Identifier | Who generates it | Where it appears | Role |
|---|---|---|---|
| `order_id` (our `transactions.reference`, `col-…`) | **Infinity Billing** | sent to create-order-minimal, **echoed back** by order-status | **The correlation key** — compared for exact equality |
| local request transid (`transactions.collection_transid`, `txn-…`) | **Infinity Billing** | sent to wallet-payment | Our own request identifier. **Selcom never echoes it back.** Never overwritten by any provider response |
| provider/channel transid (order-status `data.transid`, e.g. `DIK1X2R6BW`) | **the payment channel** (M-Pesa/Tigo/Airtel) | order-status, on COMPLETED only | **Evidence/receipt** — stored in `provider_reference`, never compared |

Selcom's docs define the response field exactly as *"Unique transaction
identifier from the payment channel. Available on COMPLETED payments
only"* — it is the operator's reference, the one the payer sees on their
own SMS receipt, not an echo of what we submitted. A fourth value,
Selcom Gateway's own `data.reference` ("PG unique payment identifier"),
is a third provider-side id; `provider_reference` stores the channel
transid in preference to it, falling back when absent.

**Why this matters:** an equality check between the local request transid
and the provider/channel transid can never pass, so it silently converts
every successful payment into `AMBIGUOUS`. The failure is safe (no credit,
no guess) but total. Only `order_id`, `amount`, and `currency` are valid
finalization controls; the provider transid and gateway reference are
evidence, and their absence never blocks a finalization.

### Collection status model — hardened after the first live test (2026-09-19)

The first controlled live Collection test (TZS 1,000 to an operator-owned
phone) had the payer deliberately delay the PIN and then **decline** the
STK prompt. Selcom's authenticated `order-status` nevertheless kept
returning `PENDING` for 45+ minutes across 14 reconciliation cycles — it
never transitioned to any terminal state. No wallet was credited at any
point (correct), but the order would have sat `PENDING` indefinitely.

**What the official docs do and don't say** (re-fetched and re-read
2026-09-19, raw HTML rather than a summarizer):

- `order-status`'s documented `payment_status` set is exactly
  `PENDING, COMPLETED, CANCELLED, USERCANCELLED, REJECTED, INPROGRESS`.
  There is no `DECLINED`, `FAILED`, `EXPIRED`, or `TIMEOUT` value.
- **No timeout/expiry is documented** for the wallet-payment/STK step, or
  for how long `order-status` may keep reporting `PENDING`.
- `create-order-minimal` *does* document an **optional `expiry`
  parameter ("Expiry in minutes", example `60`)** — which this
  integration currently never sends. What Selcom's default is when it is
  omitted is not documented.
- The `Cancel Order` endpoint (`DELETE /v1/checkout/cancel-order`, also
  not yet implemented here) states *"An expired or completed order cannot
  be cancelled"* — so the concept of an expired order exists on Selcom's
  side, even though it is not a documented `payment_status` value.
- **Real spelling inconsistency in Selcom's own docs**: the
  `#get-order-status` section spells it `USERCANCELLED` (double L); the
  `#webhook-callback` section spells the same concept `USERCANCELED`
  (single L). Both are now accepted, mapping to the same local status.

**What changed here** (`app/core/enums.py`, `app/services/collections.py`,
`app/integrations/selcom_collection/constants.py`):

- Added local `CollectionStatus.DECLINED` (terminal) and mapped
  `DECLINED`/`FAILED`/`EXPIRED` **defensively** — clearly marked in code
  as NOT documented Selcom values, so that if a real response ever uses
  one it finalizes cleanly instead of falling through to `AMBIGUOUS`.
  Inert if Selcom never sends them.
- An explicitly-mapped terminal provider status now always wins, even
  over a transaction previously flagged for review.
- A genuinely unrecognized `payment_status` still becomes `AMBIGUOUS` —
  never silently collapsed into `PENDING`, never credited.
- Added `CollectionStatus.REQUIRES_REVIEW`: an **Infinity Billing
  operational flag**, not a Selcom status. Once a still-PENDING/
  INPROGRESS order outlives `SELCOM_COLLECTION_PENDING_REVIEW_MINUTES`
  (default 30, `0` disables), it is flagged once, audit-logged, and left
  **deliberately non-terminal** — so the sweep keeps polling and a later
  genuine `COMPLETED` or terminal failure still resolves it normally.
  It can never cause a wallet credit.
- `order-status`'s wrapper-level `resultcode`/`result`/`message` are now
  logged (sanitized — never headers, keys, or signatures) on every query
  and persisted to `provider_resultcode`, closing the observability gap
  found while assembling the first support-escalation package.

**No database migration was required** — `transactions.status` is a plain
`Text` column with no CHECK constraint, so new status values need no
schema change.

**Open question with Selcom support** (not blocking): why does
`order-status` stay `PENDING` long after an explicit payer decline, what
terminal status should integrators expect, what is the default `expiry`
when the parameter is omitted, and does an expired order ever surface a
distinct `payment_status`?

### Status as of 2026-09-19

Implemented and tested; **not live**. `SELCOM_COLLECTION_ENABLED` and
`SELCOM_COLLECTION_PRODUCTION_ENABLED` are both unset (default `false`)
everywhere, no real Selcom Collection credentials have been entered
anywhere, no live connectivity test has been made, and no real STK push
has ever been sent. The migration above has not been applied to
production. Frontend UI for initiating/tracking a Collection (tenant
dashboard) is not yet built — the API (`POST /api/v1/collections`,
`GET /api/v1/collections/{id}`) exists and is tested, but nothing in
`apps/web` calls it yet.

## Tenant dashboard

The tenant dashboard landing page (`apps/web/app/dashboard/page.tsx`) is
backed entirely by real aggregation queries — `app/services/dashboard.py`'s
`DashboardService`, exposed via `app/api/v1/dashboard.py`:

```
GET /api/v1/dashboard/summary             -- the 6 KPI cards, one query each
GET /api/v1/dashboard/collections-trend   -- daily gross COLLECTION totals, trailing 14 days
GET /api/v1/dashboard/session-trend       -- daily session-start counts, trailing 14 days
GET /api/v1/dashboard/package-performance -- per-package subscription/revenue ranking
GET /api/v1/routers/health                -- per-router status + honestly-null telemetry
```

Every one of these is tenant-scoped via `TenantContext`/`require_tenant_role`
(`app.core.context`) — a client can never supply or influence which
tenant's numbers come back, the same trust chain every other production
endpoint uses. "Today" is computed in `Settings.default_timezone`
(Africa/Dar_es_Salaam), not UTC, so a day boundary lines up with when a
Tanzanian operator actually experiences "today".

`DashboardSummaryRead` returns plain real numbers (never a `MetricValue`
placeholder-status wrapper) — `online_users`, `today_collections_tzs`,
`active_vouchers`, `routers_online`, `routers_total`, `failed_transactions`,
`available_wallet_balance_tzs` — because these are always computable
COUNT()/SUM() queries, not integrations that can be "not configured". A
brand-new tenant legitimately gets all zeros; that is the correct answer,
not a placeholder the frontend has to special-case.

The two trend endpoints and package-performance never fabricate a data
point to make a chart "look full": `collections_trend`/`session_trend`
return `[]` when there is no real activity anywhere in the window (the
frontend renders `EmptyChartState` — "No collections recorded yet" /
"No activity recorded yet" — never a flat invented line), and only fill
zero-value days *between* two real data points once at least one real
value exists in the window. `package_performance` returns `[]` when no
subscription has ever been created against any package, even if packages
themselves exist.

`GET /api/v1/routers/health` (`RouterService.health`, registered before
`/{router_id}` — same route-ordering class of bug as payouts.py's
`/destinations`) returns each router's real `status`/`last_seen_at` (only
ever written by the not-yet-built Network Agent monitoring integration, so
realistically `"unknown"`/`null` today — never fabricated to look
otherwise) alongside `active_users`/`latency_ms`/`cpu_load_pct`/
`uptime_seconds`, which have no backing telemetry pipeline at all and are
always `null` — the frontend renders "Unavailable" for each, never a
random number.

On the frontend, `packages/ui` gained a small dashboard component family —
`DashboardMetricCard`, `DashboardSection`, `EmptyChartState`,
`RouterHealthCard`, `DashboardMetricGridSkeleton`/`DashboardChartSkeleton`/
`DashboardListSkeleton`, and a shared `formatMoney()` helper (also now used
internally by `MoneyDisplay`) that renders `"TZS 1,500"`-style amounts via
`Intl.NumberFormat("en-TZ", { currencyDisplay: "code" })` — the ISO code is
always shown, never a symbol that could be mistaken for another currency.
Every dashboard data-fetching component (`apps/web/components/dashboard/*`)
follows the same loading/error/empty/success branching already established
by `useApiQuery` (`apps/web/lib/hooks/use-api-query.ts`) — no dashboard
panel silently substitutes a fake row for a failed or empty fetch.

The tenant's real name and role (`GET /api/v1/auth/me` ->
`CurrentUserRead.tenant_name`/`.roles`, via the new
`apps/web/lib/hooks/use-current-user.ts`) now drive the dashboard shell's
top-bar title and sidebar footer role label — previously hard-coded
strings (`"Tenant Dashboard"`, `"Tenant Operator"`).

## Super-admin dashboard

The platform-wide super-admin landing page (`apps/web/app/super-admin/page.tsx`)
mirrors the tenant dashboard's contract exactly, but aggregated across
every tenant instead of one — `app/services/super_admin_dashboard.py`'s
`SuperAdminDashboardService`, exposed via new routes appended to the
existing `app/api/v1/super_admin.py`:

```
GET /api/v1/super-admin/dashboard-summary      -- the 9 KPI cards
GET /api/v1/super-admin/collections-trend      -- daily gross COLLECTION totals, all tenants, trailing 14 days
GET /api/v1/super-admin/tenant-growth-trend    -- new tenants per day, trailing 30 days
GET /api/v1/super-admin/pending-payouts        -- withdrawals in PENDING_APPROVAL/APPROVED, joined to tenant name
GET /api/v1/super-admin/audit-logs             -- platform-wide audit trail (tenant_id=None — no tenant filter)
```

These are deliberately **new** routes, not a rewrite of the existing
`/overview`/`/resources/{resource}`/`/system-health` stubs in the same
file — those three keep their exact `MetricValue`/`ResourceListResponse`
shape (`tests/test_super_admin.py` locks it in, and some earlier-phase
frontend calls still hit them), the same "add new, don't mutate the old
stub" precedent the tenant dashboard set with `/api/v1/tenant/overview`
vs. `/api/v1/dashboard/*`.

Of the 9 cards, 8 are fully real aggregations (`active_tenants`/
`suspended_tenants` — `Tenant.status`, `routers_total`/`routers_online`,
`radius_active_sessions` — `user_sessions.status = 'active'` with no
tenant filter, `collections_today_tzs`, `pending_payouts`/
`pending_payouts_amount_tzs`, `failed_webhooks` — the honest definition
given today's schema is `signature_verified = false AND processed = true`,
an attempted-and-rejected callback, not "not yet verifiable"). The 9th,
**`reconciliation_exceptions`, has no backing table anywhere in this
codebase** (confirmed: the string only exists as an allow-listed
`resource` path param in the legacy stub) — it is reported via
`MetricValue.not_configured()`, not a fabricated 0, because 0 would
falsely imply "checked, found none" rather than the truth "not tracked
yet". `SuperAdminSummaryCards` (`apps/web/components/super-admin/`)
renders that field's real `status` straight through `DashboardMetricCard`,
which already understands `MetricStatus` — no special-casing needed on
the frontend.

The two trend charts live behind a `SegmentedTabs` switcher
(`PlatformTrendsPanel`) exactly like the tenant dashboard's
Collections/Sessions tabs — `CollectionsTrendChart` gained an optional
`path` prop (default: the tenant-scoped endpoint) so the exact same chart
renders the platform-wide series without duplicating the component.


## Client Signup, Business Onboarding & Super Admin Approval

`POST /api/v1/onboarding/register` is the single unauthenticated endpoint
behind `/get-started` — a single-page signup collecting the account
owner, business details, location, and (optional) authorized contact in
one submission. The frontend never creates tenant/profile/wallet state
itself; `OnboardingService.register()` (`apps/api/app/services/onboarding.py`)
orchestrates everything server-side:

1. Validate input (Pydantic + `normalize_tz_phone` + email-uniqueness check).
2. Create the Supabase Auth user via the Admin API
   (`app/core/supabase_admin.py`, service-role key) — `email_confirm=false`.
   This runs **before** any local DB write, specifically so a later
   failure can be compensated by deleting the just-created auth user
   rather than leaving an orphaned account.
3. The `handle_new_auth_user` trigger (see `rls-policies.md`) has already
   inserted a bare `profiles` row (`tenant_id=NULL`, `status='invited'`)
   the instant the auth user was created — `_create_local_records` claims
   that same row (sets `tenant_id`, `first_name`/`last_name`, `phone`,
   `status='active'`) rather than inserting a second one.
4. In one transaction: create `tenants` (`status=PENDING_VERIFICATION`),
   assign the `TENANT_OWNER` role, create `tenant_verifications`,
   `tenant_wallets` (via the existing `WalletService.get_or_create_wallet`
   — not duplicated), `tenant_settings`, and `tenant_feature_flags`
   (`collection_enabled`/`payout_enabled`/`api_enabled` all `false`).
   Commit. If anything in this step fails, roll back and delete the auth
   user.
5. Best-effort, outside that transaction: generate a real Supabase
   `signup` action link (`SupabaseAdminClient.generate_link` — never an
   invented token) and send it via Resend
   (`app/integrations/resend/service.py`), plus a Super Admin review
   notification to `SUPER_ADMIN_REVIEW_EMAIL`. Every send attempt is
   recorded in `email_events`, success or failure — a Resend outage never
   unwinds an already-committed account.

**Tenant status is the real access gate**, not a frontend redirect alone:
`app.core.context.get_tenant_context` (the dependency underlying
`require_tenant_role` and every tenant-scoped router) rejects any request
whose `tenants.status != ACTIVE` with 403, regardless of what the
frontend does. `apps/web/lib/auth.ts`'s `requireActiveTenantUser()` /
`requireSuperAdmin()` mirror this for UX (routing to the right
`/account/*` page) but are not themselves the authorization boundary.

**Super Admin review** (`/super-admin/tenants`, `/super-admin/tenants/{id}`)
is powered by `app/services/admin_tenants.py` /
`app/api/v1/admin_tenants.py` (`POST /api/v1/admin/tenants/{id}/approve|
reject|request-more-information|suspend|reactivate`, SUPER_ADMIN only).
Approval sets `tenants.status=ACTIVE` only — it deliberately never
touches `tenant_feature_flags.collection_enabled`/`payout_enabled`.
Business approval and financial access are two independent Super Admin
decisions: `POST /api/v1/admin/tenants/{id}/collection` and `/payout`
(`AdminTenantService.set_collection_enabled`/`set_payout_enabled`), each
its own audit action (`TENANT_COLLECTION_ENABLED`/`_DISABLED`,
`TENANT_PAYOUT_ENABLED`/`_DISABLED`) and never touching a wallet balance
or ledger entry. Infinity Billing still centrally manages Collections and
Payouts once enabled — tenants are never asked for payment-provider
credentials — but "approved" and "financially live" are not the same
switch. Every transition (approval included) writes an `audit_logs`
entry and a best-effort Resend notification.

Tables added: `tenant_settings`, `tenant_feature_flags`,
`tenant_verifications`, `email_events` (migration
`11075bc476b4_onboarding_and_verification`) — RLS-enabled, read-only to
tenant clients (`tenant_id = current_tenant_id() OR is_super_admin()`),
writable only by the trusted backend, matching `tenant_wallets`/
`audit_logs`'s existing pattern.

### Assigning the First Real Super Admin

There is no seeded Super Admin account and no self-service or API path to
become one — by design. To grant the role:

1. Have the person sign in once (or be invited) through the real
   Supabase Auth project, so their `profiles` row exists (the
   `handle_new_auth_user` trigger creates it automatically).
2. Run, against the same database the API uses:
   ```
   cd apps/api
   python -m scripts.assign_super_admin owner@yourcompany.com
   ```
   This sets `profiles.tenant_id = NULL` and inserts the matching
   `profile_roles` row (`role = SUPER_ADMIN`, `tenant_id = NULL`) for
   that account. It never creates an account, sets a password, or prints
   one — it only grants a role to an account that already exists.

Every subsequent Super Admin can be granted the same way, or invited by
an existing Super Admin once a staff-invitation UI exists for platform
accounts (not built yet — out of scope here).
