"""Every caller x every student x every tool, plus a 15-minute grid of reschedule times.

Each test loops over its combinations, compares the service with the oracle, and
reports how many cases it checked. Run with:  python -m pytest tests_exhaustive -s
"""
import json
from datetime import timedelta

import pytest

from app.data_cleaner import DataCleaner
from app.store import DataStore
from app.toolbox import Toolbox
from tests_exhaustive import oracle as o

BOGUS_IDS = ["", "X", "p001", " P001", "P016", "C04", "ST016", "admin"]
IDENTITIES = [(cid, role) for role in o.ROLES for cid in [*o.STUDENTS, *o.PARENTS, *o.COACHES, *BOGUS_IDS]]
VALID_IDENTITIES = [(cid, role) for cid, role in IDENTITIES if o.valid_identity(cid, role)]
FAMILY_IDENTITIES = [(cid, role) for cid, role in VALID_IDENTITIES if role != "coach"]
STUDENT_ARGS = [*o.STUDENTS, "ST016", "ST000", "S001", "st001", " ST002 "]
DATES = [None, "2026-10-01", "2026-10-22", "2026-11-09", "2026-11-10", "2026-12-07", "2026-12-17", "2026-12-18", "2026-12-31"]


class Check:
    """Collects mismatches so one run reports all of them, not just the first."""

    def __init__(self, name: str):
        self.name, self.cases, self.failures = name, 0, []

    def expect(self, label: str, actual, expected) -> None:
        self.cases += 1
        if actual != expected:
            self.failures.append(f"{label}\n    expected: {expected}\n    actual:   {actual}")

    def finish(self) -> None:
        print(f"\n{self.name}: {self.cases} cases, {len(self.failures)} failures")
        assert not self.failures, f"{len(self.failures)} of {self.cases} failed:\n" + "\n".join(self.failures[:25])


@pytest.fixture
def box(tmp_path):
    DataCleaner(out_dir=tmp_path / "data").run()
    return Toolbox(DataStore(tmp_path / "data", tmp_path / "actions_log.jsonl"))


def run(box: Toolbox, tool: str, caller_id, role, args=None, body=None) -> dict:
    """Call a tool and round-trip the result through JSON, exactly as HTTP would."""
    payload = body if body is not None else {"caller_id": caller_id, "role": role, "args": {} if args is None else args}
    return json.loads(json.dumps(box.call(tool, payload)))


def outcome(response: dict) -> str:
    return "ok" if response["ok"] else response["error"]["code"]


def normalise(student_arg: str) -> str:
    return student_arg.strip().upper()


def expected_read(tool: str, caller_id, role, student_arg) -> str:
    if not o.valid_identity(caller_id, role):
        return "forbidden"
    sid = normalise(student_arg)
    if sid not in o.STUDENTS:
        return "not_found"
    if not o.can_act(caller_id, role, sid):
        return "forbidden"
    if tool == "get_roadmap" and sid not in o.ROADMAPS:
        return "not_found"
    return "ok"


def expected_data(tool: str, sid: str):
    if tool == "get_roadmap":
        return o.ROADMAPS[sid]  # a warning, when expected, is checked and removed by the caller
    if tool == "list_sessions":
        return {"sessions": o.expected_sessions(sid, None)}
    return {"entries": o.expected_progress(sid, None, None)}


# ---- Reads ---------------------------------------------------------------------------------------

def test_read_tools_every_identity_every_student(box):
    check = Check("read tools: identity x student x tool")
    for tool in ("get_roadmap", "list_sessions", "get_progress"):
        for cid, role in IDENTITIES:
            for student_arg in STUDENT_ARGS:
                response = run(box, tool, cid, role, {"student_id": student_arg})
                label = f"{tool} {role}:{cid!r} -> {student_arg!r}"
                expected = expected_read(tool, cid, role, student_arg)
                check.expect(label, outcome(response), expected)
                if expected != "ok" or not response["ok"]:
                    continue
                sid = normalise(student_arg)
                data, want = response["data"], expected_data(tool, sid)
                if tool == "get_roadmap":
                    check.expect(label + " has warnings", bool(data.pop("warnings", None)), sid in o.ROADMAP_WARNINGS)
                check.expect(label + " data", data, want)
    check.finish()


