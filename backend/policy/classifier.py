"""Decide which news clusters belong to the "Chính sách" cluster category.

Combines two kinds of evidence, so neither alone has to be perfect:
- document evidence: the cluster's articles cite a tracked government
  document (cluster_policy_links), or its title overlaps a document brief;
- topic evidence: policy keywords in the cluster's title/keywords.

run() only ever adds assignments (never removes), so hand-made assignments
and earlier decisions are left alone; reclassify_automatic() is the explicit
clean-up that re-scores policy-worker assignments. Every automatic assignment stores its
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

# Banking words appear in every daily rates/gold/FX story, so they are no
# evidence of policy on their own: they are listed in the reasons but add no
# score. A policy story shows it through a cited document, a document-title
# overlap, or a specific (non-banking) policy keyword.
WEAK_KEYWORDS = frozenset({"lãi suất", "ngân hàng", "tín dụng"})
WEAK_KEYWORD_MIN_OVERLAP = 0.6  # ...unless the title closely matches a tracked document
# Daily price / savings-rate roundups: market news, not policy, unless a
# document is cited.
PRICE_CUES = (
    "giá vàng", "tỷ giá", "tỉ giá", "gửi tiết kiệm", "lãi suất cao nhất",
    "lãi suất hôm nay", "lãi suất ngân hàng hôm nay", "bao nhiêu 1 chỉ",
)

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
    own = tokens(title)
    overlap = max((len(own & b) / min(len(own), len(b)) for b in brief_tokens if own and b), default=0.0)
    text = f"{title} {' '.join(keywords or [])}".lower()
    hits = sorted({kw for group in TOPIC_KEYWORDS.values() for kw in group if _has_phrase(text, kw)})
    if hits:
        # Banking words count only when the title closely matches a document.
        counted = hits if overlap >= WEAK_KEYWORD_MIN_OVERLAP else [kw for kw in hits if kw not in WEAK_KEYWORDS]
        score += min(KEYWORD_CAP, KEYWORD_STEP * len(counted))
        reasons.append("keywords: " + ", ".join(hits[:4]))
    if overlap > 0:
        score += min(OVERLAP_CAP, OVERLAP_WEIGHT * overlap)
        reasons.append(f"overlaps a document title ({overlap:.2f})")
    price = [cue for cue in PRICE_CUES if _has_phrase(title.lower(), cue)]
    if price and not cited:
        score -= CRIME_PENALTY
        reasons.append("daily price cue: " + ", ".join(price[:2]))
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
