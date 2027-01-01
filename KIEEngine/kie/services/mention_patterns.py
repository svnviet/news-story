"""Patterns about the words around a name. What proves one is the answers it agrees with, never
how often it matches; only a proven pattern can be, and stay, active."""

import re
import unicodedata

from ..repositories.mention import MentionRepository
from ..repositories.pattern import PatternRepository

MIN_DOCUMENTS = 3
MIN_NAMES = 2  # one name answered many times says something about that name, not about its surroundings

_TOKEN = re.compile(r"\w+|[^\w\s]")


class Unproven(Exception):
    pass


def _number(token: str) -> str:
    """A pattern is about "a number" or "a year", never about the one it happened to be learnt from."""
    if not token.isdigit():
        return token
    return "_year_" if 1900 <= int(token) <= 2099 else "_number_"


def tokens(text: str | None) -> list[str]:
    """Punctuation counts: "Ảnh:" is not "hình ảnh". story-api matches the same way."""
    return [_number(t) for t in _TOKEN.findall(unicodedata.normalize("NFC", text or "").casefold())]


def matches(pattern: dict, occurrence: dict) -> bool:
    """``occurrence`` has ``left``, ``right``, ``parent_text`` and ``type`` (the predicted one)."""
    left, right, head = (pattern[key].split() for key in ("left", "right", "parent_head"))
    before = tokens(occurrence["left"]) or ["^"]
    after = tokens(occurrence["right"]) or ["$"]
    return ((not left or before[-len(left):] == left)
            and after[:len(right)] == right
            and tokens(occurrence["parent_text"])[:len(head)] == head
            and pattern["inner_type"] in ("", occurrence["type"]))


def evidence(pattern: dict, answers: list[dict]) -> dict:
    """What the answers say about ``pattern``. "Cannot tell" says nothing."""
    agreeing, against = [], 0
    for answer in answers:
        if answer["answer_type"] is None or not matches(pattern, answer):
            continue
        other_role = pattern["role"] and answer["answer_role"] not in (None, pattern["role"])
        if answer["answer_type"] != pattern["type"] or other_role:
            against += 1
        else:
            agreeing.append(answer)
    support = len({a["document_id"] for a in agreeing})
    names = len({a["text"].casefold() for a in agreeing})
    return {"support": support, "against": against, "names": names,
            "human": sum(a["reviewer_type"] == "HUMAN" for a in agreeing),
            "proven": not against and support >= MIN_DOCUMENTS and names >= MIN_NAMES}


class MentionPatterns:
    def __init__(self, db):
        self.patterns, self.mentions = PatternRepository(db), MentionRepository(db)

    def find(self, status: str | None = None) -> list[dict]:
        rows = self._judged(self.patterns.all())
        return [row for row in rows if status in (None, row["status"])]

    def propose(self, proposals: list[dict]) -> list[dict]:
        cleaned = []
        for proposal in proposals:
            words = {key: " ".join(tokens(proposal[key])) for key in ("left", "right", "parent_head")}
            if not any(words.values()):
                raise ValueError("a pattern needs left, right or parent_head")
            cleaned.append({**proposal, **words, "inner_type": proposal["inner_type"] or ""})
        ids = {self.patterns.upsert(proposal) for proposal in cleaned}
        return [row for row in self.find() if row["id"] in ids]

    def set_status(self, pattern_id: int, status: str, reviewer_type: str, reviewer: str) -> bool | None:
        """None: no such pattern."""
        pattern = self.patterns.get(pattern_id)
        if pattern is None:
            return None
        if status == "active" and not evidence(pattern, self.mentions.answers())["proven"]:
            raise Unproven("the answers do not prove this pattern yet")
        return self.patterns.set_status(pattern_id, status, reviewer_type, reviewer)

    def _judged(self, patterns: list[dict]) -> list[dict]:
        """With their evidence; an active pattern the answers no longer prove is shown as a candidate."""
        answers = self.mentions.answers()
        rows = [{**pattern, **evidence(pattern, answers)} for pattern in patterns]
        for row in rows:
            if row["status"] == "active" and not row["proven"]:
                row["status"] = "candidate"
        return rows
