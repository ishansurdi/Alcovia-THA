"""Actions follow the programme rules, are logged, are visible to later calls, and survive a restart."""
import json

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.store import DataStore
from tests.conftest import error_code


def reschedule(call, session_id, new_datetime, caller_id="ST001", role="teen"):
    return call("reschedule_session", caller_id, role, {"session_id": session_id, "new_datetime": new_datetime})


def start_of(call, session_id, caller_id="ST001", role="teen"):
    sessions = call("list_sessions", caller_id, role)["data"]["sessions"]
    return next(s["start"] for s in sessions if s["session_id"] == session_id)


def test_reschedule_is_visible_logged_and_survives_restart(call, paths):
    response = reschedule(call, "S001", "2026-12-23T18:00:00+05:30")
    assert response["data"]["session"]["start"] == "2026-12-23T18:00:00+05:30"
    assert start_of(call, "S001") == "2026-12-23T18:00:00+05:30"

    _, log_path = paths
    entry = json.loads(log_path.read_text(encoding="utf-8").splitlines()[0])
    assert entry["result"]["old_start"] == "2026-12-22T18:00:00+05:30"

    restarted = TestClient(create_app(DataStore(*paths)))
    body = {"caller_id": "ST001", "role": "teen", "args": {}}
    sessions = restarted.post("/tools/list_sessions", json=body).json()["data"]["sessions"]
    assert next(s["start"] for s in sessions if s["session_id"] == "S001") == "2026-12-23T18:00:00+05:30"


def test_utc_and_naive_times_are_read_as_the_same_moment(call):
    assert reschedule(call, "S001", "2026-12-23T12:30:00Z")["data"]["session"]["start"] == "2026-12-23T18:00:00+05:30"
    assert reschedule(call, "S016", "2027-01-06T17:30:00")["data"]["session"]["start"] == "2027-01-06T17:30:00+05:30"


@pytest.mark.parametrize("session_id, new_datetime, caller_id, role, reason", [
    ("S007", "2026-12-24T17:00:00+05:30", "ST007", "teen", "12 hours' notice"),   # starts 1.5 h from now
    ("S009", "2026-12-24T17:00:00+05:30", "P005", "parent", "cancelled"),
    ("S006", "2026-12-24T17:00:00+05:30", "ST002", "teen", "completed"),
    ("S013", "2026-12-24T17:00:00+05:30", "ST001", "teen", "completed"),
    ("S001", "2026-12-21T15:00:00+05:30", "ST001", "teen", "12 hours from now"),  # new time too soon
    ("S001", "2026-12-20T18:00:00+05:30", "ST001", "teen", "12 hours from now"),  # new time in the past
    ("S001", "2026-12-31T17:00:00+05:30", "ST001", "teen", "winter break"),
    ("S001", "2027-01-03T23:00:00+05:30", "ST001", "teen", "winter break"),
    ("S001", "2026-12-28T07:59:00+05:30", "ST001", "teen", "8 AM"),
    ("S001", "2026-12-28T21:16:00+05:30", "ST001", "teen", "10 PM"),           # would end at 22:01
    ("S001", "2026-12-29T23:30:00+05:30", "ST001", "teen", "10 PM"),           # would run into the winter break
    ("S001", "2036-12-28T17:00:00+05:30", "ST001", "teen", "90 days"),         # mistyped year
    ("S001", "2026-12-22T18:00:00+05:30", "ST001", "teen", "already at that time"),
    ("S001", "2026-12-26T16:20:00+05:30", "ST001", "teen", "mentor"),   # overlaps S002, same mentor M01
    ("S016", "2026-12-22T18:30:00+05:30", "ST001", "teen", "student"),  # overlaps the student's own S001
])
def test_reschedule_refusals(call, paths, session_id, new_datetime, caller_id, role, reason):
    response = reschedule(call, session_id, new_datetime, caller_id, role)
    assert error_code(response) == "invalid_request"
    assert reason in response["error"]["message"]
    assert paths[1].read_text(encoding="utf-8") == ""


@pytest.mark.parametrize("new_datetime", ["2026-12-28", "next Tuesday at 5", "2026-13-01T10:00:00", 1798000000])
def test_reschedule_needs_an_exact_valid_time(call, new_datetime):
    assert error_code(reschedule(call, "S001", new_datetime)) == "invalid_request"


