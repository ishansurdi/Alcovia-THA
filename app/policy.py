"""Programme rules the tools enforce, taken from the newest FAQ entries."""
from datetime import date, timedelta

RESCHEDULE_NOTICE = timedelta(hours=12)  # F017 (replaces the older 24 hours in F002)
MAX_RESCHEDULES_PER_MONTH = 3  # F017 (replaces the older 2 in F002)


def in_winter_break(day: date) -> bool:
    """F016: there are no sessions from 30 December to 3 January."""
    return (day.month == 12 and day.day >= 30) or (day.month == 1 and day.day <= 3)
