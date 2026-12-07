# Platform SMS notifications

Infinity Billing's **own** SwalaSMS account sends operational SMS. This is
separate from tenant SMS, which always goes through the tenant's own
provider account.

| Event | Recipient | Trigger (single source) |
| --- | --- | --- |
| `tenant_signup_admin_alert` | chosen Platform Admins | `OnboardingService._create_local_records` (new tenant enters `PENDING_VERIFICATION`) |
| `tenant_approved_welcome` | tenant owner | `AdminTenantService.approve`, only on a transition **into** approved |
| `withdrawal_approval_admin_alert` | chosen Platform Admins | `PayoutService._transition` → `PENDING_APPROVAL` |
| `withdrawal_approved` | requester | `_transition` → `APPROVED` ("approved and is being processed", never "sent") |
| `withdrawal_completed` | requester | `_transition` → `SUCCESS` (provider-authoritative only) |
| `withdrawal_rejected` | requester | `_transition` → `REJECTED` (reason is never sent) |
| `withdrawal_failed` | requester | `_transition` → `FAILED` (safe wording, no provider error) |

Email and in-app notifications are unchanged; SMS is an independent extra channel.

## How it works

1. The workflow calls `emit_*()` (in `app/services/platform_sms.py`) **inside
   its own transaction**. It writes one `platform_sms_notifications` row per
   recipient, inside a savepoint, with a UNIQUE `dedupe_key`
   (for example `withdrawal_approval_admin_alert:<withdrawal>:pending_approval:<profile>`).
   Any error is logged and swallowed: SMS can never fail or roll back a
   sign-up, approval, withdrawal or ledger change.
2. After the **outermost** commit, the id is handed to Celery
   (`infinity_radius.deliver_platform_sms`). Beat runs
   `infinity_radius.sweep_platform_sms` every 60 s for due retries and lost
   hand-offs.
3. The worker asks web (`POST /api/v1/internal/platform-sms/deliver`, signed
   with HMAC) to send. Only web can open the sealed credentials. The row is locked
   (`SKIP LOCKED`), so anything already past `queued` is never sent again.
4. Retries apply to transient failures only (timeout, connection error,
   5xx/503, 429): up to 4 attempts at 1 / 4 / 15 min, all with the **same**
   `Idempotency-Key` (`ibp-<id>-<resend_count>`). SwalaSMS answers a repeated
   key with the first message and sends nothing new. Permanent failures
   (bad key, sender, recipient, insufficient balance, policy) are recorded
   and never retried automatically.
5. Delivery reports: `POST /api/v1/webhooks/sms/platform/swalasms`, HMAC-SHA256 (hex) of the raw
   body in `X-SwalaSMS-Signature` under the platform webhook secret. Unsigned
   or forged requests get 401. Status updates are idempotent and never move
   backwards.

Nothing is sent unless **all** of these hold: `SMS_ENABLED=true`, the
"Enable Platform SMS Alerts" master switch, the event switch, and a sender
that passed an explicit test SMS (`active`). Otherwise the row is recorded
as `not_sent` with a code (`sender_not_ready`, `sender_id_missing`,
`event_disabled`, `recipient_phone_invalid`, `recipient_not_authorized`,
`platform_rate_limited`, …). The system never falls back to another
sender ID.

## Security

- Credentials: one Fernet blob under `PAYMENT_CREDENTIALS_ENCRYPTION_KEY`,
  bound to the settings row and `sms-platform:swalasms`. Write-only, and
  shown as masked hints.
- Recipients: only `SUPER_ADMIN` profiles with a valid Tanzanian number,
  checked when settings are saved **and again at send time**. A Super Admin
  can set only their own number. Numbers are shown masked (`+255 7** *** 101`).
- Tenant notices go only to a profile of that tenant.
- No message body and no full phone number is stored. Audit entries
  (`platform_sms.*`) carry the event, status and error code only.
- Templates are plain `{placeholder}` text from a per-event allow-list. They never
  contain passwords, OTPs, KYC data, payout numbers, links that act on
  anything, or "reply to approve". Approval happens only after signing in.
- Limits: `PLATFORM_SMS_HOURLY_LIMIT` (120), `PLATFORM_SMS_SIGNUP_ALERTS_PER_HOUR`
  (30), `PLATFORM_SMS_MAX_RESENDS` (3 per notification), plus Redis limits
  on test sends and manual retries.

## Configuration (Super Admin → Operations → Platform SMS Alerts)

1. Set your own alert number.
2. Enter SwalaSMS **API key** (`swl_live_…`), **Sender ID** (approved on the
   account), and optionally the **webhook signing secret**. Then **Save and verify**.
3. In the SwalaSMS dashboard, add the shown webhook URL to that API key.
4. **Send test SMS to me** activates the sender.
5. Choose recipients per admin event, toggle events, and switch the master on.

Optional env: `PLATFORM_SUPPORT_PHONE` (for the `{support_phone}` placeholder).

## Deployment

- Migration `c4d8e2f6a1b9` (additive: `profiles.preferred_language`, two new
  platform tables with RLS on). Apply to production **before** deploying the code.
- The worker and beat need no new secrets. Web must have
  `INTERNAL_WEB_BASE_URL` / `INTERNAL_WORKER_WEB_HMAC_KEY` set for the worker
  to deliver (already used by reconciliation).

## Live controlled test plan (manual; never automated)

1. **Sign-up alert.** Submit one controlled test sign-up. Expect exactly one
   SMS to each chosen admin and one `tenant_signup_admin_alert` row (`sent` →
   `delivered`).
2. **Welcome.** Approve that test tenant. Expect exactly one welcome SMS to
   the test owner's number. Approving again sends nothing.
3. **Withdrawal alert.** Request a small controlled withdrawal above the
   approval threshold and confirm 2FA. Expect exactly one approval-required SMS
   to the chosen approver(s). **Do not approve it.** Cancel it from the tenant
   side afterwards; no real payout is made.