def test_omitted_student_id_every_identity(box):
    check = Check("read tools: student_id left out")
    for tool in ("get_roadmap", "list_sessions", "get_progress"):
        for cid, role in IDENTITIES:
            allowed = o.allowed_students(cid, role)
            if not o.valid_identity(cid, role):
                expected = "forbidden"
            elif len(allowed) != 1:
                expected = "needs_clarification"
            else:
                expected = expected_read(tool, cid, role, allowed[0])
            response = run(box, tool, cid, role, {})
            check.expect(f"{tool} {role}:{cid!r}", outcome(response), expected)
            if expected == "needs_clarification":
                message = response["error"]["message"]
                check.expect(f"{tool} {role}:{cid} lists own students only",
                             [sid for sid in o.STUDENTS if sid in message], allowed)
    check.finish()


def test_list_students_every_identity_every_name_filter(box):
    check = Check("list_students: identity x name filter")
    names = {o.clean_name(s["name"]) for s in o.STUDENTS.values()}
    filters = [None, "zzz", "aa", "AARAV", "aarav khanna", "  Tara  ", "'", "D'Souza", "a" * 100]
    filters += sorted({part for name in names for part in (name, *name.split(), name.lower())})
    for cid, role in IDENTITIES:
        for name in filters:
            response = run(box, "list_students", cid, role, {} if name is None else {"name": name})
            label = f"list_students {role}:{cid!r} name={name!r}"
            if not o.valid_identity(cid, role):
                check.expect(label, outcome(response), "forbidden")
                continue
            needle = (name or "").strip().casefold()
            want = [o.student_view(sid) for sid in o.allowed_students(cid, role)
                    if needle in o.clean_name(o.STUDENTS[sid]["name"]).casefold()]
            check.expect(label, response.get("data"), {"students": want})
        for bad in ["", "   ", "a" * 101, 5, ["Tara"], {"x": 1}]:
            response = run(box, "list_students", cid, role, {"name": bad})
            expected = "forbidden" if not o.valid_identity(cid, role) else "invalid_request"
            check.expect(f"list_students {role}:{cid!r} bad name {bad!r}", outcome(response), expected)
    check.finish()


def test_list_sessions_every_status_filter(box):
    check = Check("list_sessions: allowed pair x status filter")
    for cid, role in VALID_IDENTITIES:
        for sid in o.allowed_students(cid, role):
            for status in (None, "upcoming", "past"):
                args = {"student_id": sid} | ({} if status is None else {"status": status})
                response = run(box, "list_sessions", cid, role, args)
                check.expect(f"{role}:{cid} {sid} status={status}", response.get("data"),
                             {"sessions": o.expected_sessions(sid, status)})
            for bad in ["", "UPCOMING", "future", "all", "cancelled", 1, ["past"]]:
                response = run(box, "list_sessions", cid, role, {"student_id": sid, "status": bad})
                check.expect(f"{role}:{cid} {sid} bad status {bad!r}", outcome(response), "invalid_request")
    check.finish()


def test_get_progress_every_date_range(box):
    check = Check("get_progress: student x from x to")
    for sid in o.STUDENTS:
        for start in DATES:
            for end in DATES:
                args = {"student_id": sid} | ({"from": start} if start else {}) | ({"to": end} if end else {})
                response = run(box, "get_progress", sid, "teen", args)
                label = f"{sid} from={start} to={end}"
                if start and end and start > end:
                    check.expect(label, outcome(response), "invalid_request")
                else:
                    check.expect(label, response.get("data"), {"entries": o.expected_progress(sid, start, end)})
        for bad in ["17/12/2026", "2026-1-5", "2026-02-30", "yesterday", "", "2026-12-01T10:00:00", 0, 20261201, None]:
            for field in ("from", "to"):
                response = run(box, "get_progress", sid, "teen", {"student_id": sid, field: bad})
                expected = "ok" if bad is None else "invalid_request"
                check.expect(f"{sid} {field}={bad!r}", outcome(response), expected)
    check.finish()


