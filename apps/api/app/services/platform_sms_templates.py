"""The platform's own SMS events and their built-in EN/SW templates.

Same rules as tenant templates (app/services/sms_templates.py, whose safe
renderer and validator are reused): plain text with `{placeholder}` slots
from a fixed per-event allow-list, no expressions, no format specs.

What these messages never contain: passwords, login links or tokens,
OTP codes, NIDA/TIN/licence numbers, payout destination numbers, provider
credentials or raw provider errors. The admin alerts only point to the
authenticated Platform Admin console — there is no "reply YES to approve"
and no link that acts on anything.
"""

from app.services.sms_templates import SmsEvent

TENANT_SIGNUP_ADMIN_ALERT = "tenant_signup_admin_alert"
TENANT_APPROVED_WELCOME = "tenant_approved_welcome"
WITHDRAWAL_APPROVAL_ADMIN_ALERT = "withdrawal_approval_admin_alert"
WITHDRAWAL_APPROVED = "withdrawal_approved"
WITHDRAWAL_COMPLETED = "withdrawal_completed"
WITHDRAWAL_REJECTED = "withdrawal_rejected"
WITHDRAWAL_FAILED = "withdrawal_failed"
SUBSCRIPTION_TRIAL_STARTED = "subscription_trial_started"
SUBSCRIPTION_TRIAL_REMINDER = "subscription_trial_reminder"
SUBSCRIPTION_PAYMENT_RECEIVED = "subscription_payment_received"
SUBSCRIPTION_EXPIRY_REMINDER = "subscription_expiry_reminder"
# Sent only when a Platform Admin changes a tenant's subscription and opts
# to notify by SMS; never for plan metadata (price/label) changes.
SUBSCRIPTION_UPDATED = "subscription_updated"

ADMIN = "platform_admin"
TENANT = "tenant"

