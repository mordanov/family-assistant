"""Resolve supported time phrases without inferring an action from a date."""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from app.core.clock import utcnow

DEFAULT_ZONE = "Europe/Madrid"
RESOLVER_VERSION = "temporal-v1"
Kind = Literal["date", "instant", "range", "vague", "unresolved"]
Problem = Literal[
    "ambiguous_date",
    "ambiguous_time",
    "nonexistent_time",
    "unsupported",
    "invalid_date",
    "offset_mismatch",
]
Frequency = Literal["daily", "weekly", "monthly", "yearly"]
DAY = timedelta(days=1)
WEEKDAYS = (
    ("monday", "понедельник"),
    ("tuesday", "вторник"),
    ("wednesday", "среду"),
    ("thursday", "четверг"),
    ("friday", "пятницу"),
    ("saturday", "субботу"),
    ("sunday", "воскресенье"),
)
OFFSETS = {
    "today": 0,
    "tomorrow": 1,
    "yesterday": -1,
    "послезавтра": 2,
    "сегодня": 0,
    "завтра": 1,
    "вчера": -1,
    "day after tomorrow": 2,
}
NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "один": 1,
    "одну": 1,
    "два": 2,
    "две": 2,
    "три": 3,
    "четыре": 4,
}
RANGE = re.compile(r"(?:from (.+?) (?:to|through) (.+)|с (.+?) по (.+))")
AT_TIME = re.compile(
    r"(?:(.+?)(?: at | в |t| ))?([0-9]{1,2}:[0-9]{2})(?:\s*(am|pm))?"
    r"(?: ?(?:utc)?([+-])([0-9]{2}):([0-9]{2}))?"
)
RELATIVE = re.compile(
    r"(?:in|через) ([0-9]{1,3}|[a-zа-я]+) "
    r"(day|days|week|weeks|день|дня|дней|неделю|недели|недель)"
)
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
SLASH_DATE = re.compile(r"([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})")
NEXT = re.compile(r"^(?:next |в следующ(?:ий|ую|ее) )")


