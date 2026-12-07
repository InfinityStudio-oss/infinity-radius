# Platform subscriptions

What a business pays Infinity Billing to use the software. This is separate
from everything a tenant collects from its own customers: it never touches
tenant Collections, the Wallet, Gateway Transactions, tenant BYO gateways or
settlements.

## Plans

Plans live in `platform_subscription_plans`, seeded by migration
`d5e7f9a1b3c6`. The server is the only source of prices.

| Code       | Label     | Months | Price (TZS) | Normal  | Saving | ≈ per month | Badge      |
|------------|-----------|--------|-------------|---------|--------|-------------|------------|
| MONTHLY    | 1 Month   | 1      | 15,000      | 15,000  | 0      | 15,000      | Flexible   |
| QUARTERLY  | 3 Months  | 3      | 42,000      | 45,000  | 3,000  | 14,000      |            |
| SEMIANNUAL | 6 Months  | 6      | 81,000      | 90,000  | 9,000  | 13,500      |            |
| ANNUAL     | 12 Months | 12     | 150,000     | 180,000 | 30,000 | 12,500      | Best Value |

"Normal", "saving" and "≈ per month" are computed from the MONTHLY price, so
they can never disagree with it. Tenants cannot change plans. A Super Admin
can change the label, price, order and enabled state
(`PUT /api/v1/super-admin/platform-subscriptions/plans/{code}`, audited).

## Lifecycle

Statuses: `TRIAL`, `TRIAL_EXPIRED`, `PAYMENT_PENDING`, `ACTIVE`, `EXPIRING`,
`EXPIRED`, `SUSPENDED`.

A status is evaluated from the stored timestamps on every request
(`evaluate()` in `app/services/platform_subscriptions.py`). The scheduler
persists transitions and sends reminders, but access never depends on the
scheduler having run.

- **Trial.** Seven days (`PLATFORM_SUBSCRIPTION_TRIAL_DAYS`), starting when a
  Platform Admin approves the business. It starts once: an approval retry,
  or a re-approval after "more information required", never restarts it.
  Times are stored in UTC and shown in Africa/Dar_es_Salaam.
- **TRIAL_EXPIRED / EXPIRED** block access. No data is deleted.
- **PAYMENT_PENDING** applies when access has lapsed and an STK payment is
  in flight. It stays blocked until the payment completes.
- **EXPIRING** means paid coverage ends within 7 days. Access is still
  allowed.
- **SUSPENDED** comes from the existing admin tenant suspension. A payment
  never lifts it.
- There is no grace period.

### Activation (exactly once)

A payment is applied only when its transaction reaches `COMPLETED`.
`platform_subscription_payments.applied_at` is the exactly-once marker, set
under a row lock. The coverage start is:

- **paid during the trial** → from `trial_ends_at` (the tenant keeps the trial days);
- **active paid coverage** → from the current `current_period_end`;
- **lapsed** → from the time of payment.

Coverage is added in calendar months in Dar es Salaam local time, and is safe
at month end (31 Jan + 1 month = 28/29 Feb).

## Access control

`get_tenant_context`, the dependency every tenant route already uses, calls
`enforce_platform_subscription`. A blocked tenant gets
`402 platform_subscription_required`. Allowed through regardless:

- `/tenants/me` and `/auth/*` (profile, session refresh, logout);
- `/platform-subscription/*` (status, plans, pay, poll, history);
- the Selcom webhook and internal routes (they use no tenant context);
- Super Admin.

The web app redirects a blocked tenant to `/account/subscription`, a
full-page paywall. Any 402 from the API does the same. This frontend gating
is UX only: the backend guard is the control.

Not blocked on expiry, by design: the captive portal for the tenant's own end
customers, RADIUS, and automated customer SMS. Cutting off a tenant's paying
customers is a separate business decision.

## Payment

The flow uses the platform-managed Selcom integration (`SelcomPaymentFlow`),
not a new integration and never a tenant BYO gateway.

1. `POST /api/v1/platform-subscription/payments` with `{plan_code, phone}`.
   The schema forbids any other field, so the client cannot send an amount.
   Only management roles may pay, limited to 10 attempts per tenant per hour.
2. The server reads the price, normalizes the phone to `255XXXXXXXXX`, locks
   the subscription row, and creates a `transactions` row with
   `transaction_type = PLATFORM_SUBSCRIPTION` (reference prefix `pls-`), plus
   a payment row holding a snapshot of the plan. Then it sends the STK push.
3. A double click or refresh within 10 minutes returns the same pending
   payment. A different plan gets a 409 response.
4. Completion arrives by webhook (a signal only) or reconciliation, and is
   always confirmed with a signed Selcom order-status query and an exact
   amount match. A webhook replay or a repeated reconcile is a no-op once
   the payment is terminal.
5. The browser polls `GET /payments/{id}`, which runs a throttled
   reconcile on the server.

### Isolation from tenant money

A global ORM filter (`app/db/platform_billing_scope.py`) removes every
`PLATFORM_SUBSCRIPTION` transaction from every ORM query unless the query
explicitly opts in (`with_platform_billing(...)`). This covers Collections,
Gateway Transactions, the Wallet, reports, dashboards, search and exports. No
wallet entry or deduction is ever made.

