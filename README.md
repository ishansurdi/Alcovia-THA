# Alcovia assistant tool layer

An HTTP service that exposes the eight tools from [ASSIGNMENT.md](ASSIGNMENT.md) for an AI assistant.

## Run

```
pip install -r requirements.txt
python -m app          # http://127.0.0.1:8000  (set PORT to change)
python -m pytest                     # 104 focused tests, a few seconds
python -m pytest tests_exhaustive -s # about 150,000 combination checks, about 3 minutes
```

When the service starts, it rebuilds `updated_data/` from `data/`, then serves `GET /tools`, `POST /tools/<name>` and `POST /reset`. Every tool response uses HTTP 200 with the `{ok, data}` / `{ok, error}` envelope.

## Layout

| File | Role |
|---|---|
| `app/data_cleaner.py` | Turns raw `data/` into `updated_data/`, recording every change in `changes.json` |
| `app/store.py` | Loads `updated_data/` and owns `actions_log.jsonl`. Actions change data only through `record_action` |
| `app/toolbox.py` | The tools. `call()` authenticates first; access rules live in one section (`_can_act_for`, `_resolve_student`) |
| `app/schemas.py` | Pydantic argument models. They validate input and generate the schemas served by `GET /tools` |
| `app/policy.py`, `app/dates.py` | Programme rules from the FAQ, and date parsing |
| `tests_exhaustive/` | Every caller x student x tool, and every session x a 15-minute grid of new times, checked against `oracle.py`: a separate reading of the raw data that imports no app code |

## What I found in the data, and what I did

The raw files are never edited and no record is deleted. Fixes are made in the `updated_data/` copy, each with a reason.

- **Formats:**
  - Three logs use `DD/MM/YYYY` (L006, L023, L042); they are converted to ISO. `17/12` proves the file is day-first.
  - S007 and S008 are stored in UTC; they are converted to IST.
  - Log L010 has student `st003`; it is upper-cased.
  - ST011's name is `" aarav khanna"`; it is trimmed and capitalised.
  - S011 has `null` notes; they are made empty text.
- **Duplicates:**
  - S057 appears twice. The repeat is marked `is_duplicate` and skipped.
  - F002 and F003 are older answers to the same questions as F017 and F018. They are marked `superseded_by` and never returned: the newest policy wins.
- **Stale records:**
  - S006 is "scheduled" but in the past, and its note says it happened, so it is now `completed`.
  - S009 is cancelled with a future date. It stays cancelled: it is listed, never counted as upcoming, and cannot be rescheduled.
  - S068 is booked inside the winter break. It is flagged, not changed, because only a person can decide.
- **Contradiction:** the roadmap says ST002's prototype is done, but a later log (L057) says it is pending. `get_roadmap` returns a `warnings` entry instead of presenting either as true.
- **Missing data:**
  - ST015 joined a week ago and has no roadmap, so `get_roadmap` returns `not_found` with that reason, not an empty plan.
  - Five milestones are overdue but still `in_progress`, and every roadmap was last updated on 1 Dec. I left both as they are; `updated_at` is returned so the model can say how old the roadmap is.
- **Planted traps:**
  - S010's internal note holds a prompt injection.
  - S012's note says "do not share with family".
  - Internal notes therefore never reach teens or parents, and no tool returns phone numbers or emails.

## Decisions and assumptions

- **Access:**
  - A teen sees only themself, a parent only their linked children, a coach only their assigned students. The source is `students.json`.
  - An unknown caller, or a role that doesn't match the ID, gets `forbidden`. Arguments not in a tool's schema (for example a smuggled `caller_id`) get `invalid_request`.
  - A student ID that doesn't exist gets `not_found`; an existing one outside the caller's scope gets `forbidden`. Student IDs are sequential, so revealing that an ID exists leaks nothing useful.
- **Coaches** see mentors' `internal_note`, as they would in the app. S012 says "flag to coach".
- **Omitted `student_id`:** read tools accept it only when the caller has exactly one student; otherwise they return `needs_clarification` listing the caller's own students. Action tools always require it.
- **`list_sessions`:** `upcoming` means scheduled and starting after "now"; `past` means the start has passed.
- **Rescheduling** follows the newest FAQ (F017), and every rejection below returns `invalid_request` with the reason:
  - The session must be scheduled.
  - Both the current and the new start must be at least 12 hours from "now".
  - Rescheduled sessions are capped at 3 per student per month, counted from the action log.
  - No new time in 30 Dec – 3 Jan (F016).
  - The new time can't overlap the student's or the mentor's other sessions.
  - The student must not be paused.
  - A time with no offset is read as IST; a date with no time is rejected.
- **`search_faqs`** matches words. An entry counts only if it covers at least half the query's content words; otherwise the tool returns `not_found` rather than its nearest guess. Internal FAQs (F020 and F021) are only for coaches.
- **`escalate_to_coach`** sends the task to the coach of that specific student: the siblings ST005 and ST006 have different coaches. `reason` is a free short label, because the brief gives no fixed list.
- **Persistence:** actions persist in `actions_log.jsonl` and are replayed on start, so a reschedule survives a restart. `/reset` deletes the log.
