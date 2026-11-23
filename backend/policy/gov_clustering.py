"""Group government documents into clusters by gov-specific criteria.

Documents that are the same thing end up together; a document nothing else
matches stays a cluster of one, so every document is covered either way.
Pure: no DB, no network. Each group records *why* its members were joined.

Edges (any one joins two documents):
- same_number:      same document number (re-crawled or republished copy)
- cites_document:   one document's title names the other (amends, guides, replaces it)
- same_base:        both name the same base document in their titles
- similar_subject:  the subjects of the titles overlap strongly and the
                    documents were issued close together
"""

from dataclasses import dataclass, field
from datetime import datetime

from policy.gov_nlp import GovTitle, jaccard, normalize_number, parse_title
from policy.references import kind_matches

MAX_GROUP_SIZE = 8  # a chain of loose matches must not swallow unrelated documents
SUBJECT_THRESHOLD = 0.8
MAX_SUBJECT_DIFFERENCE = 2  # tokens that may differ: "... sông Hồng" vs "... sông Ba" are different documents
MIN_SUBJECT_TOKENS = 5
SUBJECT_WINDOW_DAYS = 45


@dataclass
class GovGroup:
    members: list[dict]
    reasons: list[dict] = field(default_factory=list)

    @property
    def merged(self) -> bool:
        return len(self.members) > 1


class _Sets:
    def __init__(self, n: int):
        self.parent = list(range(n))
        self.size = [1] * n

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return True
        if self.size[ra] + self.size[rb] > MAX_GROUP_SIZE:
            return False
        self.parent[rb] = ra
        self.size[ra] += self.size[rb]
        return True


def _days_apart(a, b) -> float | None:
    if isinstance(a, datetime) and isinstance(b, datetime):
        return abs((a - b).total_seconds()) / 86400
    return None


def group_documents(docs: list[dict]) -> list[GovGroup]:
    titles: list[GovTitle] = [parse_title(d.get("title") or "", d.get("document_number")) for d in docs]
    # Full number only: 27/2026/TT-BNV and 27/2026/VBHN-TT-BKHCN are different
    # documents that merely share number and year.
    by_number: dict[str, list[int]] = {}
    by_number_year: dict[str, list[int]] = {}
    for index, doc in enumerate(docs):
        key = normalize_number(doc.get("document_number"))
        if key:
            by_number.setdefault(key, []).append(index)
            by_number_year.setdefault("/".join(key.split("/")[:2]), []).append(index)

    def resolve(target) -> list[int]:
        """Documents a title reference points at: exact when it has a suffix,
        else number+year, accepted only when the kind word fits the suffix."""
        if target.full_number:
            return by_number.get(normalize_number(target.full_number) or "", [])
        return [
            i for i in by_number_year.get(target.number_year, [])
            if kind_matches(target.kind, (normalize_number(docs[i].get("document_number")) or "").split("/")[-1])
        ]

    sets = _Sets(len(docs))
    reasons: dict[int, list[dict]] = {}

    def link(a: int, b: int, code: str, detail: str):
        if a != b and sets.union(a, b):
            reasons.setdefault(sets.find(a), []).append({"code": code, "detail": detail, "documents": [
                docs[a].get("document_number"), docs[b].get("document_number")]})

    # same_number, cites_document
    for key, indexes in by_number.items():
        for other in indexes[1:]:
            link(indexes[0], other, "same_number", key)
    for index, title in enumerate(titles):
        for target in title.targets:
            for other in resolve(target):
                link(index, other, "cites_document", f"{title.relation or 'cites'} {target.number_year}")

    # same_base: two documents that name the same base document
    by_target: dict[str, list[int]] = {}
    for index, title in enumerate(titles):
        if title.relation:
            for target in title.targets:
                by_target.setdefault(target.full_number or f"{target.number_year}|{target.kind}", []).append(index)
    for key, indexes in by_target.items():
        for other in indexes[1:]:
            link(indexes[0], other, "same_base", key)

    # similar_subject: last, and only between documents issued close together
    for a in range(len(docs)):
        for b in range(a + 1, len(docs)):
            if sets.find(a) == sets.find(b):
                continue
            ta, tb = titles[a].subject, titles[b].subject
            if len(ta) < MIN_SUBJECT_TOKENS or len(tb) < MIN_SUBJECT_TOKENS:
                continue
            gap = _days_apart(docs[a].get("issue_date"), docs[b].get("issue_date"))
            if (
                gap is not None
                and gap <= SUBJECT_WINDOW_DAYS
                and jaccard(ta, tb) >= SUBJECT_THRESHOLD
                and len(ta ^ tb) <= MAX_SUBJECT_DIFFERENCE
            ):
                link(a, b, "similar_subject", f"{jaccard(ta, tb):.2f}")

    grouped: dict[int, GovGroup] = {}
    for index, doc in enumerate(docs):
        root = sets.find(index)
        grouped.setdefault(root, GovGroup([]))
        grouped[root].members.append(doc)
    for root, group in grouped.items():
        # reasons were filed under whichever root was current at the time
        group.reasons = [r for key, rs in reasons.items() if sets.find(key) == root for r in rs]
    return list(grouped.values())
