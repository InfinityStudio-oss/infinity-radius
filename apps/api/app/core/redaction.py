"""Central log redaction — the last line of defence against a secret
reaching the logs.

Every structlog event passes through `redact_event` (see app.core.logging).
A value is replaced with "[REDACTED]" when its key names a secret —
authorization, cookies, passwords, tokens, API keys, secrets, private
keys, provider credentials — at any depth of nested dicts and lists.
Free-text values are also scrubbed of bearer tokens, JWTs and
`key=value` style secrets, in case one was formatted into a message.

Call sites still must not log secrets; this only catches mistakes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, MutableMapping
from typing import Any

REDACTED = "[REDACTED]"

_SENSITIVE_KEY = re.compile(
    r"(authorization|cookie|password|passwd|secret|token|api[_-]?key|apikey|"
    r"private[_-]?key|credential|signature|otp|pin\b|client[_-]?secret|access[_-]?key)",
    re.IGNORECASE,
)
# Keys that contain a sensitive word but are safe, useful identifiers.
_SAFE_KEYS = frozenset({"token_type", "tokens_used", "input_tokens", "output_tokens"})

_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_KV_SECRET = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|apikey|client_secret)=([^&\s\"',;]+)"
)

_MAX_DEPTH = 6


def _is_sensitive(key: object) -> bool:
    return (
        isinstance(key, str) and key.lower() not in _SAFE_KEYS and bool(_SENSITIVE_KEY.search(key))
    )


def scrub_text(value: str) -> str:
    value = _BEARER.sub(lambda m: f"{m.group(1)} {REDACTED}", value)
    value = _JWT.sub(REDACTED, value)
    return _KV_SECRET.sub(lambda m: f"{m.group(1)}={REDACTED}", value)


def redact(value: Any, depth: int = 0) -> Any:
    if depth > _MAX_DEPTH:
        return value
    if isinstance(value, Mapping):
        return {
            k: (REDACTED if _is_sensitive(k) else redact(v, depth + 1)) for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return type(value)(redact(v, depth + 1) for v in value)
    if isinstance(value, str):
        return scrub_text(value)
    return value


def redact_event(
    _logger: object, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key in list(event_dict):
        if key == "event":
            event_dict[key] = redact(event_dict[key])
        elif _is_sensitive(key):
            event_dict[key] = REDACTED
        else:
            event_dict[key] = redact(event_dict[key])
    return event_dict