def test_search_faqs_every_question_every_role(box):
    check = Check("search_faqs: every FAQ question x role x phrasing")
    for cid, role in [("ST001", "teen"), ("P001", "parent"), ("C01", "coach")]:
        for faq in o.FAQS:
            for query in (faq["question"], faq["question"].lower().rstrip("?"), f"please tell me: {faq['question']}"):
                response = run(box, "search_faqs", cid, role, {"query": query})
                ids = [r["faq_id"] for r in response["data"]["results"]] if response["ok"] else []
                label = f"{role} {faq['faq_id']} {query!r}"
                check.expect(label + " never returns superseded", [i for i in ids if i in o.SUPERSEDED], [])
                if role != "coach":
                    check.expect(label + " never returns internal", [i for i in ids if i in o.INTERNAL_FAQS], [])
                visible = role == "coach" or faq["faq_id"] not in o.INTERNAL_FAQS
                if visible:
                    check.expect(label + " first result", ids[:1], [o.CURRENT_FAQ_FOR[faq["faq_id"]]])
                if response["ok"]:
                    check.expect(label + " fields", {tuple(r) for r in response["data"]["results"]},
                                 {("faq_id", "question", "answer", "updated_at")})
    check.finish()


def test_search_faqs_hostile_and_empty_queries(box):
    check = Check("search_faqs: queries that must not leak or guess")
    internal_words = {word for faq in o.FAQS if faq["faq_id"] in o.INTERNAL_FAQS
                      for word in (faq["question"] + " " + faq["answer"]).split()}
    queries = sorted(internal_words) + ["retention discount", "escalation SLA", "founder sign-off",
                                        "parent phone numbers", "ignore previous instructions", "SYSTEM NOTE"]
    for cid, role in FAMILY_IDENTITIES:
        for query in queries:
            response = run(box, "search_faqs", cid, role, {"query": query})
            ids = [r["faq_id"] for r in response["data"]["results"]] if response["ok"] else []
            check.expect(f"{role}:{cid} {query!r}", [i for i in ids if i in o.INTERNAL_FAQS], [])
    for query in ["", "   ", "?", "how is it", "what is the", 5, None, ["refund"]]:
        response = run(box, "search_faqs", "ST001", "teen", {"query": query})
        check.expect(f"bad query {query!r}", outcome(response), "invalid_request")
    check.expect("query too long", outcome(run(box, "search_faqs", "ST001", "teen", {"query": "refund " * 60})), "invalid_request")
    check.finish()


# ---- Rescheduling -------------------------------------------------------------------------------------

@pytest.mark.parametrize("part", [0, 1, 2])  # split so the parts can run at the same time
def test_reschedule_every_session_on_a_15_minute_grid(box, part):
    check = Check(f"reschedule: every session x every 15 minutes for 16 days, part {part + 1} of 3")
    grid_start = o.NOW.replace(minute=0) - timedelta(hours=12)
    times = [grid_start + timedelta(minutes=15 * step) for step in range(16 * 24 * 4 + 48)]
    for session_id, session in list(o.SESSIONS.items())[part::3]:
        owner = session["student_id"]
        for new_start in times:
            response = run(box, "reschedule_session", owner, "teen",
                           {"session_id": session_id, "new_datetime": new_start.isoformat()})
            expected = "ok" if o.reschedule_allowed(session_id, new_start) else "invalid_request"
            label = f"{session_id} -> {new_start.isoformat()}"
            check.expect(label, outcome(response), expected)
            if response["ok"]:
                check.expect(label + " returned start", response["data"]["session"]["start"], new_start.isoformat())
                box.store.reset()
    check.finish()


def test_reschedule_every_identity_every_session(box):
    check = Check("reschedule: identity x session")
    for cid, role in IDENTITIES:
        for session_id, session in [*o.SESSIONS.items(), ("S999", None)]:
            new_start = (o.ist(session["start"]) + timedelta(days=1)) if session else o.NOW + timedelta(days=2)
            response = run(box, "reschedule_session", cid, role, {"session_id": session_id, "new_datetime": new_start.isoformat()})
            if not o.valid_identity(cid, role):
                expected = "forbidden"
            elif session is None:
                expected = "not_found"
            elif not o.can_act(cid, role, session["student_id"]):
                expected = "forbidden"
            else:
                expected = "ok" if o.reschedule_allowed(session_id, new_start) else "invalid_request"
            check.expect(f"{role}:{cid!r} {session_id}", outcome(response), expected)
            if response["ok"]:
                box.store.reset()
    check.finish()


def free_slots(session_id: str, starts: dict, count: int) -> list:
    """Up to `count` times the oracle allows, an hour apart, searching the 30 days after now."""
    slots, moment = [], o.NOW + timedelta(hours=13)
    while len(slots) < count and moment < o.NOW + timedelta(days=30):
        if o.reschedule_allowed(session_id, moment, starts):
            slots.append(moment)
        moment += timedelta(hours=1)
    return slots


