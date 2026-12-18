"""Date and time parsing shared by the data cleaner and the tools."""
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def to_ist(moment: datetime) -> datetime:
    """Express a datetime in IST. A datetime without an offset is taken as IST, the programme timezone."""
    if moment.tzinfo is None:
        return moment.replace(tzinfo=IST)
    return moment.astimezone(IST)


def parse_datetime(value: str) -> datetime:
    """Parse an ISO 8601 datetime such as 2026-12-21T06:00:00Z into IST."""
    return to_ist(datetime.fromisoformat(value.replace("Z", "+00:00")))  # Python 3.10 cannot read "Z"


def parse_date(value: str) -> date:
    """Parse YYYY-MM-DD, or DD/MM/YYYY as found in a few progress logs."""
    if "/" in value:
        day, month, year = value.split("/")
        return date(int(year), int(month), int(day))
    return date.fromisoformat(value)
