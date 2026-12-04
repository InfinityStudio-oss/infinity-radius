"""Report date ranges, always in Africa/Dar_es_Salaam.

A range is a half-open [start, end) pair of UTC instants derived from
local calendar days, so "Today" means today in Dar es Salaam — not today
in UTC, which would put 00:00–03:00 EAT payments in the wrong day.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

EAT = ZoneInfo("Africa/Dar_es_Salaam")
RANGE_KEYS = ("today", "yesterday", "7d", "30d", "month", "custom")
MAX_CUSTOM_DAYS = 366


class InvalidRangeError(ValueError):
    pass


@dataclass(frozen=True)
class ReportRange:
    key: str
    start_date: date  # inclusive, local
    end_date: date  # inclusive, local

    @property
    def start(self) -> datetime:
        return datetime.combine(self.start_date, time.min, tzinfo=EAT).astimezone(UTC)

    @property
    def end(self) -> datetime:
        return datetime.combine(
            self.end_date + timedelta(days=1), time.min, tzinfo=EAT
        ).astimezone(UTC)

    def days(self) -> list[date]:
        n = (self.end_date - self.start_date).days + 1
        return [self.start_date + timedelta(days=i) for i in range(n)]


def resolve_range(
    key: str,
    *,
    start: date | None = None,
    end: date | None = None,
    now: datetime | None = None,
) -> ReportRange:
    today = (now or datetime.now(UTC)).astimezone(EAT).date()
    if key == "today":
        return ReportRange(key, today, today)
    if key == "yesterday":
        y = today - timedelta(days=1)
        return ReportRange(key, y, y)
    if key == "7d":
        return ReportRange(key, today - timedelta(days=6), today)
    if key == "30d":
        return ReportRange(key, today - timedelta(days=29), today)
    if key == "month":
        return ReportRange(key, today.replace(day=1), today)
    if key == "custom":
        if start is None or end is None:
            raise InvalidRangeError("A custom range needs both a start and an end date")
        if end < start:
            raise InvalidRangeError("The end date is before the start date")
        if (end - start).days + 1 > MAX_CUSTOM_DAYS:
            raise InvalidRangeError("Custom ranges can cover at most one year")
        return ReportRange(key, start, end)
    raise InvalidRangeError(f"Unknown range '{key}'")