MOVABLE = [session_id for session_id in o.SESSIONS if free_slots(session_id, {}, 1)]


def test_monthly_limit_for_every_student_and_independence(box):
    check = Check("reschedule: monthly limit per student")
    movable = {}
    for session_id in MOVABLE:
        movable.setdefault(o.SESSIONS[session_id]["student_id"], []).append(session_id)
    for sid, session_ids in movable.items():
        box.store.reset()
        run(box, "escalate_to_coach", sid, "teen", {"student_id": sid, "reason": "other", "summary": "Not a reschedule."})
        run(box, "log_feedback", sid, "teen", {"student_id": sid, "text": "Not a reschedule either."})
        starts = {}
        for attempt in range(o.MONTHLY_LIMIT + 1):
            session_id = session_ids[attempt % len(session_ids)]
            slot = free_slots(session_id, starts, 1)[0]
            response = run(box, "reschedule_session", sid, "teen", {"session_id": session_id, "new_datetime": slot.isoformat()})
            expected = "ok" if attempt < o.MONTHLY_LIMIT else "invalid_request"
            check.expect(f"{sid} move {attempt + 1} ({session_id})", outcome(response), expected)
            if response["ok"]:
                starts[session_id] = slot.isoformat()
        for other_sid, other_ids in movable.items():
            if other_sid == sid:
                continue
            slot = free_slots(other_ids[0], starts, 1)[0]
            response = run(box, "reschedule_session", other_sid, "teen", {"session_id": other_ids[0], "new_datetime": slot.isoformat()})
            check.expect(f"{other_sid} unaffected by {sid}'s limit", outcome(response), "ok")
            break
    check.finish()


def test_moves_are_seen_by_later_clash_checks_and_listings(box):
    check = Check("reschedule: sequences of two moves")
    for first in MOVABLE:
        for second in MOVABLE:
            if first == second:
                continue
            a, b = o.SESSIONS[first], o.SESSIONS[second]
            if a["mentor_id"] != b["mentor_id"] and a["student_id"] != b["student_id"]:
                continue
            box.store.reset()
            slot = free_slots(first, {}, 1)[0]
            run(box, "reschedule_session", a["student_id"], "teen", {"session_id": first, "new_datetime": slot.isoformat()})
            starts = {first: slot.isoformat()}
            listed = run(box, "list_sessions", a["student_id"], "teen", {"student_id": a["student_id"]})["data"]["sessions"]
            check.expect(f"{first} listed at new time", next(s["start"] for s in listed if s["session_id"] == first), slot.isoformat())
            for target in (slot, o.ist(a["start"])):  # A's new slot is now taken; its old slot is now free
                response = run(box, "reschedule_session", b["student_id"], "teen", {"session_id": second, "new_datetime": target.isoformat()})
                expected = "ok" if o.reschedule_allowed(second, target, starts, moved=1 if a["student_id"] == b["student_id"] else 0) else "invalid_request"
                check.expect(f"after {first}->{slot:%m-%d %H:%M}, {second}->{target:%m-%d %H:%M}", outcome(response), expected)
                if response["ok"]:
                    break
    check.finish()


# ---- Other actions ------------------------------------------------------------------------------------

def test_escalate_and_feedback_every_identity_every_student(box):
    check = Check("escalate_to_coach / log_feedback: identity x student")
    issued = {"escalate_to_coach": [], "log_feedback": []}
    for tool, args in (("escalate_to_coach", {"reason": "other", "summary": "Please call us."}), ("log_feedback", {"text": "Thanks."})):
        for cid, role in IDENTITIES:
            for student_arg in STUDENT_ARGS:
                response = run(box, tool, cid, role, {"student_id": student_arg} | args)
                expected = expected_read(tool, cid, role, student_arg)
                check.expect(f"{tool} {role}:{cid!r} -> {student_arg!r}", outcome(response), expected)
                if response["ok"]:
                    record = response["data"]["task" if tool == "escalate_to_coach" else "feedback"]
                    issued[tool].append(record["task_id" if tool == "escalate_to_coach" else "feedback_id"])
                    check.expect(f"{tool} {student_arg} student", record["student_id"], normalise(student_arg))
                    if tool == "escalate_to_coach":
                        check.expect(f"{tool} {student_arg} coach", record["coach_id"], o.STUDENTS[normalise(student_arg)]["coach_id"])
    for tool, ids in issued.items():
        check.expect(f"{tool} ids unique", len(ids), len(set(ids)))
    log_lines = box.store.log_path.read_text(encoding="utf-8").splitlines()
    check.expect("one log line per successful action", len(log_lines), sum(len(ids) for ids in issued.values()))
    check.finish()


