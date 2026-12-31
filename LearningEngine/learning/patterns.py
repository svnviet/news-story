"""Answered mentions into candidate patterns: the surrounding words that decided them.

A pattern says what a name is when the same words stand around it, whatever the name, so it is
proposed only when two different names agree. KIE counts the proof; turning one on is a person's
step. Words are read as KIE reads them when it matches a pattern (casefolded, punctuation kept).
"""

import re
import unicodedata
from collections import Counter, defaultdict

MIN_NAMES = 2
PROPOSER = "learning-engine"


def _number(token: str) -> str:
    """A pattern is about "a number" or "a year", never about the one it happened to be learnt from."""
    if not token.isdigit():
        return token
    return "_year_" if 1900 <= int(token) <= 2099 else "_number_"


def _tokens(text: str | None) -> list[str]:
    return [_number(t) for t in re.findall(r"\w+|[^\w\s]", unicodedata.normalize("NFC", text or "").casefold())]


def _beside(tokens: list[str]) -> list[str]:
    """The nearest word, with the punctuation between it and the name (tokens ordered away from it)."""
    for index, token in enumerate(tokens):
        if token[0].isalnum() or token[0] == "_":
            return tokens[:index + 1]
    return []


def _conditions(row: dict):
    """``(parent_head, left, right)`` readings of one answer, one condition at a time."""
    parent, name = _tokens(row.get("parent_text")), _tokens(row["text"])
    if parent:
        at = next((i for i in range(len(parent)) if parent[i:i + len(name)] == name), 0)
        if at:
            yield " ".join(parent[:at]), "", ""
        return
    left = _beside(_tokens(row.get("left"))[::-1])[::-1]
    right = _beside(_tokens(row.get("right")))
    if left:
        yield "", " ".join(left), ""
    if right:
        yield "", "", " ".join(right)


def _changes(row: dict) -> bool:
    """The answer differs from what was predicted; a pattern that only agrees teaches nothing."""
    return row["answer_type"] != row.get("type") or bool(row["answer_role"]) and row["answer_role"] != row.get("role")


def candidates(answers: list[dict]) -> list[dict]:
    """``answers`` are reviewed mentions, one per mention; what KIE takes as new patterns."""
    groups = defaultdict(list)
    for row in answers:
        if row.get("answer_type"):
            for condition in _conditions(row):
                groups[(*condition, row.get("type") or "")].append(row)
    found = []
    for (parent_head, left, right, inner_type), rows in sorted(groups.items()):
        votes = Counter((r["answer_type"], r["answer_role"]) for r in rows).most_common(2)
        if len(votes) > 1 and votes[0][1] == votes[1][1]:
            continue
        kind, role = votes[0][0]
        agreeing = [r for r in rows if (r["answer_type"], r["answer_role"]) == (kind, role)]
        if len({tuple(_tokens(r["text"])) for r in agreeing}) >= MIN_NAMES \
                and any(_changes(r) for r in agreeing):
            found.append({"left": left, "right": right, "parent_head": parent_head, "inner_type": inner_type,
                          "type": kind, "role": role, "proposed_by": PROPOSER})
    return found
