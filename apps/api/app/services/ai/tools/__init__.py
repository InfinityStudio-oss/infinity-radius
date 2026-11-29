"""Read-only Infinity AI tools. Shared helpers live here."""

import datetime as dt
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from app.core.config import get_settings
from app.core.enums import COLLECTION_TERMINAL_STATUSES, CollectionStatus

NETWORK_NOT_CONNECTED = {
    "en": "Network monitoring is not currently connected.",
    "sw": "Ufuatiliaji wa mtandao haujaunganishwa kwa sasa.",
}

FAILED_PAYMENT_STATUSES = frozenset(
    s.value for s in COLLECTION_TERMINAL_STATUSES if s is not CollectionStatus.COMPLETED
)
PENDING_PAYMENT_STATUSES = frozenset(
    s.value for s in CollectionStatus if s not in COLLECTION_TERMINAL_STATUSES
)


def local_tz() -> ZoneInfo:
    return ZoneInfo(get_settings().default_timezone)


def today_start() -> dt.datetime:
    tz = local_tz()
    return dt.datetime.combine(dt.datetime.now(tz).date(), dt.time.min, tzinfo=tz)


def period_start(period: str) -> dt.datetime:
    start = today_start()
    if period == "7d":
        return start - dt.timedelta(days=6)
    if period == "30d":
        return start - dt.timedelta(days=29)
    return start


def money(value: Any) -> str:
    return f"TZS {Decimal(value or 0):,.2f}"


def when(value: dt.datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(local_tz()).strftime("%Y-%m-%d %H:%M")


def network_monitoring_connected() -> bool:
    settings = get_settings()
    return bool(settings.network_agent_base_url and settings.network_agent_api_key)


def full_name(first: str | None, last: str | None) -> str | None:
    name = " ".join(p for p in (first, last) if p)
    return name or None
