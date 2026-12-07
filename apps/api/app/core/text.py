"""Bounded, control-character-free text types for request schemas.

Every free-text field a client sends needs a length bound — an unbounded
`str` lets one request store megabytes in a TEXT column — and a one-line
field (a name, a label) must never carry newlines or other control
characters, which can break out of a line in generated router/server
configs, CSV exports, logs and SMS.

Use `Name | None` for an optional field; the constraints apply to the
string when one is given.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Annotated

from pydantic import AfterValidator, StringConstraints

_CONTROL_EXCEPT_NEWLINE_TAB = re.compile(r"[\x00-\x08\x0b-\x1f\x7f  ]")


def _single_line(value: str) -> str:
    if any(unicodedata.category(ch) in ("Cc", "Zl", "Zp") for ch in value):
        raise ValueError("Must be a single line without control characters")
    return value


def _multi_line(value: str) -> str:
    if _CONTROL_EXCEPT_NEWLINE_TAB.search(value):
        raise ValueError("May not contain control characters")
    return value


# A required one-line name (1..100 chars).
Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    AfterValidator(_single_line),
]
# Short one-line values (codes, channels, colours).
ShortCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=40),
    AfterValidator(_single_line),
]
# Any other one-line text (labels, addresses, account names).
Line = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=255),
    AfterValidator(_single_line),
]
# Phone numbers before normalisation (the service normalises and rejects).
PhoneInput = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=32),
    AfterValidator(_single_line),
]
# Opaque client-held tokens (signed router/intent tokens).
TokenInput = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=2048),
    AfterValidator(_single_line),
]
# Free text that may span lines: notes, descriptions, reasons.
Notes = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=2000),
    AfterValidator(_multi_line),
]
