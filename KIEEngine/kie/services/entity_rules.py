"""Context rules for names. A name keeps its verdict unless a more specific rule with
matching neighbours says otherwise. Words are compared case-insensitively."""

import re

from psycopg.types.json import Jsonb  # noqa: F401  (kept for callers that store reasons as JSON)

TYPES = ("PERSON", "ORGANIZATION", "LOCATION")
WORD = re.compile(r"[\w]+", re.UNICODE)


def neighbours(text: str, name: str):
    """(left word, right word) for every occurrence of ``name`` in ``text``."""
    for match in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text):
        before = WORD.findall(text[: match.start()].lower())
        after = WORD.findall(text[match.end():].lower())
        yield (before[-1] if before else "", after[0] if after else "")


def specificity(rule: dict) -> int:
    return (rule["left_word"] != "") + (rule["right_word"] != "")


class EntityRules:
    def __init__(self, db):
        self.db = db

    def add(self, name: str, kind: str, judgment: str, reviewer: str, reviewer_type: str,
            left: str = "", right: str = "", canonical: str = "", reason: str = "") -> int:
        if kind not in TYPES or judgment not in ("TRUE", "FALSE"):
            raise ValueError("unknown type or judgment")
        if not reviewer or reviewer_type not in ("HUMAN", "MODEL"):
            raise ValueError("reviewer is required")
        row = self.db.one(
            "INSERT INTO entity_rules (name, type, left_word, right_word, judgment, canonical, reviewer_type, "
            "reviewer, reason) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (name, kind, left.lower(), right.lower(), judgment, canonical, reviewer_type, reviewer, reason[:300]))
        return row["id"]

    def decide(self, name: str, kind: str, text: str) -> list[dict]:
        """One verdict per occurrence: TRUE/FALSE, or UNCERTAIN when the most specific
        matching rules disagree. No matching rule: no verdict."""
        rules = self.db.all("SELECT id, left_word, right_word, judgment, canonical FROM entity_rules "
                            "WHERE name = %s AND type = %s AND status = 'active'", (name, kind))
        verdicts = []
        for left, right in neighbours(text, name):
            matching = [r for r in rules
                        if (not r["left_word"] or r["left_word"] == left)
                        and (not r["right_word"] or r["right_word"] == right)]
            if not matching:
                verdicts.append({"verdict": None, "left": left, "right": right})
                continue
            top = max(specificity(r) for r in matching)
            best = [r for r in matching if specificity(r) == top]
            judgments = {r["judgment"] for r in best}
            if len(judgments) > 1:
                verdicts.append({"verdict": "UNCERTAIN", "left": left, "right": right})
                continue
            chosen = best[0]
            verdicts.append({"verdict": chosen["judgment"], "left": left, "right": right,
                             "rule": chosen["id"], "canonical": chosen["canonical"]})
        return verdicts
