"""Builds updated_data/ from the raw files in data/.

The raw files are never edited and no record is deleted. Problems are fixed or
marked in the copy, and every change is listed in updated_data/changes.json.

Run on its own with:  python -m app.data_cleaner
"""
import json
import re
from pathlib import Path

from app.dates import parse_date, parse_datetime
from app.policy import in_winter_break

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data"
CLEAN_DIR = ROOT / "updated_data"

# The field that identifies a record in each file, used in the change list.
ID_FIELDS = {
    "students": "student_id",
    "parents": "parent_id",
    "coaches": "coach_id",
    "sessions": "session_id",
    "progress_logs": "log_id",
    "roadmaps": "student_id",
    "faqs": "faq_id",
}

# Fixes that come from reading one specific record, not from a general rule:
# (file, record id, field, new value, reason)
RECORD_FIXES = [
    (
        "sessions", "S006", "status", "completed",
        "Start time has passed and the internal note says the session happened but the sheet was not updated.",
    ),
    (
        "roadmaps", "ST002", "warnings",
        ["Milestone ST002-G1-M2 'Build the first prototype' is marked done, but progress log L057 "
         "(2026-12-18, after this roadmap was updated) says it is still pending. Confirm with the coach."],
        "The roadmap and a later progress log disagree, so the status cannot be stated as fact.",
    ),
]


class DataCleaner:
    def __init__(self, raw_dir: Path = RAW_DIR, out_dir: Path = CLEAN_DIR):
        self.raw_dir = raw_dir
        self.out_dir = out_dir
        self.changes: list[dict] = []

    def run(self) -> list[dict]:
        """Clean every file, write the results to out_dir and return the list of changes."""
        data = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in sorted(self.raw_dir.glob("*.json"))}
        self.changes = []

        self._clean_students(data["students"])
        self._clean_sessions(data["sessions"])
        self._clean_progress_logs(data["progress_logs"])
        self._clean_faqs(data["faqs"])
        self._apply_record_fixes(data)

        self.out_dir.mkdir(parents=True, exist_ok=True)
        data["changes"] = self.changes
        for name, content in data.items():
            (self.out_dir / f"{name}.json").write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return self.changes

    def _set(self, file: str, record: dict, field: str, value, reason: str) -> None:
        """Set a field on a record and note the change, if the value really changes."""
        old = record.get(field)
        if old == value:
            return
        record[field] = value
        self.changes.append({"file": file, "record": record[ID_FIELDS[file]], "field": field, "old": old, "new": value, "reason": reason})

    def _clean_students(self, students: list[dict]) -> None:
        for student in students:
            name = " ".join(word[:1].upper() + word[1:] for word in student["name"].split())
            self._set("students", student, "name", name, "Removed stray spaces and capitalised the name.")

    def _clean_sessions(self, sessions: list[dict]) -> None:
        seen = set()
        for session in sessions:
            if session["session_id"] in seen:
                self._set("sessions", session, "is_duplicate", True,
                          "Repeats an earlier record with the same session_id. Kept, but ignored by the tools.")
            seen.add(session["session_id"])

            start = parse_datetime(session["start"])
            self._set("sessions", session, "start", start.isoformat(), "Converted to IST so every time uses one timezone.")

            for field in ("internal_note", "summary_for_family"):
                if session[field] is None:
                    self._set("sessions", session, field, "", "Empty note was null; made empty text like the other records.")

            if session["status"] == "scheduled" and in_winter_break(start.date()):
                self._set("sessions", session, "warnings", ["Falls in the winter break (30 Dec - 3 Jan, FAQ F016)."],
                          "Booked on a date when the FAQ says no sessions run. Left as booked; needs a human to confirm.")

    def _clean_progress_logs(self, logs: list[dict]) -> None:
        for log in logs:
            self._set("progress_logs", log, "student_id", log["student_id"].strip().upper(), "Student IDs are upper case everywhere else.")
            self._set("progress_logs", log, "date", parse_date(log["date"]).isoformat(), "Converted DD/MM/YYYY to YYYY-MM-DD.")

    def _clean_faqs(self, faqs: list[dict]) -> None:
        """When the same question appears twice, the most recently updated answer is the current policy."""
        newest_by_question: dict[str, str] = {}
        for faq in sorted(faqs, key=lambda entry: entry["updated_at"], reverse=True):
            question = re.sub(r"[^a-z0-9 ]", "", faq["question"].lower())
            if question in newest_by_question:
                newer_id = newest_by_question[question]
                self._set("faqs", faq, "superseded_by", newer_id, f"Same question as {newer_id}, which was updated more recently.")
            else:
                newest_by_question[question] = faq["faq_id"]

    def _apply_record_fixes(self, data: dict) -> None:
        for file, record_id, field, value, reason in RECORD_FIXES:
            record = next(row for row in data[file] if row[ID_FIELDS[file]] == record_id)
            self._set(file, record, field, value, reason)


if __name__ == "__main__":
    changes = DataCleaner().run()
    print(f"Wrote {CLEAN_DIR} with {len(changes)} changes (see changes.json).")
