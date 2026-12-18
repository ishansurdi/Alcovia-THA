"""Word-based FAQ search that copes with rewording but prefers no answer to a wrong one."""
import math
import re

STOPWORDS = set("""
a about all am an and another any are as at be been by can could details did do does during end explain for from get
give had happen has have he her his how i if in information into is it its know like limit many may me much my need
of often on or our per please possible rule rules she should so take tell than that the their them then there they
this time times timing timings to us want was we what when where which who why will with would you your
""".split())

# Phrases are swapped before splitting into words, because their single words mean something else.
PHRASES = {"money back": "refund", "new year": "winter break", "take a break": "pause"}

# Everyday words mapped to the word the FAQ uses.
SYNONYMS = {
    "change": ["different", "switch", "replace", "swap"],
    "contact": ["reach", "message"],
    "month": ["monthly"],
    "payment": ["pay", "fee"],
    "programme": ["program", "course"],
    "protected": ["safe", "secure", "privacy", "private"],
    "refund": ["reimburse", "reimbursement"],
    "reschedule": ["move", "postpone", "shift"],
    "session": ["class", "lesson"],
    "student": ["child", "children", "kid", "son", "daughter", "teen"],
    "university": ["college"],
    "winter": ["holiday", "vacation", "christmas"],
}


def _stem(word: str) -> str:
    """Cut common endings so 'reschedule', 'rescheduled' and 'rescheduling' become the same word."""
    for ending in ("s", "ing", "ed", "e"):
        if word.endswith(ending) and not word.endswith("ss") and len(word) - len(ending) >= 3:
            word = word[: -len(ending)]
    return word


CANONICAL = {_stem(word): _stem(target) for target, words in SYNONYMS.items() for word in words}


def words_of(text: str) -> set[str]:
    """The meaningful words of a text, in the form used for matching."""
    text = text.lower()
    for phrase, replacement in PHRASES.items():
        text = text.replace(phrase, replacement)
    stems = (_stem(word) for word in re.findall(r"[a-z0-9]{2,}", text) if word not in STOPWORDS)
    return {CANONICAL.get(stem, stem) for stem in stems}


def search(faqs: list[dict], query_words: set[str], limit: int = 3) -> list[dict]:
    """Return the entries that cover more than half of the query, best match first.

    Rare words count more than common ones, and a word no entry contains counts most,
    so 'scholarship discount' does not return the sibling discount.
    """
    entries = [(faq, words_of(faq["question"]), words_of(faq["answer"])) for faq in faqs]

    def weight(word: str) -> float:
        return math.log((len(entries) + 1) / max(1, sum(word in question | answer for _, question, answer in entries)))

    weights = {word: weight(word) for word in query_words}
    matches = []
    for faq, question, answer in entries:
        covered = sum(weights[word] for word in query_words & (question | answer))
        if covered > sum(weights.values()) / 2:
            in_question = sum(weights[word] for word in query_words & question)
            matches.append((covered + in_question, faq))
    matches.sort(key=lambda match: (-match[0], match[1]["faq_id"]))
    return [faq for _, faq in matches[:limit]]
