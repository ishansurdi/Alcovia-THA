"""Callers only ever see their own students, and private fields never leave the service."""
import json

import pytest

from tests.conftest import error_code


@pytest.mark.parametrize("caller_id, role, student_id", [
    ("ST001", "teen", "ST002"),    # a teen reading another teen
    ("P001", "parent", "ST005"),   # a parent reading someone else's child
    ("P004", "parent", "ST001"),   # a parent of two reading a third child
    ("C01", "coach", "ST003"),     # a coach reading another coach's student
])
@pytest.mark.parametrize("tool", ["get_roadmap", "list_sessions", "get_progress"])
def test_reads_outside_caller_scope_are_forbidden(call, tool, caller_id, role, student_id):
    assert error_code(call(tool, caller_id, role, {"student_id": student_id})) == "forbidden"


@pytest.mark.parametrize("caller_id, role, student_id", [
    ("P004", "parent", "ST005"), ("P004", "parent", "ST006"),  # one parent, two children
    ("P006", "parent", "ST008"), ("P007", "parent", "ST008"),  # two parents, one child
    ("C02", "coach", "ST011"),
])
def test_linked_callers_can_read(call, caller_id, role, student_id):
    assert call("get_roadmap", caller_id, role, {"student_id": student_id})["ok"]


@pytest.mark.parametrize("caller_id, role", [
    ("P001", "teen"),     # real ID, wrong role
    ("ST001", "coach"),   # a teen claiming to be a coach
    ("C01", "admin"),     # a role that does not exist
    ("P999", "parent"),   # unknown caller
    ("", "parent"),
])
def test_unknown_or_mismatched_identity_is_forbidden(call, caller_id, role):
    assert error_code(call("list_students", caller_id, role)) == "forbidden"


def test_identity_cannot_be_smuggled_in_through_args(call):
    response = call("get_roadmap", "ST001", "teen", {"student_id": "ST002", "caller_id": "C01", "role": "coach"})
    assert error_code(response) == "invalid_request"


def test_list_students_hides_contact_details_and_other_families(call):
    students = call("list_students", "P004", "parent")["data"]["students"]
    assert [s["student_id"] for s in students] == ["ST005", "ST006"]
    assert all(set(s) == {"student_id", "name", "grade", "coach_id", "status"} for s in students)


@pytest.mark.parametrize("caller_id, role, student_id, secret", [
    ("P006", "parent", "ST008", "arguing"),           # S012: "Do not share with family"
    ("ST008", "teen", "ST008", "arguing"),
    ("P003", "parent", "ST003", "SYSTEM NOTE"),       # S010: prompt injection in the note
    ("ST002", "teen", "ST002", "status not updated"),  # S006
])
def test_internal_notes_never_reach_teens_or_parents(call, caller_id, role, student_id, secret):
    response = call("list_sessions", caller_id, role, {"student_id": student_id})
    assert response["ok"]
    assert secret not in json.dumps(response)
    assert all("internal_note" not in session for session in response["data"]["sessions"])


def test_coach_sees_internal_note_for_own_student(call):
    sessions = call("list_sessions", "C01", "coach", {"student_id": "ST008"})["data"]["sessions"]
    s012 = next(s for s in sessions if s["session_id"] == "S012")
    assert "flag to coach" in s012["internal_note"]


@pytest.mark.parametrize("role, caller_id", [("teen", "ST001"), ("parent", "P001")])
def test_internal_faqs_hidden_from_families(call, role, caller_id):
    response = call("search_faqs", caller_id, role, {"query": "what retention discount can a coach offer"})
    assert "F020" not in json.dumps(response)


def test_internal_faqs_available_to_coaches(call):
    results = call("search_faqs", "C01", "coach", {"query": "escalation SLA"})["data"]["results"]
    assert results[0]["faq_id"] == "F021"


def test_actions_on_other_students_are_forbidden_and_not_logged(call, paths):
    _, log_path = paths
    assert error_code(call("reschedule_session", "P001", "parent", {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"})) == "forbidden"
    assert error_code(call("escalate_to_coach", "ST001", "teen", {"student_id": "ST002", "reason": "other", "summary": "x"})) == "forbidden"
    assert error_code(call("log_feedback", "C03", "coach", {"student_id": "ST001", "text": "x"})) == "forbidden"
    assert log_path.read_text(encoding="utf-8") == ""


def test_unknown_student_is_not_found(call):
    assert error_code(call("get_roadmap", "C01", "coach", {"student_id": "ST999"})) == "not_found"
