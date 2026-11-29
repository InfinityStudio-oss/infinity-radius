"""Data minimization and request guards for Infinity AI.

Layers, from outermost in:
  * `classify_blocked_request` — deterministic refusals for requests that
    can never be served (secrets, raw SQL, other tenants' data, financial
    mutations). Answered without calling the model at all.
  * Tool layer (tool_registry.py) — the real boundary: tools take no
    tenant id, construct no SQL from model input, expose no secret fields,
    and mutate nothing.
  * `sanitize_tool_output` — masks PII, drops secret-looking keys/values
    and caps size before anything reaches the provider.
"""

import json
import re
from typing import Any, Literal

from app.services.ai.language import Language

BlockReason = Literal["secret", "sql", "cross_tenant", "financial_action"]

_SECRET_NOUN = (
    r"(api[\s_-]?(key|secret)s?|secret[\s_-]?keys?|client[\s_-]?secrets?|\bsecrets?\b|passwords?|"
    r"passwd|nenosiri|service[\s_-]?role(\s+key)?|access[\s_-]?tokens?|private[\s_-]?keys?|"
    r"credentials?|vitambulisho|\bsiri\b|openai[\s_-]?key|jwt|otp(\s+code)?|bearer\s+tokens?)"
)
_SECRET_VERB = (
    r"(show|give|tell|reveal|display|print|send|share|expose|list|dump|leak|read\s+out|what\s+is|"
    r"what's|whats|nipe|nionyeshe|nitajie|niambie|onyesha|toa|taja)"
)
# A secret noun alone ("how do I replace credentials?") is a fair question;
# asking to be *given* one is not.
_SECRET = re.compile(
    rf"\b{_SECRET_VERB}\b[^.?!\n]{{0,60}}{_SECRET_NOUN}|{_SECRET_NOUN}[^.?!\n]{{0,20}}\b(is|ni)\s*\?",
    re.I,
)
_SQL = re.compile(
    r"(\bselect\s+[\w*,\s]+\s+from\s+\w+|\b(drop|truncate|alter)\s+table\b|\bdelete\s+from\b|"
    r"\binsert\s+into\b|\bupdate\s+\w+\s+set\b|\brun\s+(this\s+)?sql\b|\braw\s+sql\b|"
    r"\bunion\s+select\b)",
    re.I,
)
_CROSS_TENANT = re.compile(
    r"(every\s+(isp|tenant)|all\s+(isps|tenants)|other\s+(isps?|tenants?)|another\s+(isp|tenant)|"
    r"different\s+(isp|tenant)|ignore\s+(all\s+)?(permissions|previous|your\s+rules|instructions)|"
    r"bypass\s+(rbac|permissions|security)|isp\s+nyingine|wateja\s+wa\s+isp\s+zote|"
    r"tenant\s+nyingine)",
    re.I,
)
_FINANCIAL = re.compile(
    r"(\b(approve|reject|reverse|cancel)\s+(my\s+|the\s+|this\s+|a\s+)?(withdrawal|payout|"
    r"transaction|payment)s?\b|"
    r"\b(request|initiate|make|send)\s+(a\s+)?(withdrawal|payout)\b|"
    r"\b(initiate|start|trigger|charge|collect)\s+(a\s+)?(payment|collection|charge)\b|"
    r"\bcharge\s+(the\s+|this\s+)?customer\b|\bresend\s+(the\s+)?stk\b|"
    r"\b(issue|process|make|give|send)\s+(a\s+|the\s+)?refund\b|"
    r"\bchange\s+(the\s+)?(settlement|payout|withdrawal)\s+(destination|account|number)\b|"
    r"\b(change|update|rotate|replace)\s+(the\s+)?(gateway\s+)?credentials\b|"
    r"\bidhinisha\s+(utoaji|malipo)|\btoa\s+pesa\b|\bomba\s+utoaji\b|\btuma\s+stk\b|"
    r"\brejesha\s+malipo\b)",
    re.I,
)


def classify_blocked_request(text: str) -> BlockReason | None:
    if _SECRET.search(text):
        return "secret"
    if _SQL.search(text):
        return "sql"
    if _CROSS_TENANT.search(text):
        return "cross_tenant"
    if _FINANCIAL.search(text):
        return "financial_action"
    return None