## Notifications

| Event                            | In-app | Email | SMS |
|----------------------------------|--------|-------|-----|
| Trial started (approval welcome) | –      | –     | ✓   |
| Trial ending: 3, 1, 0 days       | ✓      | ✓     | 3, 0 days |
| Trial expired                    | ✓      | ✓     | –   |
| Payment success                  | ✓      | ✓     | ✓   |
| Renewal due: 7, 3, 1, 0 days     | ✓      | ✓     | 3, 0 days |
| Subscription expired             | ✓      | ✓     | –   |

SMS go through the platform SMS outbox (SwalaSMS) in English or Swahili.
Every notice has a unique dedupe key, so a scheduler retry never sends a
second message. `PLATFORM_SUBSCRIPTION_REMINDER_CHANNELS` (default
`in_app,email,sms`) can switch a channel off.

## Scheduler

Celery Beat runs `infinity_radius.platform_subscriptions_tick` every 5
minutes. The worker holds no credentials: it calls the web service's
HMAC-signed `POST /internal/platform-subscriptions/tick`. The tick persists
status transitions (audited), queues reminders and delivers pending email
notices. Running it again is safe.

## Platform Admin

Super Admin → Tenant Plans:

- **Overview:** revenue today and this month, active paid, in trial, expired,
  suspended, full-access (exempt) tenants, renewals this month, and the
  enforcement state.
- **Tenant list:** status, trial end, plan, coverage end, last payment and
  amount, with a status filter and search.
- **Extend:** 1–366 days, reason required, audited.
- **Start trial:** moves a full-access (legacy) tenant onto billing. Reason
  required, audited.
- **Plans:** edit the label and price, enable or disable, and reorder.

## Migration and backfill

Migration `d5e7f9a1b3c6` (revises `c4d8e2f6a1b9`) is additive. It creates
four tables with RLS on and no policies, so they are platform-only, and seeds
the four plans.

**Backfill, the only change to existing data:**

```sql
INSERT INTO public.platform_subscriptions
    (tenant_id, status, access_exempt, exempt_reason)
SELECT t.id, 'ACTIVE', true, 'existing_tenant_backfill'
FROM public.tenants t
WHERE t.status IN ('ACTIVE', 'SUSPENDED')
ON CONFLICT (tenant_id) DO NOTHING;
```

- Every already-approved tenant is marked **exempt** (full access). No trial
  is applied retroactively, and turning enforcement on cannot lock any of
  them out.
- Tenants still pending review get no row. Their trial, or an exempt row
  while billing is off, is created when they are approved.
- A tenant with no row at all is allowed, never blocked.
- A Platform Admin moves an exempt tenant onto billing explicitly with
  "Start trial", which is audited.
- Downgrade drops the four tables. No other table is modified.

## Rollout

Flags (Railway, web and worker):

| Variable                                  | Default           | Meaning |
|-------------------------------------------|-------------------|---------|
| `PLATFORM_SUBSCRIPTIONS_ENABLED`          | `false`           | Global enforcement and trials for new approvals |
| `PLATFORM_SUBSCRIPTIONS_PILOT_TENANT_IDS` | empty             | Comma-separated tenant UUIDs with billing on while the global flag is off |
| `PLATFORM_SUBSCRIPTION_TRIAL_DAYS`        | `7`               | Trial length |
| `PLATFORM_SUBSCRIPTION_REMINDER_CHANNELS` | `in_app,email,sms`| Reminder channels |

Sequence:

1. Deploy with `PLATFORM_SUBSCRIPTIONS_ENABLED=false`. Behaviour is
   unchanged.
2. Run the production migration:
   `env -u DATABASE_URL ALLOW_PRODUCTION_MIGRATIONS=true .venv/Scripts/python.exe -m alembic upgrade head`
3. Verify that the exempt row count equals the count of ACTIVE plus
   SUSPENDED tenants, and that the plans read 15,000, 42,000, 81,000 and
   150,000.
4. Controlled trial: create and approve a test business, then add its
   tenant id to `PLATFORM_SUBSCRIPTIONS_PILOT_TENANT_IDS`. To pilot an
   existing test tenant, use "Start trial" instead. Confirm the trial, the
   banner and the welcome SMS.
5. Controlled STK payment: as that tenant, pay the MONTHLY plan (TZS 15,000)
   from a real phone. Confirm the following:
   - the STK prompt arrives;
   - the status becomes ACTIVE, and the end date is trial end + 1 month;
   - the payment history shows the Selcom reference;
   - the success SMS and email arrive;
   - the payment is absent from the tenant's Collections, Wallet and Gateway
     Transactions;
   - the Super Admin revenue includes it.

   Then replay the webhook and confirm that nothing changes.
6. Only then set `PLATFORM_SUBSCRIPTIONS_ENABLED=true`.

Kill switch: setting `PLATFORM_SUBSCRIPTIONS_ENABLED=false` and clearing the
pilot list lifts all enforcement immediately. No data changes.
