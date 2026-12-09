# ruff: noqa: E501
"""Platform subscription emails (trial reminders, expiry, payment receipt).

Bilingual by the recipient's preferred language. Never contains a password,
OTP, provider credential or full phone number. Every link only opens the
authenticated subscription page.
"""

import html

from app.integrations.resend.templates.base import render_button, render_email

_SUBJECTS = {
    "trial_reminder": (
        "Your Infinity Billing free trial ends on {date}",
        "Jaribio lako la bure la Infinity Billing linaisha tarehe {date}",
    ),
    "trial_expired": (
        "Your Infinity Billing free trial has ended",
        "Jaribio lako la bure la Infinity Billing limeisha",
    ),
    "renewal_reminder": (
        "Your Infinity Billing subscription expires on {date}",
        "Usajili wako wa Infinity Billing unaisha tarehe {date}",
    ),
    "subscription_expired": (
        "Your Infinity Billing subscription has expired",
        "Usajili wako wa Infinity Billing umeisha",
    ),
    "payment_success": (
        "Payment received: Infinity Billing subscription",
        "Malipo yamepokelewa: usajili wa Infinity Billing",
    ),
    "subscription_updated": (
        "Your Infinity Billing subscription has been updated",
        "Usajili wako wa Infinity Billing umebadilishwa",
    ),
}

_BODIES = {
    "trial_reminder": (
        "Your 7-day free trial for <strong>{business}</strong> ends on <strong>{date}</strong>. Choose a subscription to keep using Infinity Billing without interruption.",
        "Jaribio lako la bure la siku 7 kwa <strong>{business}</strong> linaisha tarehe <strong>{date}</strong>. Chagua usajili ili kuendelea kutumia Infinity Billing bila kukatizwa.",
    ),
    "trial_expired": (
        "Your free trial for <strong>{business}</strong> has ended. Your data is safe. Choose a subscription to continue using Infinity Billing.",
        "Jaribio lako la bure kwa <strong>{business}</strong> limeisha. Taarifa zako ziko salama. Chagua usajili ili kuendelea kutumia Infinity Billing.",
    ),
    "renewal_reminder": (
        "Your Infinity Billing subscription for <strong>{business}</strong> expires on <strong>{date}</strong>. Renew now to avoid service interruption.",
        "Usajili wako wa Infinity Billing kwa <strong>{business}</strong> unaisha tarehe <strong>{date}</strong>. Lipia mapema ili kuepuka kusimamishwa kwa huduma.",
    ),
    "subscription_expired": (
        "Your Infinity Billing subscription for <strong>{business}</strong> has expired. Your data is safe. Renew to continue.",
        "Usajili wako wa Infinity Billing kwa <strong>{business}</strong> umeisha. Taarifa zako ziko salama. Lipia ili kuendelea.",
    ),
    "payment_success": (
        "Payment of <strong>TZS {amount}</strong> received. Your <strong>{plan}</strong> subscription for <strong>{business}</strong> is active until <strong>{date}</strong>.<br/>Reference: {reference}",
        "Malipo ya <strong>TZS {amount}</strong> yamepokelewa. Usajili wako wa <strong>{plan}</strong> kwa <strong>{business}</strong> unatumika hadi <strong>{date}</strong>.<br/>Kumbukumbu: {reference}",
    ),
    "subscription_updated": (
        "Your Infinity Billing subscription for <strong>{business}</strong> has been updated to <strong>{plan}</strong>. It is active until <strong>{date}</strong>.",
        "Usajili wako wa Infinity Billing kwa <strong>{business}</strong> umebadilishwa kuwa <strong>{plan}</strong>. Unatumika hadi <strong>{date}</strong>.",
    ),
}

_BUTTON = ("Open subscription", "Fungua usajili")


def platform_subscription_email(
    *, app_url: str, kind: str, language: str, values: dict[str, str]
) -> tuple[str, str]:
    i = 1 if language == "sw" else 0
    safe = {k: html.escape(str(v)) for k, v in values.items()}
    safe.setdefault("date", "")
    subject = _SUBJECTS[kind][i].format(date=values.get("date", ""))
    body = _BODIES[kind][i].format_map(_Default(safe))
    button = render_button(href=f"{app_url}/account/subscription", label=_BUTTON[i])
    return subject, render_email(
        app_url=app_url, preheader=subject, body_html=f"<p>{body}</p>{button}"
    )


class _Default(dict[str, str]):
    def __missing__(self, key: str) -> str:
        return ""
