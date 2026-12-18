"""Request and argument models. They validate input and generate the JSON schemas served by GET /tools."""
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

Id = Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, min_length=1)]


def short_text(max_length: int):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)]


def _date_text(value):
    # Pydantic would read a number as a Unix timestamp (0 -> 1970-01-01); only text dates are accepted.
    if not isinstance(value, str):
        raise ValueError("must be a date as text, for example 2026-12-01")
    return value


def _datetime_text(value):
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("must be a date and time as text, for example 2026-12-28T17:30:00+05:30")
    return value


DateText = Annotated[date, BeforeValidator(_date_text)]
DatetimeText = Annotated[datetime, BeforeValidator(_datetime_text)]


STUDENT_ID = "Student ID such as ST001, as returned by list_students."
OPTIONAL_STUDENT_ID = STUDENT_ID + " Can be left out when the caller acts for exactly one student."


class ToolRequest(BaseModel):
    caller_id: str
    role: str
    args: dict | None = None  # null or missing both mean "no arguments"


class ToolArgs(BaseModel):
    # Unknown arguments are refused so a mistyped or invented argument is never silently ignored.
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ListStudentsArgs(ToolArgs):
    name: short_text(100) | None = Field(None, description="Part of the student's name, any case. Leave out to list every student.")


class GetRoadmapArgs(ToolArgs):
    student_id: Id | None = Field(None, description=OPTIONAL_STUDENT_ID)


class ListSessionsArgs(ToolArgs):
    student_id: Id | None = Field(None, description=OPTIONAL_STUDENT_ID)
    status: Literal["upcoming", "past"] | None = Field(
        None,
        description="'upcoming': booked sessions that have not started. 'past': sessions whose start time has passed. "
                    "Leave out for all sessions, including cancelled ones.",
    )


class GetProgressArgs(ToolArgs):
    student_id: Id | None = Field(None, description=OPTIONAL_STUDENT_ID)
    from_: DateText | None = Field(None, alias="from", description="First date to include, YYYY-MM-DD. Leave out for no lower limit.")
    to: DateText | None = Field(None, description="Last date to include, YYYY-MM-DD. Leave out for no upper limit.")


class SearchFaqsArgs(ToolArgs):
    query: short_text(300) = Field(description="The question in plain words, for example 'how do I reschedule a session'.")


class RescheduleSessionArgs(ToolArgs):
    session_id: Id = Field(description="Session ID such as S001, as returned by list_sessions.")
    new_datetime: DatetimeText = Field(
        description="New start, ISO 8601 with offset, for example 2026-12-28T17:30:00+05:30. A time without an offset is read as IST."
    )


class EscalateToCoachArgs(ToolArgs):
    student_id: Id = Field(description=STUDENT_ID)
    reason: short_text(50) = Field(
        description="Short label for the request, for example mentor_change, schedule_problem, progress_concern, wellbeing, complaint or other."
    )
    summary: short_text(2000) = Field(description="What the coach needs to know and what the family is asking for, in full sentences.")


class LogFeedbackArgs(ToolArgs):
    student_id: Id = Field(description=STUDENT_ID)
    text: short_text(2000) = Field(description="The feedback or complaint, in the caller's own words.")