@pytest.mark.parametrize("new_datetime", ["2026-12-28T08:00:00+05:30", "2026-12-28T21:15:00+05:30"])
def test_first_and_last_slots_of_the_day_are_allowed(call, new_datetime):
    assert reschedule(call, "S001", new_datetime)["ok"]


def test_unknown_session_is_not_found(call):
    assert error_code(reschedule(call, "S999", "2026-12-28T17:00:00+05:30")) == "not_found"


def test_cancelled_session_does_not_block_its_slot(call):
    # S009 (cancelled) held this student's 2026-12-23 18:00 slot; S028 can take it.
    assert reschedule(call, "S028", "2026-12-23T18:00:00+05:30", "P005", "parent")["ok"]


def test_monthly_reschedule_limit(call):
    for new_time in ("2026-12-23T18:00:00+05:30", "2026-12-24T18:00:00+05:30", "2026-12-25T20:00:00+05:30"):
        assert reschedule(call, "S001", new_time)["ok"]
    response = reschedule(call, "S016", "2027-01-06T17:30:00+05:30")
    assert error_code(response) == "invalid_request" and "this month" in response["error"]["message"]


def test_limit_is_per_student_not_per_family(call):
    for new_time in ("2026-12-28T10:00:00+05:30", "2026-12-28T11:00:00+05:30", "2026-12-28T12:00:00+05:30"):
        assert reschedule(call, "S002", new_time, "P004", "parent")["ok"]
    assert reschedule(call, "S003", "2026-12-28T16:00:00+05:30", "P004", "parent")["ok"]  # sibling ST006


def test_escalation_goes_to_that_students_own_coach(call):
    # ST005 and ST006 are siblings with different coaches.
    to_c01 = call("escalate_to_coach", "P004", "parent", {"student_id": "ST005", "reason": "wellbeing", "summary": "Kabir is stressed."})
    to_c02 = call("escalate_to_coach", "P004", "parent", {"student_id": "ST006", "reason": "wellbeing", "summary": "Anaya is stressed."})
    assert to_c01["data"]["task"]["coach_id"] == "C01"
    assert to_c02["data"]["task"]["coach_id"] == "C02"
    assert to_c01["data"]["task"]["task_id"] != to_c02["data"]["task"]["task_id"]


@pytest.mark.parametrize("args", [
    {"student_id": "ST001", "reason": "other", "summary": "   "},
    {"student_id": "ST001", "reason": "", "summary": "Needs help."},
    {"student_id": "ST001", "summary": "Needs help."},
    {"reason": "other", "summary": "Needs help."},  # actions always name the student
])
def test_escalation_needs_complete_arguments(call, args):
    assert error_code(call("escalate_to_coach", "ST001", "teen", args)) == "invalid_request"


def test_feedback_is_logged_with_unique_ids(call, paths):
    first = call("log_feedback", "ST010", "teen", {"student_id": "ST010", "text": "Workshop was too fast."})
    second = call("log_feedback", "P010", "parent", {"student_id": "ST010", "text": "Agree with my daughter."})
    assert first["data"]["feedback"]["feedback_id"] != second["data"]["feedback"]["feedback_id"]
    assert len(paths[1].read_text(encoding="utf-8").splitlines()) == 2


def test_feedback_needs_text(call):
    assert error_code(call("log_feedback", "ST010", "teen", {"student_id": "ST010", "text": ""})) == "invalid_request"


def test_paused_student_cannot_reschedule_but_can_escalate(call):
    # ST013's programme is paused: the family can still reach the coach, but sessions cannot be moved.
    assert call("escalate_to_coach", "P013", "parent", {"student_id": "ST013", "reason": "other", "summary": "When can we resume?"})["ok"]
    response = reschedule(call, "S061", "2026-12-28T17:00:00+05:30", "C03", "coach")
    assert error_code(response) == "invalid_request" and "paused" in response["error"]["message"]


def test_reset_restores_data_and_clears_log(client, call, paths):
    reschedule(call, "S001", "2026-12-23T18:00:00+05:30")
    call("log_feedback", "ST001", "teen", {"student_id": "ST001", "text": "Great."})
    assert client.post("/reset").json()["ok"]
    assert start_of(call, "S001") == "2026-12-22T18:00:00+05:30"
    assert paths[1].read_text(encoding="utf-8") == ""
    assert call("log_feedback", "ST001", "teen", {"student_id": "ST001", "text": "Again."})["data"]["feedback"]["feedback_id"] == "FB-0001"
