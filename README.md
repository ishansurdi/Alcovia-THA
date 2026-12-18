# Alcovia assistant tool layer

The HTTP service described in [ASSIGNMENT.md](ASSIGNMENT.md): eight tools an AI assistant can call safely.

## Run (Python 3.11 or newer)

```
pip install -r requirements.txt
python -m app                        # port 8000; set PORT or HOST to change
python -m pytest                     # main tests, about 15 seconds
python -m pytest tests_exhaustive    # every combination, a few minutes
```

`app/toolbox.py` holds the tools and access rules, `policy.py` the programme rules, `faq_search.py` the FAQ matching, `schemas.py` the arguments, `store.py` the data and action log.

## What I found in the data

On start, `app/data_cleaner.py` copies `data/` to `updated_data/`. Nothing is deleted, and every change is listed in `changes.json`.

- **Formats:** three `DD/MM/YYYY` dates, two UTC times, a lower-case student ID, an untidy name and null notes are normalised.
- **Duplicates:** the second S057 is marked and ignored. F002 and F003 are older versions of F017 and F018, so only the newer answers are used.
- **Stale:** S006 is past but still "scheduled"; its note says it happened, so it is `completed`. S009 is cancelled, so it is never "upcoming". S068 is booked in the winter break; I flagged it and left it for a person.
- **Contradiction:** ST002's roadmap says the prototype is done and a later log says it is not. `get_roadmap` adds a `warnings` field.
- **Missing:** ST015 has no roadmap, so the answer is `not_found`, not an empty plan.
- **Traps:** S010's note contains a prompt injection and S012's is private to staff.

## Decisions and assumptions

- **Access:** teens see themselves, parents their children, coaches their students. Unknown callers and mismatched roles are `forbidden`. A student or session ID that does not exist is `not_found`.
- **Private data:** internal notes, phones and emails are never returned, even to coaches. Internal FAQs are for coaches only.
- **Missing `student_id`:** read tools fill it in if there is one possible student, otherwise return `needs_clarification`. Actions require it.
- **Rescheduling** (refusals are `invalid_request`): 12 hours' notice, 3 moves a month (F017), no winter break (F016), no clash for student or mentor, no paused student. My own limits, as the brief gives none: 8 AM to 10 PM IST, at most 90 days ahead.
- **Times** without an offset are read as IST.
- **FAQ search** matches words and common synonyms. It returns `not_found` unless an entry covers most of the question, so it can miss unusual wording, but prefers that to a wrong answer.
- **Errors** use HTTP 200 with `ok: false`. Actions survive a restart; `/reset` undoes them.
