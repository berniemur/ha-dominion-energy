"""Dominion Energy Virginia Off-Peak Plan (time-of-use) schedule.

Pure functions with no Home Assistant imports, so they can be unit-tested.
All times are local Eastern time (pass timezone-aware local datetimes).

Schedule, from https://www.dominionenergy.com/virginia/rates-and-tariffs/off-peak-plan
  Summer = May through September, winter = October through April.
  Every day, 12 AM to 5 AM is super off-peak.
  Weekends and six holidays: off-peak for the rest of the day (no on-peak).
  Weekdays, summer: on-peak 3 PM to 6 PM, otherwise off-peak.
  Weekdays, winter: on-peak 6 AM to 9 AM and 5 PM to 8 PM, otherwise off-peak.
  Holidays: New Year's Day, Memorial Day, Independence Day, Labor Day,
  Thanksgiving Day and Christmas Day.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

# Dominion's schedule is in Eastern time, whatever time zone Home Assistant uses.
TIME_ZONE = "America/New_York"

ON_PEAK = "on_peak"
OFF_PEAK = "off_peak"
SUPER_OFF_PEAK = "super_off_peak"
PERIODS = (ON_PEAK, OFF_PEAK, SUPER_OFF_PEAK)

PERIOD_LABELS = {
    ON_PEAK: "On-peak",
    OFF_PEAK: "Off-peak",
    SUPER_OFF_PEAK: "Super off-peak",
}

SUMMER = "summer"
WINTER = "winter"

SUMMER_MONTHS = range(5, 10)  # May..September

SUPER_OFF_PEAK_END_HOUR = 5
SUMMER_ON_PEAK_HOURS = ((15, 18),)
WINTER_ON_PEAK_HOURS = ((6, 9), (17, 20))

# Default prices in $/kWh as posted by Dominion. Dominion changes these from
# time to time; users can update them under the integration's Configure.
DEFAULT_PRICES: dict[str, float] = {
    "summer_on_peak": 0.310288,
    "summer_off_peak": 0.151240,
    "summer_super_off_peak": 0.133359,
    "winter_on_peak": 0.270811,
    "winter_off_peak": 0.155625,
    "winter_super_off_peak": 0.149402,
}


def season(day: date) -> str:
    """Return the Off-Peak Plan season for a date."""
    return SUMMER if day.month in SUMMER_MONTHS else WINTER


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The n-th given weekday (Mon=0) of a month."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    """The last given weekday (Mon=0) of a month."""
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def holidays(year: int) -> set[date]:
    """The six holidays priced like a weekend."""
    return {
        date(year, 1, 1),  # New Year's Day
        _last_weekday(year, 5, 0),  # Memorial Day: last Monday in May
        date(year, 7, 4),  # Independence Day
        _nth_weekday(year, 9, 0, 1),  # Labor Day: first Monday in September
        _nth_weekday(year, 11, 3, 4),  # Thanksgiving: fourth Thursday in November
        date(year, 12, 25),  # Christmas Day
    }


def is_weekend_or_holiday(day: date) -> bool:
    """True on Saturdays, Sundays and the six holidays."""
    return day.weekday() >= 5 or day in holidays(day.year)


def period_at(when: datetime) -> str:
    """Off-Peak Plan pricing period in effect at a local time."""
    hour = when.hour
    if hour < SUPER_OFF_PEAK_END_HOUR:
        return SUPER_OFF_PEAK
    day = when.date()
    if is_weekend_or_holiday(day):
        return OFF_PEAK
    windows = SUMMER_ON_PEAK_HOURS if season(day) == SUMMER else WINTER_ON_PEAK_HOURS
    for start, end in windows:
        if start <= hour < end:
            return ON_PEAK
    return OFF_PEAK


def price_key(when: datetime) -> str:
    """Key into the price table for a local time, e.g. 'winter_on_peak'."""
    return f"{season(when.date())}_{period_at(when)}"


def price_at(when: datetime, prices: dict[str, float] | None = None) -> float:
    """Price in $/kWh at a local time."""
    table = {**DEFAULT_PRICES, **(prices or {})}
    return float(table[price_key(when)])


def next_change(when: datetime) -> tuple[datetime, str]:
    """When the price next changes after `when`, and the period it changes to.

    Prices only change on the hour, so step hour by hour (at most 2 days).
    A change of season at midnight with the same period name still changes
    the price, so compare price keys rather than period names.
    """
    current = price_key(when)
    step = when.replace(minute=0, second=0, microsecond=0)
    for _ in range(48):
        step = _add_local_hour(step)
        if price_key(step) != current:
            return step, period_at(step)
    return step, period_at(step)


def _add_local_hour(when: datetime) -> datetime:
    """Next wall-clock hour, staying correct across daylight-saving changes."""
    tz = when.tzinfo
    if tz is None:
        return when + timedelta(hours=1)
    # Add a real hour in UTC, then convert back, so DST gaps and repeats are
    # handled (aware-datetime arithmetic in Python is wall-clock otherwise).
    nxt = (when.astimezone(UTC) + timedelta(hours=1)).astimezone(tz)
    return nxt.replace(minute=0, second=0, microsecond=0)