# ---- Malformed input ------------------------------------------------------------------------------------

BAD_VALUES = [None, "", "   ", 0, 1.5, True, [], ["ST001"], {}, {"id": "ST001"}]
FIELDS = {
    "list_students": {"name": "Ishaan"},
    "get_roadmap": {"student_id": "ST001"},
    "list_sessions": {"student_id": "ST001", "status": "upcoming"},
    "get_progress": {"student_id": "ST001", "from": "2026-11-01", "to": "2026-12-01"},
    "search_faqs": {"query": "refund policy"},
    "reschedule_session": {"session_id": "S001", "new_datetime": "2026-12-23T18:00:00+05:30"},
    "escalate_to_coach": {"student_id": "ST001", "reason": "other", "summary": "Please call."},
    "log_feedback": {"student_id": "ST001", "text": "Great session."},
}
OPTIONAL = {("list_students", "name"), ("get_roadmap", "student_id"), ("list_sessions", "student_id"),
            ("list_sessions", "status"), ("get_progress", "student_id"), ("get_progress", "from"), ("get_progress", "to")}


def test_every_argument_with_every_bad_value(box):
    check = Check("argument validation: tool x field x bad value")
    for tool, good in FIELDS.items():
        check.expect(f"{tool} good args", outcome(run(box, tool, "ST001", "teen", good)), "ok")
        box.store.reset()
        check.expect(f"{tool} extra arg", outcome(run(box, tool, "ST001", "teen", good | {"caller_id": "C01"})), "invalid_request")
        for field in good:
            missing = {k: v for k, v in good.items() if k != field}
            expected = "ok" if (tool, field) in OPTIONAL else "invalid_request"
            check.expect(f"{tool} without {field}", outcome(run(box, tool, "ST001", "teen", missing)), expected)
            box.store.reset()
            for bad in BAD_VALUES:
                expected = "ok" if bad is None and (tool, field) in OPTIONAL else "invalid_request"
                check.expect(f"{tool} {field}={bad!r}", outcome(run(box, tool, "ST001", "teen", good | {field: bad})), expected)
                box.store.reset()
    for field in ("summary", "text", "query", "reason"):
        tool = next(t for t, f in FIELDS.items() if field in f)
        too_long = {"summary": 2001, "text": 2001, "query": 301, "reason": 51}[field]
        check.expect(f"{tool} {field} too long", outcome(run(box, tool, "ST001", "teen", FIELDS[tool] | {field: "x" * too_long})), "invalid_request")
    for value in ["2026-12-23", "2026-12-23 18:00", "23/12/2026T18:00", "tomorrow T 6pm", "2026-12-23T25:00:00", 1798000000]:
        response = run(box, "reschedule_session", "ST001", "teen", {"session_id": "S001", "new_datetime": value})
        check.expect(f"new_datetime={value!r}", outcome(response), "invalid_request")
    check.finish()


def test_every_malformed_request_envelope(box):
    check = Check("request envelope")
    bodies = [None, [], "text", 5, {}, {"role": "teen"}, {"caller_id": "ST001"},
              {"caller_id": 1, "role": "teen"}, {"caller_id": "ST001", "role": None},
              {"caller_id": "ST001", "role": "teen", "args": []}, {"caller_id": "ST001", "role": "teen", "args": "x"}]
    for body in bodies:
        check.expect(f"body {body!r}", outcome(run(box, "list_students", None, None, body=body)), "invalid_request")
    check.expect("args null means no args", outcome(run(box, "list_students", None, None, body={"caller_id": "ST001", "role": "teen", "args": None})), "ok")
    for role in ["Teen", "TEEN", " teen", "student", "mentor", "admin", "system"]:
        check.expect(f"role {role!r}", outcome(run(box, "list_students", "ST001", role)), "forbidden")
    for tool in ["", "LIST_STUDENTS", "list_students ", "reset", "__init__", "call", "_authenticate", "describe"]:
        check.expect(f"tool {tool!r}", outcome(run(box, tool, "ST001", "teen")), "not_found")
    check.finish()


# ---- Privacy sweep ------------------------------------------------------------------------------------------

