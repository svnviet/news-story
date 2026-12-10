"""Decide which news clusters belong to the "Chính sách" cluster category.

Combines two kinds of evidence, so neither alone has to be perfect:
- document evidence: the cluster's articles cite a tracked government
  document (cluster_policy_links), or its title overlaps a document brief;
- topic evidence: policy keywords in the cluster's title/keywords.

Only ever adds assignments (never removes), so hand-made assignments and
earlier decisions are left alone. Every automatic assignment stores its
score and reasons in `meta` for review.
"""

import re
from typing import Protocol

from policy.relevance import TOPIC_KEYWORDS
from policy.repositories import (
    ClusterReadRepository,
    PolicyBriefRepository,
    PolicyLinkRepository,
    PolicyStateRepository,
)

CATEGORY_ID = "chinh-sach"
ASSIGNED_BY = "policy-worker"
THRESHOLD = 0.7
CITED_SCORE = 0.7  # an exact citation of a tracked document is enough alone
KEYWORD_STEP, KEYWORD_CAP = 0.25, 0.5
OVERLAP_WEIGHT, OVERLAP_CAP = 0.6, 0.3
MIN_CONFIDENCE = 0.9
SCAN_LIMIT = 5000
CHECKPOINT = "classify_checkpoint"

# Crime / accident / disaster headlines mention money and banks without being
# policy. Only applied when no tracked document is cited (a citation wins).
CRIME_CUES = (
    "bắt giữ", "bắt giam", "bắt tạm giam", "khởi tố", "truy tố", "xét xử", "lừa đảo", "chiếm đoạt",
    "tai nạn", "hỏa hoạn", "cháy", "tử vong", "án mạng", "ma túy", "cướp", "trộm",
)
CRIME_PENALTY = 0.4

_WORD = re.compile(r"\w+", re.UNICODE)


def _has_phrase(text: str, phrase: str) -> bool:
    """Whole-word match: "giá đất" must not hit inside a longer word."""
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text) is not None
_STOP = frozenset("của và các cho với trong được những một này khi từ theo về có là đã sẽ không".split())


class CategoryPort(Protocol):
    def assigned_cluster_ids(self, cluster_ids: list[str]) -> set[str]: ...

    def assign(self, cluster_id: str, assigned_by: str, meta: dict) -> None: ...


def tokens(text: str) -> frozenset[str]:
    return frozenset(w for w in _WORD.findall((text or "").lower()) if len(w) > 2 and w not in _STOP)


def score_cluster(title: str, keywords: list[str], cited: list[str], brief_tokens: list[frozenset[str]]) -> tuple[float, list[str]]:
    reasons: list[str] = []
    score = 0.0
    if cited:
        score += CITED_SCORE
        reasons.append("cites " + ", ".join(cited[:3]))
    text = f"{title} {' '.join(keywords or [])}".lower()
    hits = sorted({kw for group in TOPIC_KEYWORDS.values() for kw in group if _has_phrase(text, kw)})
    if hits:
        score += min(KEYWORD_CAP, KEYWORD_STEP * len(hits))
        reasons.append("keywords: " + ", ".join(hits[:4]))
    own = tokens(title)
    overlap = max((len(own & b) / min(len(own), len(b)) for b in brief_tokens if own and b), default=0.0)
    if overlap > 0:
        score += min(OVERLAP_CAP, OVERLAP_WEIGHT * overlap)
        reasons.append(f"overlaps a document title ({overlap:.2f})")
    crime = [cue for cue in CRIME_CUES if _has_phrase(title.lower(), cue)]
    if crime and not cited:
        score -= CRIME_PENALTY
        reasons.append("crime/accident cue: " + ", ".join(crime[:2]))
    return round(max(score, 0.0), 3), reasons


class PolicyClusterClassifier:
    def __init__(
        self,
        clusters: ClusterReadRepository,
        links: PolicyLinkRepository,
        briefs: PolicyBriefRepository,
        categories: CategoryPort,
        state: PolicyStateRepository,
    ):
        self.clusters = clusters
        self.links = links
        self.briefs = briefs
        self.categories = categories
        self.state = state

    def run(self) -> dict:
        checkpoint = self.state.get(CHECKPOINT)
        fresh = self.clusters.active_since(checkpoint, SCAN_LIMIT)
        cited_by_cluster = self.links.documents_by_cluster(MIN_CONFIDENCE)
        by_id = {c["cluster_id"]: c for c in fresh}
        # Clusters that gained a citation later are re-read even if quiet.
        missing = [cid for cid in cited_by_cluster if cid not in by_id]
        by_id.update({c["cluster_id"]: c for c in self.clusters.get_many(missing)})

        done = self.categories.assigned_cluster_ids(list(by_id))
        brief_tokens = [tokens(b.get("title") or "") for b in self.briefs.tracked(("facts_ready", "awaiting_text"))]
        assigned = 0
        for cluster_id, cluster in by_id.items():
            if cluster_id in done:
                continue
            score, reasons = score_cluster(
                cluster.get("canonical_title") or "", cluster.get("keywords") or [], cited_by_cluster.get(cluster_id, []), brief_tokens
            )
            if score >= THRESHOLD:
                self.categories.assign(cluster_id, ASSIGNED_BY, {"score": score, "reasons": reasons})
                assigned += 1
        if fresh:
            self.state.set(CHECKPOINT, max(c["last_activity_at"] for c in fresh))
        return {"examined": len(by_id), "assigned": assigned}