class _AmbiguousDate(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Resolution:
    original: str
    timezone: str
    anchor: datetime
    kind: Kind
    local_date: date | None = None
    local_time: time | None = None
    end_date: date | None = None
    instant: datetime | None = None
    alternatives: tuple[datetime, ...] = ()
    problem: Problem | None = None
    confidence: float = 1.0
    version: str = RESOLVER_VERSION


@dataclass(frozen=True, slots=True)
class LocalTime:
    local_date: date
    local_time: time
    timezone: str
    instant: datetime | None
    alternatives: tuple[datetime, ...]
    problem: Literal["ambiguous_time", "nonexistent_time"] | None


def localize(day: date, at: time, timezone: str = DEFAULT_ZONE) -> LocalTime:
    if at.tzinfo is not None:
        raise ValueError("wall time must not have a timezone")
    zone = ZoneInfo(timezone)
    wall = datetime.combine(day, at)
    candidates = set()
    for fold in (0, 1):
        candidate = wall.replace(tzinfo=zone, fold=fold).astimezone(UTC)
        if candidate.astimezone(zone).replace(tzinfo=None) == wall:
            candidates.add(candidate)
    ordered = tuple(sorted(candidates))
    if len(ordered) == 1:
        return LocalTime(day, at, timezone, ordered[0], (), None)
    return LocalTime(
        day, at, timezone, None, ordered, "ambiguous_time" if ordered else "nonexistent_time"
    )


def _day(phrase: str, today: date) -> date | None:
    if phrase in OFFSETS:
        return today + DAY * OFFSETS[phrase]
    if ISO_DATE.fullmatch(phrase):
        return date.fromisoformat(phrase)
    if match := RELATIVE.fullmatch(phrase):
        value, unit = match.groups()
        amount = int(value) if value.isascii() and value.isdecimal() else NUMBERS.get(value)
        if amount is not None:
            return today + DAY * amount * (7 if unit.startswith(("week", "недел")) else 1)
    prefix = NEXT.match(phrase)
    weekday = phrase[prefix.end() :] if prefix else phrase
    for index, names in enumerate(WEEKDAYS):
        if weekday in names:
            distance = (index - today.weekday()) % 7
            if distance == 0 and prefix is None:
                raise _AmbiguousDate
            return today + DAY * (distance or 7)
    return None


def resolve(
    phrase: str,
    *,
    now: datetime | None = None,
    timezone: str = DEFAULT_ZONE,
) -> Resolution:
    """An exclusive end date bounds ranges; a calendar date never implies midnight."""
    anchor = now if now is not None else utcnow()
    if anchor.utcoffset() is None:
        raise ValueError("anchor must be timezone-aware")
    anchor = anchor.astimezone(UTC)
    zone = ZoneInfo(timezone)
    today = anchor.astimezone(zone).date()
    text = " ".join(phrase.casefold().split())

    def unresolved(problem: Problem) -> Resolution:
        return Resolution(phrase, timezone, anchor, "unresolved", problem=problem, confidence=0)

    try:
        if match := RANGE.fullmatch(text):
            left, right = (match[1], match[2]) if match[1] else (match[3], match[4])
            start, stop = _day(left, today), _day(right, today)
            if start is None or stop is None or stop < start:
                return unresolved("ambiguous_date")
            return Resolution(phrase, timezone, anchor, "range", start, end_date=stop + DAY)
        if text in {"before summer", "до лета"}:
            summer = date(today.year, 6, 1)
            if summer <= today:
                summer = date(today.year + 1, 6, 1)
            return Resolution(
                phrase, timezone, anchor, "vague", today, end_date=summer, confidence=0.5
            )
        if text in {"next week", "на следующей неделе"}:
            start = today + DAY * (7 - today.weekday())
            return Resolution(phrase, timezone, anchor, "range", start, end_date=start + 7 * DAY)
        if text in {"someday", "later", "когда-нибудь", "позже"}:
            return Resolution(phrase, timezone, anchor, "vague", confidence=0)
        if SLASH_DATE.fullmatch(text):
            return unresolved("ambiguous_date")
        if match := AT_TIME.fullmatch(text):
            day_text, clock, period, sign, offset_hour, offset_minute = match.groups()
            day = _day(day_text, today) if day_text else None
            if day is None:
                return unresolved("ambiguous_date" if not day_text else "unsupported")
            hour, minute = map(int, clock.split(":"))
            if period:
                if not 1 <= hour <= 12:
                    return unresolved("invalid_date")
                hour = hour % 12 + (12 if period == "pm" else 0)
            at = time(hour, minute)
            local = localize(day, at, timezone)
            if sign and local.problem != "nonexistent_time":
                offset_clock = time(int(offset_hour), int(offset_minute))
                offset = timedelta(hours=offset_clock.hour, minutes=offset_clock.minute)
                if sign == "-":
                    offset = -offset
                candidates = (local.instant,) if local.instant is not None else local.alternatives
                for candidate in candidates:
                    if candidate.astimezone(zone).utcoffset() == offset:
                        return Resolution(
                            phrase, timezone, anchor, "instant", day, at, instant=candidate
                        )
                return Resolution(
                    phrase,
                    timezone,
                    anchor,
                    "unresolved",
                    day,
                    at,
                    alternatives=local.alternatives,
                    problem="offset_mismatch",
                    confidence=0,
                )
            return Resolution(
                phrase,
                timezone,
                anchor,
                "unresolved" if local.problem else "instant",
                day,
                at,
                instant=local.instant,
                alternatives=local.alternatives,
                problem=local.problem,
                confidence=0 if local.problem else 1,
            )
        if day := _day(text, today):
            return Resolution(phrase, timezone, anchor, "date", day)
    except _AmbiguousDate:
        return unresolved("ambiguous_date")
    except (OverflowError, ValueError):
        return unresolved("invalid_date")
    return unresolved("unsupported")


@dataclass(frozen=True, slots=True)
class Series:
    start: date
    at: time
    frequency: Frequency
    timezone: str = DEFAULT_ZONE
    interval: int = 1
    until: date | None = None
    weekdays: frozenset[int] = frozenset()
    exceptions: frozenset[date] = frozenset()

    def __post_init__(self) -> None:
        if not 1 <= self.interval <= 366 or self.at.tzinfo is not None:
            raise ValueError("series needs a positive bounded interval and a wall time")
        if self.until is not None and self.until < self.start:
            raise ValueError("until cannot precede start")
        if self.weekdays and (
            self.frequency != "weekly" or any(not 0 <= day <= 6 for day in self.weekdays)
        ):
            raise ValueError("weekdays apply only to weekly series and range from 0 to 6")
        ZoneInfo(self.timezone)


def occurrences(series: Series, *, start: date, end: date) -> tuple[LocalTime, ...]:
    """Expand an exclusive bounded window; retain gaps/overlaps for caller review."""
    span = (end - start).days
    if not 0 <= span <= 366:
        raise ValueError("occurrence window must be between zero and 366 days")
    return tuple(
        localize(day, series.at, series.timezone)
        for offset in range(span)
        if (day := start + DAY * offset) >= series.start
        and (series.until is None or day <= series.until)
        and day not in series.exceptions
        and _matches(series, day)
    )


def _matches(series: Series, day: date) -> bool:
    elapsed = (day - series.start).days
    if series.frequency == "daily":
        return elapsed % series.interval == 0
    if series.frequency == "weekly":
        week = (elapsed + series.start.weekday()) // 7
        return week % series.interval == 0 and day.weekday() in (
            series.weekdays or {series.start.weekday()}
        )
    months = (day.year - series.start.year) * 12 + day.month - series.start.month
    interval = series.interval * (12 if series.frequency == "yearly" else 1)
    return months % interval == 0 and day.day == series.start.day
