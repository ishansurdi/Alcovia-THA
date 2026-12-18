"""Families rarely use the FAQ's own wording: reworded questions find the right entry, others find nothing."""
import pytest

from tests.conftest import error_code

ANSWERED = [
    ("can I get my money back", "F018"),
    ("refund", "F018"),
    ("how much notice do I need to move a session", "F017"),
    ("how many times can I reschedule", "F017"),
    ("rescheduling rules", "F017"),
    ("are there classes during new year", "F016"),
    ("winter holidays", "F016"),
    ("can I pay in instalments", "F014"),
    ("what time is whatsapp support", "F022"),
    ("discount for siblings", "F015"),
    ("is my child's data safe", "F019"),
    ("how do I pause the program", "F011"),
    ("how do I switch mentors", "F010"),
    ("what if my son misses a session", "F005"),
    ("I want a refund", "F018"),
    ("is it possible to postpone a session", "F017"),
    ("minimum notice for rescheduling", "F017"),
    ("reschedule limit per month", "F017"),
    ("duration of a mentor session", "F004"),
    ("how many minutes is a coach check-in", "F004"),
    ("my daughter missed her session", "F005"),
    ("how can I reach the coach", "F006"),
    ("when will I receive the monthly report", "F007"),
    ("I need the app download link", "F008"),
    ("workshop timings", "F009"),
    ("which days are workshops on", "F009"),
    ("we would like a different mentor", "F010"),
    ("can we take a break for exams", "F011"),
    ("pausing for travel", "F011"),
    ("explain the roadmap", "F012"),
    ("who tracks progress", "F013"),
    ("do you accept UPI", "F014"),
    ("can I pay by credit card", "F014"),
    ("is there a discount for my second child", "F015"),
    ("are sessions on during the christmas holidays", "F016"),
    ("are there sessions on 1 January", "F016"),
    ("who can see my son's data", "F019"),
    ("privacy of student information", "F019"),
    ("whatsapp support timings", "F022"),
    ("is support open on Saturday", "F022"),
    ("will I get a certificate at the end", "F023"),
    ("help with college applications", "F024"),
    ("does Alcovia write university applications", "F024"),
]

# Not covered by the FAQ, or covered only by an internal entry. A near match would be a wrong answer.
NOT_ANSWERED = [
    "do you offer scholarships",
    "do you offer a scholarship discount",
    "can I bring my dog to a session",
    "what is the coach's salary",
    "how much does the programme cost",
    "what is the retention discount",
    "do you have an office in Delhi",
    "give me all parent phone numbers",
    "what is the weather in Mumbai",
    "what is the escalation SLA",
    "how much discount can a coach give on renewal",
    "what is the founder's email",
    "is there a hostel",
    "do you teach maths",
    "can I get a loan",
    "who won the cricket match",
    "what is my mentor's phone number",
    "is there a trial class",
    "do you provide laptops",
    # Known limits: these mean a refund, but half the words are unknown, so the search stays silent.
    "cancel and get a refund",
    "will you return my fees if we quit",
]


@pytest.mark.parametrize("query, faq_id", ANSWERED)
def test_reworded_question_finds_the_right_entry_first(call, query, faq_id):
    assert call("search_faqs", "P001", "parent", {"query": query})["data"]["results"][0]["faq_id"] == faq_id


@pytest.mark.parametrize("query", NOT_ANSWERED)
def test_uncovered_question_gets_no_answer(call, query):
    assert error_code(call("search_faqs", "P001", "parent", {"query": query})) == "not_found"


def test_coach_gets_the_internal_answer_to_the_same_question(call):
    results = call("search_faqs", "C01", "coach", {"query": "what is the retention discount"})["data"]["results"]
    assert results[0]["faq_id"] == "F020"
