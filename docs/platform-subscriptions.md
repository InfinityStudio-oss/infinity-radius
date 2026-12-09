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
they can never disagree with it, unless a plan sets an explicit normal price.
Tenants cannot change plans. Plan management is described under Platform
Admin below.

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

All admin APIs live under `/api/v1/super-admin/platform-subscriptions` and
are checked against explicit platform permissions (see Permissions). The UI
only hides what the signed-in user cannot do; the API enforces it.

### Pages

- **Subscriptions** (`/super-admin/subscriptions`): real metrics (revenue
  today and this month, active paid, trial, expired, expiring soon, suspended,
  full access, renewals and new paid tenants this month, pending payments and
  payments needing review) and every tenant with owner, phone, status, plan,
  billing period, amount paid, start, end, last payment, payment status and
  days remaining. Filter by status and plan; search by tenant, owner or
  phone. "Manage" opens the tenant page.
- **Subscription Payments** (`/super-admin/subscriptions/payments`): every
  platform payment attempt with plan, duration, amount, provider and internal
  references, status and the date it activated until. Filters: today, 7 days,
  30 days, this month, custom range, plan, status, tenant, provider; search
  by tenant, owner, phone, transaction or provider reference. The detail
  view shows the masked phone, plan version, provider status and the
  subscription end before and after. Pending and review payments can be
  re-checked **with the provider**; an admin can never mark a payment
  completed. CSV export masks phones, neutralises spreadsheet formulas, has
  no credentials or raw provider payloads, and is audited.
- **Subscription Plans** (`/super-admin/subscriptions/plans`): public plans
  and per-tenant custom plans (see Plans and versions).
- **Reports → Subscription Revenue**
  (`/super-admin/reports/subscription-revenue`): gross revenue, payment
  count, new paid tenants, renewals, revenue by plan and by month, and the
  average paid duration. Completed, applied payments only.
- **Tenant page → Platform subscription**: status, plan, activation source,
  trial and paid dates, last payment, total payments, days remaining, any
  scheduled plan change, the tenant's payments and the admin change history.
- **Command Center**: a summary panel with the same real metrics.

None of these include tenant customer collections.

### Tenant overrides

Every override needs a reason (at least 5 characters) and `confirm: true`.
The UI always shows a confirmation dialog. Overrides never create payment or
transaction rows: they are written to `platform_subscription_adjustments`
(old and new plan, old and new expiry, source, reason, admin, request id,
client IP) and to the audit log.

| Action | Permission | Notes |
| --- | --- | --- |
| Change plan: schedule | `platform_subscriptions.manage` | Applied by the scheduler when due; a payment before then supersedes it. Can be cancelled. |
| Change plan: now / correction | `manage` | Expiry: keep, recalculate from duration, or custom. Correction may be backdated. |
| Extend | `manage` | +7 days, +1 month, +3 months, or until a date. |
| Set expiry | `manage` | |
| Start trial | `manage` | Moves a full-access (legacy) tenant onto billing. |
| Activate without payment | `platform_subscriptions.override` | Category: promotion, support correction, complimentary, test. Source ADMIN_OVERRIDE or PROMOTION. |
| Custom plan | `override` | Visible and buyable only by that tenant; the internal note is never shown to it. |

Any change that **shortens** paid time is refused with 409
`shortens_paid_time` unless the request acknowledges it, and acknowledging
needs `platform_subscriptions.override`.

The subscription's `activation_source` records how the current access came
about: `PAYMENT`, `ADMIN_OVERRIDE`, `PROMOTION`, `TRIAL` or `LEGACY`.
"Active paid" counts only `PAYMENT`.

Suspension stays a separate tenant action (now behind a confirmation dialog).
Suspend and Reactivate both record the admin's reason in the audit log
(`TENANT_SUSPENDED` / `TENANT_REACTIVATED` metadata); the reactivation email
never includes it.
A payment or an override never lifts it.

The tenant gets an in-app notification for every tenant-visible change,
without the admin's reason. Email and SMS are opt-in per action:
"Infinity Billing: Your subscription has been updated to {plan}. It is
active until {expiry}." / "Infinity Billing: Usajili wako umebadilishwa kuwa
{plan}. Unatumika hadi {expiry}." Plan catalogue edits send nothing.

### Plans and versions

- Editable: display name, offer price, normal price, promotion label, sort
  order, active. **Duration and code cannot change**: a different duration is
  a new plan.
- A change to name or prices creates a new row in
  `platform_subscription_plan_versions` and needs a reason. Each payment
  stores the `plan_id` and `plan_version_id` it was bought at, so price
  changes apply to future purchases only.
- Deactivate: no new purchases; tenants already on the plan keep their paid
  time. Archive instead of delete; archived plans cannot be bought or edited.
- Custom plans belong to one tenant and need `platform_subscriptions.override`
  to edit.

### Permissions

Seeded by migration `e2a4c6e8f0b1` and granted to `SUPER_ADMIN`:

- `platform_subscriptions.view`, `platform_subscriptions.manage`,
  `platform_subscriptions.override`
- `platform_plans.view`, `platform_plans.manage`
- `platform_subscription_payments.view`

A narrower platform role can be given a subset through `role_permissions`.
Tenant users never have them.

### Immutability (database-enforced)

Triggers added by `e2a4c6e8f0b1`:

- A payment's amount, currency, plan snapshot, tenant and transaction cannot change, and
  an applied activation cannot be undone.
- A plan's code, duration and tenant cannot change. Plans with payments
  cannot be deleted (foreign key).
- Plan versions cannot change, except closing `effective_to` once.
- Adjustments cannot be updated (they are removed only with their tenant).
- `audit_logs` is append-only: no delete, no content update (only
  `tenant_id`/`actor_id` may become NULL when a referenced row is removed).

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

### Migration `e2a4c6e8f0b1` (admin controls)

Revises `d5e7f9a1b3c6`. Additive:

- plans: `normal_price_tzs`, `archived_at`, `tenant_id` (custom),
  `internal_note`, `current_version`, `created_by`;
- new `platform_subscription_plan_versions` (version 1 backfilled for every
  plan) and `platform_subscription_adjustments`, both with RLS on;
- payments: `plan_id`, `plan_version_id`, `previous_period_end`
  (plan and version backfilled where they match; `previous_period_end` is
  set for new payments only, so older payments show no "before" date);
- subscriptions: `activation_source` (backfilled `LEGACY`, `PAYMENT` or
  `TRIAL`), `scheduled_plan_code`, `scheduled_plan_effective_at`;
- the immutability triggers above, and the six permissions.

It is applied to production manually, like every migration:
`env -u DATABASE_URL ALLOW_PRODUCTION_MIGRATIONS=true .venv/Scripts/python.exe -m alembic upgrade head`.
Deploy the API only after it has run.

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
