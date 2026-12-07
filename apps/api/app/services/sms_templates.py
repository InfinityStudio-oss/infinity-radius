"""SMS events, built-in EN/SW templates, and the safe template renderer.

TEMPLATES ARE DATA, NOT CODE. A template is text with `{placeholder}`
slots and nothing else: no format specs, no attribute access, no
indexing, no expressions. Rendering is a single regex substitution from a
fixed dictionary — `str.format` is never used (it would allow
`{amount.__class__}`-style traversal). Every placeholder in a tenant's
template is checked against the event's allow-list when the template is
SAVED, so an invalid template can never reach a customer.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

EAT = ZoneInfo("Africa/Dar_es_Salaam")
MAX_TEMPLATE_LENGTH = 459  # three concatenated GSM-7 segments
_PLACEHOLDER = re.compile(r"\{([a-z_]{1,32})\}")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_GSM7 = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "ÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
_GSM7_EXT = set("^{}\\[~]|€")


class TemplateError(ValueError):
    pass


@dataclass(frozen=True)
class SmsEvent:
    code: str
    placeholders: tuple[str, ...]
    # automatic: sent by the platform when the event happens (if enabled)
    # manual: sent by staff from the SMS page
    # planned: template and preference exist; the automatic trigger does not yet
    trigger: str
    recipient: str  # customer | tenant | platform_admin
    en: str
    sw: str


EVENTS: dict[str, SmsEvent] = {
    e.code: e
    for e in (
        SmsEvent(
            "payment_successful",
            ("amount", "package", "expiry", "business"),
            "automatic",
            "customer",
            "Your payment of TZS {amount} was successful. "
            "Your {package} package is active until {expiry}.",
            "Malipo yako ya TZS {amount} yamefanikiwa. "
            "Kifurushi chako cha {package} kinatumika hadi {expiry}.",
        ),
        SmsEvent(
            "subscription_activated",
            ("package", "expiry", "business"),
            "automatic",
            "customer",
            "Your {package} package from {business} is now active until {expiry}.",
            "Kifurushi chako cha {package} kutoka {business} sasa kinatumika hadi {expiry}.",
        ),
        SmsEvent(
            "subscription_expiring",
            ("package", "expiry", "business"),
            "planned",
            "customer",
            "Your {package} package expires on {expiry}. Buy a new package to stay connected.",
            "Kifurushi chako cha {package} kitaisha {expiry}. "
            "Nunua kifurushi kipya ili uendelee kuunganishwa.",
        ),
        SmsEvent(
            "subscription_expired",
            ("package", "business"),
            "planned",
            "customer",
            "Your {package} package has expired. "
            "Connect to {business} WiFi to buy a new package.",
            "Kifurushi chako cha {package} kimeisha. "
            "Unganisha WiFi ya {business} ununue kifurushi kipya.",
        ),
        SmsEvent(
            "voucher_created",
            ("voucher_code", "package", "business"),
            "planned",
            "customer",
            "Your {business} WiFi voucher is {voucher_code} for the {package} package.",
            "Vocha yako ya WiFi ya {business} ni {voucher_code} kwa kifurushi cha {package}.",
        ),
        SmsEvent(
            "withdrawal_update",
            ("amount", "status", "reference"),
            "planned",
            "tenant",
            "Infinity Billing: withdrawal of TZS {amount} is {status}. Ref: {reference}.",
            "Infinity Billing: utoaji wa TZS {amount} uko katika hali ya {status}. "
            "Kumbukumbu: {reference}.",
        ),
        SmsEvent(
            # Deliberately has NO {password} placeholder: a PPPoE password
            # is never sent by SMS.
            "pppoe_account_created",
            ("username", "package", "expiry", "business"),
            "automatic",
            "customer",
            "{business}: your internet account {username} ({package}) is ready, "
            "active until {expiry}. Your password is given to you by our staff.",
            "{business}: akaunti yako ya intaneti {username} ({package}) iko tayari, "
            "inatumika hadi {expiry}. Nenosiri utapewa na wafanyakazi wetu.",
        ),
        SmsEvent(
            "network_notice",
            ("message", "business"),
            "manual",
            "customer",
            "{business}: {message}",
            "{business}: {message}",
        ),
        SmsEvent(
            "support_update",
            ("message", "business"),
            "manual",
            "customer",
            "{business} support: {message}",
            "Huduma kwa wateja {business}: {message}",
        ),
    )
}
LANGUAGES = ("en", "sw")

SAMPLE_VALUES = {
    "amount": "1,000",
    "package": "Daily WiFi",
    "expiry": "05 Dec 2026 18:30",
    "business": "Mwanga WiFi",
    "voucher_code": "K7Q2M9X4TA",
    "status": "completed",
    "reference": "WD-1042",
    "message": "Scheduled maintenance tonight from 23:00 to 01:00.",
    "username": "mwanga.asha",
}


def default_template(event: str, language: str) -> str:
    spec = EVENTS[event]
    return spec.sw if language == "sw" else spec.en


def validate_template(
    event: str, body: str, events: Mapping[str, SmsEvent] | None = None
) -> str:
    """Returns the cleaned template or raises TemplateError. `events` is
    the registry the event belongs to (tenant EVENTS by default; the
    platform's own registry lives in app/services/platform_sms_templates.py)."""
    registry = EVENTS if events is None else events
    if event not in registry:
        raise TemplateError("Unknown message type")
    cleaned = _CONTROL.sub("", body.replace("\r\n", "\n")).strip()
    if not cleaned:
        raise TemplateError("The message cannot be empty")
    if len(cleaned) > MAX_TEMPLATE_LENGTH:
        raise TemplateError(f"Templates must be {MAX_TEMPLATE_LENGTH} characters or fewer")
    allowed = set(registry[event].placeholders)
    for name in _PLACEHOLDER.findall(cleaned):
        if name not in allowed:
            raise TemplateError(
                f"{{{name}}} is not available here. Use: "
                + ", ".join(f"{{{p}}}" for p in registry[event].placeholders)
            )
    # Any brace left over after removing valid placeholders is malformed
    # ("{amount", "{0}", "{amount.__class__}", "{{x}}").
    if "{" in _PLACEHOLDER.sub("", cleaned) or "}" in _PLACEHOLDER.sub("", cleaned):
        raise TemplateError("Placeholders must look like {amount} — check the curly braces")
    return cleaned


def _clean_value(value: object) -> str:
    return _CONTROL.sub("", str(value)).strip()[:160]


def render(template: str, values: Mapping[str, object]) -> str:
    """Pure substitution. A placeholder with no value renders as an empty
    string — never the literal "{name}"."""
    return _PLACEHOLDER.sub(lambda m: _clean_value(values.get(m.group(1), "")), template)


def format_expiry(value: datetime | None, language: str) -> str:
    if value is None:
        return "no time limit" if language == "en" else "bila kikomo cha muda"
    return value.astimezone(EAT).strftime("%d %b %Y %H:%M")


def format_amount(value: object) -> str:
    try:
        return f"{float(str(value)):,.0f}"
    except ValueError:
        return _clean_value(value)


def segments(body: str) -> int:
    """How many SMS parts a message is billed as."""
    gsm = all(ch in _GSM7 or ch in _GSM7_EXT for ch in body)
    if gsm:
        length = sum(2 if ch in _GSM7_EXT else 1 for ch in body)
        return 1 if length <= 160 else -(-length // 153)
    # UCS-2: billed per UTF-16 code unit, so an emoji counts as two.
    units = len(body.encode("utf-16-le")) // 2
    return 1 if units <= 70 else -(-units // 67)