PLATFORM_EVENTS: dict[str, SmsEvent] = {
    e.code: e
    for e in (
        SmsEvent(
            TENANT_SIGNUP_ADMIN_ALERT,
            ("business_name", "contact_name"),
            "automatic",
            ADMIN,
            "Infinity Billing: New client signup requires approval. "
            "Business: {business_name}. Contact: {contact_name}. Review it in Platform Admin.",
            "Infinity Billing: Usajili mpya wa mteja unasubiri kuidhinishwa. "
            "Biashara: {business_name}. Mawasiliano: {contact_name}. Kagua kwenye Platform Admin.",
        ),
        SmsEvent(
            WITHDRAWAL_APPROVAL_ADMIN_ALERT,
            ("business_name", "amount", "reference"),
            "automatic",
            ADMIN,
            "Infinity Billing: Withdrawal approval required. {business_name} requested "
            "TZS {amount}. Ref: {reference}. Review in Platform Admin.",
            "Infinity Billing: Utoaji wa fedha unasubiri idhini. {business_name} ameomba "
            "TZS {amount}. Kumbukumbu: {reference}. Kagua kwenye Platform Admin.",
        ),
        SmsEvent(
            TENANT_APPROVED_WELCOME,
            ("name", "business_name", "login_url", "support_phone"),
            "automatic",
            TENANT,
            "Welcome to Infinity Billing, {name}. Your account for {business_name} has been "
            "approved. You can now sign in at {login_url}.",
            "Karibu Infinity Billing, {name}. Akaunti ya {business_name} imeidhinishwa. "
            "Sasa unaweza kuingia kupitia {login_url}.",
        ),
        SmsEvent(
            # APPROVED means "approved, about to be submitted" — never "sent".
            WITHDRAWAL_APPROVED,
            ("name", "business_name", "amount", "reference"),
            "automatic",
            TENANT,
            "Infinity Billing: Your withdrawal request of TZS {amount} has been approved "
            "and is being processed. Ref: {reference}.",
            "Infinity Billing: Ombi lako la kutoa TZS {amount} limeidhinishwa na linafanyiwa "
            "kazi. Kumbukumbu: {reference}.",
        ),
        SmsEvent(
            # Only on the provider-authoritative SUCCESS transition.
            WITHDRAWAL_COMPLETED,
            ("name", "business_name", "amount", "reference"),
            "automatic",
            TENANT,
            "Infinity Billing: Your withdrawal of TZS {amount} has been completed "
            "successfully. Ref: {reference}.",
            "Infinity Billing: Utoaji wako wa TZS {amount} umekamilika kwa mafanikio. "
            "Kumbukumbu: {reference}.",
        ),
        SmsEvent(
            WITHDRAWAL_REJECTED,
            ("name", "business_name", "amount", "reference"),
            "automatic",
            TENANT,
            "Infinity Billing: Your withdrawal request of TZS {amount} was not approved. "
            "Ref: {reference}. Please check your dashboard for details.",
            "Infinity Billing: Ombi lako la kutoa TZS {amount} halijaidhinishwa. "
            "Kumbukumbu: {reference}. Tafadhali angalia dashibodi kwa maelezo.",
        ),
        SmsEvent(
            # Payout failure: safe wording only, never the provider's error.
            WITHDRAWAL_FAILED,
            ("name", "business_name", "amount", "reference"),
            "automatic",
            TENANT,
            "Infinity Billing: Your withdrawal of TZS {amount} could not be completed. "
            "Ref: {reference}. Please check your dashboard for details.",
            "Infinity Billing: Utoaji wako wa TZS {amount} haukuweza kukamilika. "
            "Kumbukumbu: {reference}. Tafadhali angalia dashibodi kwa maelezo.",
        ),
        SmsEvent(
            # Replaces the plain welcome when approval starts a free trial.
            SUBSCRIPTION_TRIAL_STARTED,
            ("name", "business_name", "trial_end", "login_url"),
            "automatic",
            TENANT,
            "Welcome to Infinity Billing. Your 7-day free trial is now active and expires on "
            "{trial_end}. Sign in at {login_url}.",
            "Karibu Infinity Billing. Jaribio lako la bure la siku 7 limeanza na litaisha "
            "tarehe {trial_end}. Ingia kupitia {login_url}.",
        ),
        SmsEvent(
            SUBSCRIPTION_TRIAL_REMINDER,
            ("name", "business_name", "trial_end"),
            "automatic",
            TENANT,
            "Infinity Billing: Your free trial ends on {trial_end}. Choose a subscription to "
            "continue using Infinity Billing.",
            "Infinity Billing: Jaribio lako la bure linaisha tarehe {trial_end}. Chagua usajili "
            "ili kuendelea kutumia Infinity Billing.",
        ),
        SmsEvent(
            SUBSCRIPTION_PAYMENT_RECEIVED,
            ("name", "business_name", "amount", "plan", "expiry"),
            "automatic",
            TENANT,
            "Infinity Billing: Payment of TZS {amount} received. Your {plan} subscription is "
            "active until {expiry}.",
            "Infinity Billing: Malipo ya TZS {amount} yamepokelewa. Usajili wako wa {plan} "
            "unatumika hadi {expiry}.",
        ),
        SmsEvent(
            SUBSCRIPTION_EXPIRY_REMINDER,
            ("name", "business_name", "expiry"),
            "automatic",
            TENANT,
            "Infinity Billing: Your subscription expires on {expiry}. Renew now to avoid "
            "service interruption.",
            "Infinity Billing: Usajili wako unaisha tarehe {expiry}. Lipia mapema ili kuepuka "
            "kusimamishwa kwa huduma.",
        ),
        SmsEvent(
            SUBSCRIPTION_UPDATED,
            ("name", "business_name", "plan", "expiry"),
            "automatic",
            TENANT,
            "Infinity Billing: Your subscription has been updated to {plan}. It is active "
            "until {expiry}.",
            "Infinity Billing: Usajili wako umebadilishwa kuwa {plan}. Unatumika hadi {expiry}.",
        ),
    )
}

ADMIN_EVENTS = tuple(c for c, e in PLATFORM_EVENTS.items() if e.recipient == ADMIN)
TENANT_EVENTS = tuple(c for c, e in PLATFORM_EVENTS.items() if e.recipient == TENANT)


# Platform defaults, used until a Super Admin changes them. Nothing at all
# is sent while Platform SMS Alerts (the master switch) is off — the default.
EVENT_DEFAULTS: dict[str, bool] = {code: True for code in PLATFORM_EVENTS}

SAMPLE_VALUES = {
    "name": "Asha",
    "business_name": "Mwanga WiFi",
    "contact_name": "Asha Mwanga",
    "amount": "250,000",
    "reference": "WD-1A2B3C4D",
    "login_url": "www.infinitybilling.co.tz",
    "support_phone": "+255 7** *** 101",
    "trial_end": "15 Dec 2026",
    "expiry": "15 Jan 2027",
    "plan": "1 Month",
}


def platform_default_template(event: str, language: str) -> str:
    spec = PLATFORM_EVENTS[event]
    return spec.sw if language == "sw" else spec.en
