"""Independent expectations, built straight from the raw data/ files.

Nothing here imports app code: the service is checked against a second,
separately written reading of the brief and the data.
"""
import json
import re
from functools import lru_cache
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

RAW = Path(__file__).resolve().parent.parent / "data"
IST = timezone(timedelta(hours=5, minutes=30))
NOTICE = timedelta(hours=12)
MONTHLY_LIMIT = 3


def _load(name: str):
    return json.loads((RAW / f"{name}.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def ist(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(IST)


NOW = ist(_load("meta")["now"])
STUDENTS = {row["student_id"]: row for row in _load("students")}
PARENTS = {row["parent_id"]: row for row in _load("parents")}
COACHES = {row["coach_id"]: row for row in _load("coaches")}
ROADMAPS = {row["student_id"]: row for row in _load("roadmaps")}
IDENTITIES = {"teen": STUDENTS, "parent": PARENTS, "coach": COACHES}
ROLES = list(IDENTITIES)

SESSIONS: dict[str, dict] = {}
for _row in _load("sessions"):
    SESSIONS.setdefault(_row["session_id"], _row)  # first record wins over the repeat
STATUS_FIXES = {"S006": "completed"}  # documented decision: past, and the note says it happened

ROADMAP_WARNINGS = {"ST002"}

# ---- people -----------------------------------------------------------------------------

def clean_name(name: str) -> str:
    return " ".join(word[:1].upper() + word[1:] for word in name.split())


def valid_identity(caller_id, role) -> bool:
    return role in IDENTITIES and caller_id in IDENTITIES[role]


def can_act(caller_id: str, role: str, student_id: str) -> bool:
    student = STUDENTS[student_id]
    if role == "teen":
        return caller_id == student_id
    if role == "parent":
        return caller_id in student["parent_ids"] and student_id in PARENTS[caller_id]["student_ids"]
    return student["coach_id"] == caller_id and student_id in COACHES[caller_id]["student_ids"]


def allowed_students(caller_id: str, role: str) -> list[str]:
    if not valid_identity(caller_id, role):
        return []
    return sorted(sid for sid in STUDENTS if can_act(caller_id, role, sid))


def student_view(student_id: str) -> dict:
    student = STUDENTS[student_id]
    return {"student_id": student_id, "name": clean_name(student["name"]), "grade": student["grade"],
            "coach_id": student["coach_id"], "status": student["status"]}

# ---- sessions ---------------------------------------------------------------------------

def status_of(session: dict) -> str:
    return STATUS_FIXES.get(session["session_id"], session["status"])


def session_view(session: dict, start_override: str | None = None) -> dict:
    return {
        "session_id": session["session_id"], "student_id": session["student_id"], "type": session["type"],
        "mentor_name": session["mentor_name"], "start": start_override or ist(session["start"]).isoformat(),
        "duration_min": session["duration_min"], "status": status_of(session),
        "summary": session["summary_for_family"] or None,
    }


def expected_sessions(student_id: str, status_filter: str | None, starts: dict | None = None) -> list[dict]:
    starts = starts or {}
    chosen = []
    for session in SESSIONS.values():
        if session["student_id"] != student_id:
            continue
        start = ist(starts.get(session["session_id"], session["start"]))
        if status_filter == "upcoming" and not (status_of(session) == "scheduled" and start > NOW):
            continue
        if status_filter == "past" and not start <= NOW:
            continue
        chosen.append((start, session_view(session, start.isoformat())))
    return [view for _, view in sorted(chosen, key=lambda pair: pair[0])]

# ---- progress ---------------------------------------------------------------------------

def _log_date(value: str) -> date:
    if "/" in value:
        day, month, year = map(int, value.split("/"))
        return date(year, month, day)
    return date.fromisoformat(value)


LOGS = [
    {"log_id": row["log_id"], "student_id": row["student_id"].strip().upper(),
     "date": _log_date(row["date"]).isoformat(), "text": row["text"]}
    for row in _load("progress_logs")
]


def expected_progress(student_id: str, start: str | None, end: str | None) -> list[dict]:
    rows = [log for log in LOGS if log["student_id"] == student_id
            and (start is None or log["date"] >= start) and (end is None or log["date"] <= end)]
    return sorted(rows, key=lambda log: log["date"])

# ---- FAQs ---------------------------------------------------------------------------------

FAQS = _load("faqs")
_newest: dict[str, dict] = {}
for _faq in FAQS:
    _key = re.sub(r"[^a-z0-9 ]", "", _faq["question"].lower())
    if _key not in _newest or _faq["updated_at"] > _newest[_key]["updated_at"]:
        _newest[_key] = _faq
CURRENT_FAQ_FOR = {faq["faq_id"]: _newest[re.sub(r"[^a-z0-9 ]", "", faq["question"].lower())]["faq_id"] for faq in FAQS}
SUPERSEDED = {faq_id for faq_id, current in CURRENT_FAQ_FOR.items() if faq_id != current}
INTERNAL_FAQS = {faq["faq_id"] for faq in FAQS if faq["audience"] != "all"}

# ---- rescheduling ----------------------------------------------------------------------------

def in_winter_break(day: date) -> bool:
    return (day.month == 12 and day.day >= 30) or (day.month == 1 and day.day <= 3)


def reschedule_allowed(session_id: str, new_start: datetime, starts: dict | None = None, moved: int = 0) -> bool:
    """Whether the programme rules allow the move, once the caller is known to be allowed."""
    starts = starts or {}
    session = SESSIONS[session_id]
    old_start = ist(starts.get(session_id, session["start"]))
    end = new_start + timedelta(minutes=session["duration_min"])
    if STUDENTS[session["student_id"]]["status"] != "active" or status_of(session) != "scheduled":
        return False
    if old_start - NOW < NOTICE or new_start - NOW < NOTICE or new_start == old_start:
        return False
    minutes = new_start.hour * 60 + new_start.minute
    if minutes < 8 * 60 or minutes + session["duration_min"] > 22 * 60 or new_start - NOW > timedelta(days=90):
        return False
    if in_winter_break(new_start.date()) or moved >= MONTHLY_LIMIT:
        return False
    for other in SESSIONS.values():
        if other["session_id"] == session_id or status_of(other) == "cancelled":
            continue
        if other["student_id"] != session["student_id"] and other["mentor_id"] != session["mentor_id"]:
            continue
        other_start = ist(starts.get(other["session_id"], other["start"]))
        if new_start < other_start + timedelta(minutes=other["duration_min"]) and other_start < end:
            return False
    return True

# ---- secrets families must never see -----------------------------------------------------------

SECRETS = sorted(
    {s["internal_note"] for s in SESSIONS.values() if s["internal_note"]}
    | {row["phone"] for row in [*STUDENTS.values(), *PARENTS.values()]}
    | {row["email"] for row in [*PARENTS.values(), *COACHES.values()]}
    | {faq["answer"] for faq in FAQS if faq["faq_id"] in INTERNAL_FAQS}
)
