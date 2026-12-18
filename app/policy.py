"""Programme rules the tools enforce. Those with an FAQ number come from the newest FAQ entry."""
from datetime import date, datetime, time, timedelta

RESCHEDULE_NOTICE = timedelta(hours=12)  # F017 (replaces the older 24 hours in F002)
MAX_RESCHEDULES_PER_MONTH = 3  # F017 (replaces the older 2 in F002)

# Our own limits, since the brief gives none: they stop a 3 AM session or a mistyped year.
EARLIEST_START = time(8, 0)
LATEST_END = time(22, 0)
MAX_DAYS_AHEAD = 90


def in_session_hours(start: datetime, end: datetime) -> bool:
    return start.date() == end.date() and start.time() >= EARLIEST_START and end.time() <= LATEST_END


def in_winter_break(day: date) -> bool:
    """F016: there are no sessions from 30 December to 3 January."""
    return (day.month == 12 and day.day >= 30) or (day.month == 1 and day.day <= 3)
