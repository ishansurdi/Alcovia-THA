"""The eight tools. Every call goes through Toolbox.call, which checks who is calling before any tool runs."""
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from pydantic import ValidationError

from app import schemas
from app.dates import parse_datetime, to_ist
from app.policy import MAX_DAYS_AHEAD, MAX_RESCHEDULES_PER_MONTH, RESCHEDULE_NOTICE, in_session_hours, in_winter_break
from app.store import DataStore

ERROR_CODES = {
    "forbidden": "The caller may not see this student or take this action. Do not retry with other IDs.",
    "not_found": "The ID or the information asked for does not exist. Tell the user rather than guessing.",
    "invalid_request": "The arguments are wrong, or the action breaks a programme rule. The message says which; fix it or explain it to the user.",
    "needs_clarification": "More than one answer is possible. Ask the user which one they mean, then call again.",
}

STOPWORDS = {
    "a", "about", "all", "an", "and", "any", "are", "at", "be", "by", "can", "could", "did", "do", "does",
    "for", "from", "get", "give", "have", "how", "i", "if", "in", "is", "it", "know", "like", "me", "my",
    "need", "of", "on", "or", "our", "please", "should", "so", "tell", "that", "the", "there", "this", "to",
    "us", "want", "we", "what", "when", "where", "who", "why", "will", "with", "would", "you", "your",
}


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Caller:
    id: str
    role: str


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[schemas.ToolArgs]


TOOLS = [
    ToolSpec(
        "list_students",
        "List the students the caller can act for: a teen gets themself, a parent their children, a coach their "
        "assigned students. Call this first to turn a name ('my son', 'Tara') into a student_id. "
        "Returns ID, name, grade, coach_id and status ('active' or 'paused').",
        schemas.ListStudentsArgs,
    ),
    ToolSpec(
        "get_roadmap",
        "Get a student's roadmap: goals, each split into milestones with status (done, in_progress, not_started) and due date. "
        "Use for 'what is left on the roadmap?'. updated_at says when the roadmap was last edited, so mention it if the "
        "question is about recent progress. If 'warnings' is present, the data conflicts: tell the user instead of "
        "stating the status as fact. not_found means no roadmap has been created yet.",
        schemas.GetRoadmapArgs,
    ),
    ToolSpec(
        "list_sessions",
        "List a student's mentor sessions, earliest first, with times in IST. Use status 'upcoming' for "
        "'when is my next session?' and to find the session_id before reschedule_session. Each session has a status "
        "(scheduled, completed, cancelled) and a summary written for the family (null if none).",
        schemas.ListSessionsArgs,
    ),
    ToolSpec(
        "get_progress",
        "Get the progress entries coaches logged for a student, earliest first, optionally between two dates "
        "(both inclusive). An empty list means nothing was logged in that range, not that nothing happened.",
        schemas.GetProgressArgs,
    ),
    ToolSpec(
        "search_faqs",
        "Search the programme FAQ for policies and general questions (rescheduling rules, refunds, payments, "
        "workshops, winter break, contacting the coach). Returns up to 3 entries, best match first, each with the "
        "date it was last updated. Answer only from the returned text. not_found means the FAQ does not cover it: "
        "say so, and offer escalate_to_coach.",
        schemas.SearchFaqsArgs,
    ),
    ToolSpec(
        "reschedule_session",
        "Move a scheduled session to a new start time. This changes the family's real calendar: only call it once "
        "the user has confirmed the exact new date and time. Refused (invalid_request) if the session is not "
        "scheduled, starts in less than 12 hours, the new time is less than 12 hours away or falls in the winter "
        "break (30 Dec - 3 Jan), it is outside 8 AM - 10 PM IST or over 90 days ahead, the student or mentor already has a session then, the student already rescheduled "
        "3 sessions this month, or the student's programme is paused. Returns the updated session.",
        schemas.RescheduleSessionArgs,
    ),
    ToolSpec(
        "escalate_to_coach",
        "Create a task for the student's own coach, for anything the assistant cannot do or should not decide: "
        "mentor changes, wellbeing worries, complaints that need a person, schedule problems the rules block, or "
        "questions the FAQ does not answer. Sends nothing by itself; the coach sees the task. Returns the task "
        "with its ID and the coach it went to.",
        schemas.EscalateToCoachArgs,
    ),
    ToolSpec(
        "log_feedback",
        "Record feedback or a complaint about the programme (a workshop, a session, the app) for a student. Use when "
        "the user wants their opinion on record; use escalate_to_coach instead if they need someone to act.",
        schemas.LogFeedbackArgs,
    ),
]


