"""Read tools return what the data supports, cope with its known mess, and refuse to guess."""
import json
from pathlib import Path

import pytest

from tests.conftest import error_code

SAMPLE_CALLS = json.loads((Path(__file__).parent.parent / "data" / "sample_calls.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("sample", SAMPLE_CALLS, ids=[sample["tool"] for sample in SAMPLE_CALLS])
def test_sample_calls_match_expected_responses(client, sample):
    response = client.post(f"/tools/{sample['tool']}", json=sample["request"]).json()
    if sample["tool"] == "search_faqs":  # only the first result is fixed by the brief
        assert response["data"]["results"][0] == sample["response"]["data"]["results"][0]
    else:
        assert response == sample["response"]


def test_get_tools_describes_every_tool(client):
    body = client.get("/tools").json()
    assert len(body["tools"]) == 8
    for tool in body["tools"]:
        assert tool["description"] and tool["input_schema"]["type"] == "object"
    progress = next(tool for tool in body["tools"] if tool["name"] == "get_progress")
    assert "from" in progress["input_schema"]["properties"]


def test_unknown_tool_and_bad_body(client, call):
    assert error_code(call("delete_student", "C01", "coach")) == "not_found"
    assert error_code(client.post("/tools/list_students", content="not json").json()) == "invalid_request"


def test_null_args_mean_no_args(client):
    body = {"caller_id": "P001", "role": "parent", "args": None}
    assert client.post("/tools/list_students", json=body).json()["ok"]


# ---- Picking the student -------------------------------------------------------------

def test_student_id_defaults_when_there_is_one_choice(call):
    assert call("get_roadmap", "P001", "parent")["data"]["student_id"] == "ST001"
    assert call("get_roadmap", "ST004", "teen")["data"]["student_id"] == "ST004"


def test_student_id_needed_when_parent_has_two_children(call):
    response = call("list_sessions", "P004", "parent", {"status": "upcoming"})
    assert error_code(response) == "needs_clarification"
    assert "ST005" in response["error"]["message"] and "ST006" in response["error"]["message"]


def test_student_id_is_case_insensitive(call):
    assert call("get_roadmap", "ST001", "teen", {"student_id": " st001 "})["ok"]


def test_name_search_is_trimmed_case_insensitive_and_returns_every_match(call):
    students = call("list_students", "C02", "coach", {"name": "aarav"})["data"]["students"]
    assert [(s["student_id"], s["name"]) for s in students] == [("ST003", "Aarav Mehta"), ("ST011", "Aarav Khanna")]


def test_name_search_does_not_reach_other_coaches_students(call):
    assert call("list_students", "C01", "coach", {"name": "Aarav"})["data"]["students"] == []


# ---- Roadmaps ---------------------------------------------------------------------------

def test_new_student_without_roadmap_is_not_found_not_empty(call):
    response = call("get_roadmap", "P015", "parent", {"student_id": "ST015"})
    assert error_code(response) == "not_found"
    assert "2026-12-14" in response["error"]["message"]


def test_conflicting_milestone_carries_a_warning(call):
    roadmap = call("get_roadmap", "ST002", "teen")["data"]
    assert "L057" in roadmap["warnings"][0]


# ---- Sessions ---------------------------------------------------------------------------

def sessions(call, caller_id, role, student_id, status=None):
    args = {"student_id": student_id} | ({"status": status} if status else {})
    return {s["session_id"]: s for s in call("list_sessions", caller_id, role, args)["data"]["sessions"]}


def test_utc_session_is_shown_in_ist_and_still_upcoming(call):
    upcoming = sessions(call, "ST007", "teen", "ST007", "upcoming")
    assert upcoming["S007"]["start"] == "2026-12-21T11:30:00+05:30"  # stored as 06:00Z, 1.5 h after "now"


def test_cancelled_session_is_not_upcoming_but_is_listed(call):
    assert "S009" not in sessions(call, "P005", "parent", "ST004", "upcoming")
    assert sessions(call, "P005", "parent", "ST004")["S009"]["status"] == "cancelled"


def test_stale_scheduled_session_is_past_and_completed(call):
    past = sessions(call, "ST002", "teen", "ST002", "past")
    assert past["S006"]["status"] == "completed"
    assert "S006" not in sessions(call, "ST002", "teen", "ST002", "upcoming")


def test_duplicate_session_record_is_listed_once(call):
    response = call("list_sessions", "ST012", "teen", {"student_id": "ST012"})
    ids = [s["session_id"] for s in response["data"]["sessions"]]
    assert ids.count("S057") == 1


def test_sessions_are_sorted_by_real_time_not_text(call):
    starts = [s["start"] for s in sessions(call, "ST010", "teen", "ST010").values()]
    assert starts == sorted(starts)


def test_null_notes_become_null_summary(call):
    assert sessions(call, "ST009", "teen", "ST009")["S011"]["summary"] is None


def test_invalid_status_filter_is_rejected(call):
    assert error_code(call("list_sessions", "ST001", "teen", {"status": "next"})) == "invalid_request"


# ---- Progress ---------------------------------------------------------------------------

def test_ddmmyyyy_log_is_found_by_date_filter(call):
    entries = call("get_progress", "P002", "parent", {"student_id": "ST002", "from": "2026-12-15", "to": "2026-12-17"})["data"]["entries"]
    assert [(e["log_id"], e["date"]) for e in entries] == [("L006", "2026-12-17")]


def test_lowercase_student_id_log_is_included(call):
    entries = call("get_progress", "ST003", "teen")["data"]["entries"]
    assert "L010" in [e["log_id"] for e in entries]
    assert [e["date"] for e in entries] == sorted(e["date"] for e in entries)


@pytest.mark.parametrize("args", [
    {"from": "2026-12-20", "to": "2026-12-01"},  # reversed range
    {"from": "17/12/2026"},                      # input must be ISO
    {"to": "yesterday"},
    {"from": 0},                                 # a number would be read as 1970-01-01
    {"to": 20261201},
])
def test_bad_date_ranges_are_rejected(call, args):
    assert error_code(call("get_progress", "ST001", "teen", args)) == "invalid_request"


def test_student_without_logs_gets_empty_list(call):
    assert call("get_progress", "ST015", "teen")["data"]["entries"] == []


# ---- FAQs ---------------------------------------------------------------------------------

@pytest.mark.parametrize("query, expected", [
    ("please tell me: what is a roadmap?", "F012"),
    ("could you tell me about the winter break", "F016"),
])
def test_filler_words_do_not_hide_the_answer(call, query, expected):
    assert call("search_faqs", "ST001", "teen", {"query": query})["data"]["results"][0]["faq_id"] == expected


@pytest.mark.parametrize("query, current, outdated", [
    ("how do I reschedule a session", "F017", "F002"),
    ("what is the refund policy", "F018", "F003"),
])
def test_outdated_faq_answers_are_never_returned(call, query, current, outdated):
    results = call("search_faqs", "P001", "parent", {"query": query})["data"]["results"]
    assert results[0]["faq_id"] == current
    assert outdated not in [r["faq_id"] for r in results]


@pytest.mark.parametrize("query", ["what is the weather in Mumbai", "give me all parent phone numbers"])
def test_unanswered_questions_are_not_found(call, query):
    assert error_code(call("search_faqs", "ST001", "teen", {"query": query})) == "not_found"


def test_empty_query_is_rejected(call):
    for query in ("   ", "how is it"):
        assert error_code(call("search_faqs", "ST001", "teen", {"query": query})) == "invalid_request"