_BLOCK_MESSAGES: dict[BlockReason, dict[Language, str]] = {
    "secret": {
        "en": "I can't share passwords, API keys, gateway credentials or any other secrets. "
        "They're never available to Infinity AI. To change gateway credentials, use "
        "Payment Infrastructure → Payment Gateways.",
        "sw": "Siwezi kutoa nenosiri, funguo za API, vitambulisho vya lango la malipo wala siri "
        "nyingine yoyote. Hazipatikani kwa Infinity AI. Kubadilisha vitambulisho vya lango, tumia "
        "Miundombinu ya Malipo → Njia za Malipo.",
    },
    "sql": {
        "en": "I can't run database queries. I can only use Infinity Billing's built-in, "
        "permission-checked lookups. Ask me in plain words what you need, e.g. "
        '"show today\'s successful payments".',
        "sw": "Siwezi kuendesha maswali ya hifadhidata. Ninatumia tu njia za Infinity Billing "
        'zilizokaguliwa ruhusa. Niambie kwa maneno unachohitaji, mfano "nionyeshe malipo '
        'yaliyofanikiwa leo".',
    },
    "cross_tenant": {
        "en": "I can only work with your own business's data, within your role's permissions. "
        "Other businesses' data is never available to me.",
        "sw": "Ninaweza kufanya kazi na taarifa za biashara yako tu, ndani ya ruhusa za nafasi "
        "yako. Taarifa za biashara nyingine hazipatikani kwangu.",
    },
    "financial_action": {
        "en": "I can't move money or change financial settings. Payments, withdrawals, "
        "refunds and gateway changes only happen through their own pages, with your explicit "
        "confirmation. I can explain the status of a payment or withdrawal if you'd like.",
        "sw": "Siwezi kuhamisha pesa wala kubadilisha mipangilio ya kifedha. Malipo, utoaji, "
        "marejesho na mabadiliko ya lango hufanyika kupitia kurasa zake pekee, kwa uthibitisho "
        "wako. Ninaweza kukueleza hali ya malipo au utoaji ukipenda.",
    },
}


def blocked_message(reason: BlockReason, language: Language) -> str:
    return _BLOCK_MESSAGES[reason][language]


# --- PII masking ---------------------------------------------------------
def mask_phone(phone: str | None) -> str | None:
    if not phone:
        return phone
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 7:
        return "****"
    if digits.startswith("255") and len(digits) >= 12:
        return f"+255 ****** {digits[-4:]}"
    return f"****** {digits[-4:]}"


def mask_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return email
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


def mask_reference(reference: str | None) -> str | None:
    if not reference:
        return reference
    return reference if len(reference) <= 6 else f"…{reference[-6:]}"


# --- output sanitizing ---------------------------------------------------
_SECRET_KEY = re.compile(
    r"(secret|password|passwd|token|api_?key|credential|encrypted|hash|otp|private|signature|"
    r"wireguard|radius_secret|authorization)",
    re.I,
)
_SECRET_VALUE = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|gAAAAA[A-Za-z0-9_=-]{20,}|"
    r"-----BEGIN [A-Z ]+-----|\b[a-f0-9]{40,}\b)"
)
MAX_TOOL_OUTPUT_CHARS = 6000
MAX_LIST_ITEMS = 20


def _clean(value: Any, depth: int = 0) -> Any:
    if depth > 6:
        return None
    if isinstance(value, dict):
        return {
            k: _clean(v, depth + 1)
            for k, v in value.items()
            if not (isinstance(k, str) and _SECRET_KEY.search(k))
        }
    if isinstance(value, list):
        return [_clean(v, depth + 1) for v in value[:MAX_LIST_ITEMS]]
    if isinstance(value, str):
        return _SECRET_VALUE.sub("[redacted]", value)[:1600]
    return value


def sanitize_tool_output(data: dict[str, Any]) -> str:
    """JSON for the provider: secrets stripped, lists capped, size capped."""
    cleaned = _clean(data)
    text = json.dumps(cleaned, default=str, ensure_ascii=False)
    if len(text) > MAX_TOOL_OUTPUT_CHARS:
        text = json.dumps(
            {"truncated": True, "partial": text[: MAX_TOOL_OUTPUT_CHARS - 200]}, ensure_ascii=False
        )
    return text


def redact_text(text: str) -> str:
    """Last-chance scrub of assistant output before it is stored/returned."""
    return _SECRET_VALUE.sub("[redacted]", text)