class Toolbox:
    def __init__(self, store: DataStore):
        self.store = store
        self.specs = {spec.name: spec for spec in TOOLS}

    def describe(self) -> dict:
        tools = [
            {"name": spec.name, "description": spec.description, "input_schema": spec.args_model.model_json_schema()}
            for spec in TOOLS
        ]
        return {"tools": tools, "error_codes": ERROR_CODES}

    def call(self, tool_name: str, body) -> dict:
        """Run one tool call and wrap the outcome in the {ok, data} or {ok, error} envelope."""
        try:
            spec = self.specs.get(tool_name)
            if spec is None:
                raise ToolError("not_found", f"There is no tool called '{tool_name}'.")
            request = schemas.ToolRequest.model_validate(body)
            caller = self._authenticate(request.caller_id, request.role)
            args = spec.args_model.model_validate(request.args or {})
            return {"ok": True, "data": getattr(self, spec.name)(caller, args)}
        except ValidationError as error:
            problems = "; ".join(f"{'.'.join(map(str, issue['loc'])) or 'request'}: {issue['msg']}" for issue in error.errors())
            return self._error("invalid_request", problems)
        except ToolError as error:
            return self._error(error.code, error.message)

    # ---- Tools ---------------------------------------------------------------

    def list_students(self, caller: Caller, args: schemas.ListStudentsArgs) -> dict:
        students = self._students_of(caller)
        if args.name:
            students = [student for student in students if args.name.casefold() in student["name"].casefold()]
        return {"students": [self._student_view(student) for student in students]}

    def get_roadmap(self, caller: Caller, args: schemas.GetRoadmapArgs) -> dict:
        student = self._resolve_student(caller, args.student_id)
        roadmap = self.store.roadmaps.get(student["student_id"])
        if roadmap is None:
            raise ToolError("not_found", f"No roadmap has been created for {student['name']} yet (joined {student['joined_on']}).")
        return roadmap

    def list_sessions(self, caller: Caller, args: schemas.ListSessionsArgs) -> dict:
        student = self._resolve_student(caller, args.student_id)
        sessions = [session for session in self.store.sessions.values() if session["student_id"] == student["student_id"]]
        if args.status == "upcoming":
            sessions = [session for session in sessions if session["status"] == "scheduled" and self._start(session) > self.store.now]
        elif args.status == "past":
            sessions = [session for session in sessions if self._start(session) <= self.store.now]
        sessions.sort(key=self._start)
        return {"sessions": [self._session_view(session) for session in sessions]}

    def get_progress(self, caller: Caller, args: schemas.GetProgressArgs) -> dict:
        student = self._resolve_student(caller, args.student_id)
        start, end = args.from_ or date.min, args.to or date.max
        if start > end:
            raise ToolError("invalid_request", "'from' is after 'to'.")
        entries = [
            {key: log[key] for key in ("log_id", "student_id", "date", "text")}
            for log in self.store.progress_logs
            if log["student_id"] == student["student_id"] and start <= date.fromisoformat(log["date"]) <= end
        ]
        entries.sort(key=lambda entry: entry["date"])
        return {"entries": entries}

    def search_faqs(self, caller: Caller, args: schemas.SearchFaqsArgs) -> dict:
        query = self._terms(args.query)
        if not query:
            raise ToolError("invalid_request", "The query has no searchable words. Describe the topic, for example 'refund policy'.")
        matches = []
        for faq in self.store.faqs:
            if faq["audience"] != "all" and caller.role != "coach":
                continue
            question, answer = self._terms(faq["question"]), self._terms(faq["answer"])
            # Relevant only if it shares two words with the query or covers half of it; question words rank double.
            shared = len(query & (question | answer))
            if shared >= 2 or shared * 2 >= len(query):
                matches.append((2 * len(query & question) + len(query & answer), faq))
        if not matches:
            raise ToolError("not_found", "No FAQ entry answers this question.")
        matches.sort(key=lambda match: (-match[0], match[1]["faq_id"]))
        results = [{key: faq[key] for key in ("faq_id", "question", "answer", "updated_at")} for _, faq in matches[:3]]
        return {"results": results}

    def reschedule_session(self, caller: Caller, args: schemas.RescheduleSessionArgs) -> dict:
        session = self.store.sessions.get(args.session_id)
        if session is None:
            raise ToolError("not_found", f"There is no session {args.session_id}.")
        student = self._resolve_student(caller, session["student_id"])
        new_start = to_ist(args.new_datetime)
        self._check_reschedule(session, student, new_start)

        result = {"session_id": session["session_id"], "student_id": student["student_id"],
                  "old_start": session["start"], "new_start": new_start.isoformat()}
        self.store.record_action("reschedule_session", caller.id, caller.role, args.model_dump(mode="json"), result)
        return {"session": self._session_view(session)}

    def escalate_to_coach(self, caller: Caller, args: schemas.EscalateToCoachArgs) -> dict:
        student = self._resolve_student(caller, args.student_id)
        task = {
            "task_id": f"T-{self.store.count_actions('escalate_to_coach') + 1:04d}",
            "student_id": student["student_id"],
            "coach_id": student["coach_id"],
            "reason": args.reason,
        }
        self.store.record_action("escalate_to_coach", caller.id, caller.role, args.model_dump(mode="json"), task)
        return {"task": task}

    def log_feedback(self, caller: Caller, args: schemas.LogFeedbackArgs) -> dict:
        student = self._resolve_student(caller, args.student_id)
        feedback = {"feedback_id": f"FB-{self.store.count_actions('log_feedback') + 1:04d}", "student_id": student["student_id"]}
        self.store.record_action("log_feedback", caller.id, caller.role, args.model_dump(mode="json"), feedback)
        return {"feedback": feedback}

    # ---- Access rules: the only place that decides who may see what ------------

    def _authenticate(self, caller_id: str, role: str) -> Caller:
        directory = {"teen": self.store.students, "parent": self.store.parents, "coach": self.store.coaches}.get(role)
        if directory is None or caller_id not in directory:
            raise ToolError("forbidden", "The caller is not a known teen, parent or coach.")
        return Caller(caller_id, role)

    def _students_of(self, caller: Caller) -> list[dict]:
        return [student for student in self.store.students.values() if self._can_act_for(caller, student)]

    @staticmethod
    def _can_act_for(caller: Caller, student: dict) -> bool:
        if caller.role == "teen":
            return student["student_id"] == caller.id
        if caller.role == "parent":
            return caller.id in student["parent_ids"]
        return student["coach_id"] == caller.id

    def _resolve_student(self, caller: Caller, student_id: str | None) -> dict:
        """Return the student the call is about, or refuse. A missing ID is filled in only when there is one choice."""
        if student_id is None:
            students = self._students_of(caller)
            if len(students) == 1:
                return students[0]
            names = ", ".join(f"{student['name']} ({student['student_id']})" for student in students)
            raise ToolError("needs_clarification", f"Which student? Pass student_id. Options: {names or 'none'}.")
        student = self.store.students.get(student_id)
        if student is None:
            raise ToolError("not_found", f"There is no student {student_id}.")
        if not self._can_act_for(caller, student):
            raise ToolError("forbidden", f"{student_id} is not a student this caller can act for.")
        return student

    # ---- Programme rules for rescheduling ------------------------------------------

    def _check_reschedule(self, session: dict, student: dict, new_start: datetime) -> None:
        now = self.store.now
        old_start = self._start(session)
        if student["status"] != "active":
            raise ToolError("invalid_request", f"{student['name']}'s programme is {student['status']}; sessions cannot be moved. Escalate to the coach.")
        if session["status"] != "scheduled":
            raise ToolError("invalid_request", f"Session {session['session_id']} is {session['status']}, so it cannot be moved.")
        if old_start <= now:
            raise ToolError("invalid_request", f"Session {session['session_id']} has already started or taken place.")
        if old_start - now < RESCHEDULE_NOTICE:
            raise ToolError("invalid_request", "Sessions can only be moved with at least 12 hours' notice (FAQ F017). Escalate to the coach instead.")
        if new_start - now < RESCHEDULE_NOTICE:
            raise ToolError("invalid_request", "The new time must be at least 12 hours from now.")
        if new_start == old_start:
            raise ToolError("invalid_request", "The session is already at that time.")
        if in_winter_break(new_start.date()):
            raise ToolError("invalid_request", "No sessions run during the winter break, 30 December to 3 January (FAQ F016).")
        if not in_session_hours(new_start, new_start + timedelta(minutes=session["duration_min"])):
            raise ToolError("invalid_request", "Sessions must start at 8 AM IST or later and end by 10 PM IST.")
        if new_start - now > timedelta(days=MAX_DAYS_AHEAD):
            raise ToolError("invalid_request", f"Sessions can be moved to at most {MAX_DAYS_AHEAD} days from now. Check the year.")
        clash = self._find_clash(session, new_start)
        if clash:
            raise ToolError("invalid_request", f"The {clash} already has a session at that time. Choose another time.")
        moved = sum(1 for action in self.store.actions
                    if action["tool"] == "reschedule_session" and action["result"]["student_id"] == student["student_id"]
                    and parse_datetime(action["at"]).strftime("%Y-%m") == now.strftime("%Y-%m"))
        if moved >= MAX_RESCHEDULES_PER_MONTH:
            raise ToolError("invalid_request", f"{student['name']} has already rescheduled {moved} sessions this month, the limit (FAQ F017).")

    def _find_clash(self, session: dict, new_start: datetime) -> str | None:
        """Return 'student' or 'mentor' if either already has an overlapping active session."""
        new_end = new_start + timedelta(minutes=session["duration_min"])
        for other in self.store.sessions.values():
            if other is session or other["status"] == "cancelled":
                continue
            other_start = self._start(other)
            overlaps = new_start < other_start + timedelta(minutes=other["duration_min"]) and other_start < new_end
            if overlaps and other["student_id"] == session["student_id"]:
                return "student"
            if overlaps and other["mentor_id"] == session["mentor_id"]:
                return "mentor"
        return None

    # ---- Output shapes ------------------------------------------------------------------

    @staticmethod
    def _student_view(student: dict) -> dict:
        return {key: student[key] for key in ("student_id", "name", "grade", "coach_id", "status")}

    @staticmethod
    def _session_view(session: dict) -> dict:
        """Never includes internal_note: it is private, and its free text could carry instructions to the model."""
        view = {key: session[key] for key in ("session_id", "student_id", "type", "mentor_name", "start", "duration_min", "status")}
        view["summary"] = session["summary_for_family"] or None
        return view

    @staticmethod
    def _start(session: dict) -> datetime:
        return parse_datetime(session["start"])

    @staticmethod
    def _terms(text: str) -> set[str]:
        """Lower-case content words, with a plural 's' removed so 'sessions' matches 'session'."""
        words = re.findall(r"[a-z0-9]+", text.lower())
        return {word[:-1] if word.endswith("s") and len(word) > 3 else word for word in words if word not in STOPWORDS}

    @staticmethod
    def _error(code: str, message: str) -> dict:
        return {"ok": False, "error": {"code": code, "message": message}}
