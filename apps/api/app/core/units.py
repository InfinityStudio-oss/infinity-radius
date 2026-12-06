"""Human units for package validity and speed, normalised server-side.

Packages are stored as whole minutes and whole kbps. MikroTik's
`Mikrotik-Rate-Limit` reads "k" as 1,000 bit/s, so 1 Mbps = 1,000 kbps
here, never 1,024.
"""

from decimal import Decimal
from typing import Literal

ValidityUnit = Literal["minutes", "hours", "days", "weeks", "months"]
SpeedUnit = Literal["kbps", "mbps", "gbps"]

# A "month" of access is 30 days: the convention every voucher and
# captive-portal package already uses (43,200 minutes).
_MINUTES_PER: dict[str, int] = {
    "minutes": 1,
    "hours": 60,
    "days": 1440,
    "weeks": 10080,
    "months": 43200,
}
_KBPS_PER: dict[str, int] = {"kbps": 1, "mbps": 1000, "gbps": 1_000_000}

MAX_VALIDITY_MINUTES = 5 * 365 * 1440  # five years
MAX_SPEED_KBPS = 100_000_000  # 100 Gbps


def validity_to_minutes(value: int, unit: str) -> int:
    if unit not in _MINUTES_PER:
        raise ValueError(f"unknown validity unit: {unit}")
    if value <= 0:
        raise ValueError("validity must be greater than zero")
    minutes = value * _MINUTES_PER[unit]
    if minutes > MAX_VALIDITY_MINUTES:
        raise ValueError("validity is longer than five years")
    return minutes


def speed_to_kbps(value: Decimal, unit: str) -> int:
    """Fractional input (e.g. 1.5 Mbps) is allowed; the result must land on
    a whole kbps."""
    if unit not in _KBPS_PER:
        raise ValueError(f"unknown speed unit: {unit}")
    if value <= 0:
        raise ValueError("speed must be greater than zero")
    kbps = value * _KBPS_PER[unit]
    if kbps != kbps.to_integral_value():
        raise ValueError("speed must be a whole number of kbps")
    result = int(kbps)
    if result > MAX_SPEED_KBPS:
        raise ValueError("speed is above 100 Gbps")
    return result
