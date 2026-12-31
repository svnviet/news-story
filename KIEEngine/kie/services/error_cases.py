"""Where answers differ from what was predicted, grouped; and the answers as a regression set."""

from collections import Counter

from ..repositories.mention import MentionRepository
from .mention_patterns import tokens

_EXAMPLE = ("document_id", "field", "sentence", "start_pos", "end_pos", "left", "text", "right",
            "parent_text", "reviewer_type", "state")


def state(answer: dict) -> str:
    """Whether the latest run gets the answered occurrence "right", "wrong" or no longer finds it
    ("gone"; right when the answer is that there is no name there)."""
    if not answer["present"]:
        return "right" if answer["answer_type"] == "NONE" else "gone"
    wrong_role = answer["answer_role"] not in (None, answer["now_role"])
    return "wrong" if answer["now_type"] != answer["answer_type"] or wrong_role else "right"


def _words(answers: list[dict]) -> list[dict]:
    """The tokens beside the name, and the start of the longer name, most frequent first."""
    counts = Counter()
    for answer in answers:
        counts["left", (tokens(answer["left"]) or ["^"])[-1]] += 1
        counts["right", (tokens(answer["right"]) or ["$"])[0]] += 1
        if head := tokens(answer["parent_text"])[:2]:
            counts["parent_head", " ".join(head)] += 1
    return [{"side": side, "word": word, "count": n}
            for (side, word), n in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]


class ErrorCases:
    def __init__(self, db):
        self.mentions = MentionRepository(db)

    def regression(self, limit: int | None = None, offset: int = 0) -> list[dict]:
        rows = self.mentions.judged(limit, offset)
        for row in rows:
            row["state"] = state(row)
            del row["present"]
        return rows

    def groups(self, limit: int = 100, examples: int = 3) -> list[dict]:
        """One group per way of being wrong, the most frequent first."""
        found = {}
        for row in self.mentions.judged():
            answered = (row["answer_type"], row["answer_role"] or row["role"])
            if answered != (row["type"], row["role"]):
                row["state"] = state(row)
                found.setdefault((row["type"], answered[0], row["role"], answered[1]), []).append(row)
        groups = []
        for (kind, answer_type, role, answer_role), rows in found.items():
            states = Counter(row["state"] for row in rows)
            groups.append({
                "key": f"{kind or '-'}>{answer_type}|{role or '-'}>{answer_role or '-'}",
                "type": kind, "answer_type": answer_type, "role": role, "answer_role": answer_role,
                "count": len(rows), "documents": len({row["document_id"] for row in rows}),
                "human": sum(row["reviewer_type"] == "HUMAN" for row in rows),
                "right": states["right"], "wrong": states["wrong"], "gone": states["gone"],
                "status": "open" if states["wrong"] else "gone" if states["gone"] else "fixed",
                "words": _words(rows),
                "examples": [{key: row[key] for key in _EXAMPLE} for row in rows[:examples]]})
        return sorted(groups, key=lambda g: (-g["count"], g["key"]))[:limit]
