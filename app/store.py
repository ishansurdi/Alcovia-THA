"""In-memory view of updated_data/ plus the append-only action log."""
import json
from pathlib import Path

from app.data_cleaner import CLEAN_DIR, ROOT
from app.dates import parse_datetime

ACTION_LOG = ROOT / "actions_log.jsonl"


class DataStore:
    def __init__(self, data_dir: Path = CLEAN_DIR, log_path: Path = ACTION_LOG):
        self.data_dir = data_dir
        self.log_path = log_path
        self.log_path.touch()  # the log always exists, even before the first action
        self.load()

    def load(self) -> None:
        """Read the cleaned files, then replay the action log so earlier actions survive a restart."""
        self.now = parse_datetime(self._read("meta")["now"])
        self.students = {row["student_id"]: row for row in self._read("students")}
        self.parents = {row["parent_id"]: row for row in self._read("parents")}
        self.coaches = {row["coach_id"]: row for row in self._read("coaches")}
        self.sessions = {row["session_id"]: row for row in self._read("sessions") if not row.get("is_duplicate")}
        self.roadmaps = {row["student_id"]: row for row in self._read("roadmaps")}
        self.progress_logs = self._read("progress_logs")
        self.faqs = [row for row in self._read("faqs") if not row.get("superseded_by")]

        self.actions: list[dict] = []
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            self._apply(json.loads(line))

    def reset(self) -> None:
        """Clear the action log and go back to the original data."""
        self.log_path.write_text("", encoding="utf-8")
        self.load()

    def record_action(self, tool: str, caller_id: str, role: str, args: dict, result: dict) -> None:
        """Append a successful action to the log and apply its effect. This is the only way data changes."""
        entry = {"tool": tool, "at": self.now.isoformat(), "caller_id": caller_id, "role": role, "args": args, "result": result}
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self._apply(entry)

    def count_actions(self, tool: str) -> int:
        return sum(1 for action in self.actions if action["tool"] == tool)

    def _apply(self, entry: dict) -> None:
        self.actions.append(entry)
        if entry["tool"] == "reschedule_session":
            self.sessions[entry["result"]["session_id"]]["start"] = entry["result"]["new_start"]

    def _read(self, name: str):
        return json.loads((self.data_dir / f"{name}.json").read_text(encoding="utf-8"))