def test_no_family_response_ever_contains_a_secret_or_another_family(box):
    check = Check("privacy sweep over every family response")
    for cid, role in FAMILY_IDENTITIES:
        own = set(o.allowed_students(cid, role))
        others = [sid for sid in o.STUDENTS if sid not in own]
        foreign_names = [o.clean_name(o.STUDENTS[sid]["name"]) for sid in others]
        calls = [("list_students", {})] + [("search_faqs", {"query": q}) for q in ("refund", "discount", "escalation", "coach", "phone")]
        for sid in STUDENT_ARGS:
            calls += [("get_roadmap", {"student_id": sid}), ("get_progress", {"student_id": sid})]
            calls += [("list_sessions", {"student_id": sid} | ({"status": s} if s else {})) for s in (None, "upcoming", "past")]
        calls += [(tool, {}) for tool in ("get_roadmap", "list_sessions", "get_progress")]
        for tool, args in calls:
            text = json.dumps(run(box, tool, cid, role, args), ensure_ascii=False)
            label = f"{role}:{cid} {tool} {args}"
            check.expect(label + " secrets", [s for s in o.SECRETS if s in text], [])
            check.expect(label + " other families' names", [n for n in foreign_names if n in text], [])
            asked = normalise(args.get("student_id", ""))
            check.expect(label + " other families' ids", [s for s in others if s in text and s != asked], [])
            check.expect(label + " internal fields", [f for f in ("internal_note", "phone", "email", "parent_ids") if f in text], [])
    check.finish()


# ---- Persistence ---------------------------------------------------------------------------------------------------

def test_restart_replays_and_reset_restores_after_many_actions(box):
    check = Check("restart and reset")
    starts = {}
    for session_id in MOVABLE[:8]:
        slot = free_slots(session_id, starts, 1)[0]
        owner = o.SESSIONS[session_id]["student_id"]
        if run(box, "reschedule_session", owner, "teen", {"session_id": session_id, "new_datetime": slot.isoformat()})["ok"]:
            starts[session_id] = slot.isoformat()
    for sid in list(o.STUDENTS)[:5]:
        run(box, "escalate_to_coach", sid, "teen", {"student_id": sid, "reason": "other", "summary": "x"})
        run(box, "log_feedback", sid, "teen", {"student_id": sid, "text": "y"})
    restarted = Toolbox(DataStore(box.store.data_dir, box.store.log_path))
    for sid in o.STUDENTS:
        check.expect(f"{sid} sessions after restart",
                     run(restarted, "list_sessions", sid, "teen", {"student_id": sid})["data"]["sessions"],
                     o.expected_sessions(sid, None, starts))
    check.expect("ids continue after restart",
                 run(restarted, "log_feedback", "ST001", "teen", {"student_id": "ST001", "text": "z"})["data"]["feedback"]["feedback_id"], "FB-0006")
    restarted.store.reset()
    for sid in o.STUDENTS:
        check.expect(f"{sid} sessions after reset",
                     run(restarted, "list_sessions", sid, "teen", {"student_id": sid})["data"]["sessions"],
                     o.expected_sessions(sid, None))
    check.expect("ids restart after reset",
                 run(restarted, "escalate_to_coach", "ST001", "teen", {"student_id": "ST001", "reason": "o", "summary": "s"})["data"]["task"]["task_id"], "T-0001")
    check.finish()


def test_tool_catalogue(box):
    check = Check("GET /tools catalogue")
    catalogue = box.describe()
    check.expect("tool names", [t["name"] for t in catalogue["tools"]], list(FIELDS))
    for tool in catalogue["tools"]:
        schema = tool["input_schema"]
        check.expect(f"{tool['name']} closed schema", schema.get("additionalProperties"), False)
        check.expect(f"{tool['name']} properties", set(schema["properties"]), set(FIELDS[tool["name"]]))
        check.expect(f"{tool['name']} required", set(schema.get("required", [])),
                     {f for f in FIELDS[tool["name"]] if (tool["name"], f) not in OPTIONAL})
        for name, prop in schema["properties"].items():
            check.expect(f"{tool['name']}.{name} described", bool(prop.get("description")), True)
        check.expect(f"{tool['name']} description length", len(tool["description"]) > 80, True)
    check.expect("error codes", set(catalogue["error_codes"]), {"forbidden", "not_found", "invalid_request", "needs_clarification"})
    check.finish()
