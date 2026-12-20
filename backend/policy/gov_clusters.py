"""Gov clusters: one synthetic story cluster per group of government documents,
labelled "Chính sách", with RSS coverage attached and a fact sheet that can
feed a video.

Flow (one pass, idempotent):
1. take recent citizen-facing documents (same relevance filter as briefs),
2. group them with gov-specific criteria (gov_clustering): same-content
   documents join, anything else stays a cluster of one,
3. attach the RSS clusters whose articles cite those documents by number,
4. build the fact sheet: the documents' own facts (always confirmed, see
   gov_facts) plus the facts of the attached RSS clusters,
5. save cluster + fact sheet + the "chinh-sach" label through a store port, so
   this module never imports story code.

The cluster is flagged is_group with the attached RSS clusters as
member_cluster_ids: that is how the rest of the pipeline already finds the
pictures of a synthetic cluster (selector, image pool), so no downstream code
needs to know a gov cluster is special.
"""

import hashlib
import re
import unicodedata
from datetime import datetime, timezone
from typing import Protocol

from policy.gov_clustering import group_documents
from policy.fact_relevance import is_policy_fact
from policy.gov_facts import extract_facts
from policy.relevance import classify_topic

CATEGORY_ID = "chinh-sach"
ASSIGNED_BY = "gov-cluster"
ORIGIN = "gov"
SOURCE_ID = "vanban_chinhphu"
CITATION_CONFIDENCE = 0.8  # exact citations (0.95) and unique "Thông tư N" matches by date (0.8)
WINDOW_DAYS = 30
MAX_DOCUMENTS = 1000
# The gov document is the root of the cluster; the related news adds facts that
# are tagged "policy" (about it, policy/fact_relevance.py) or "context" (examples,
# effects). No cap on how many.
# A cluster needs this many facts beyond the issuer/status header to be
# worth a video; below it the cluster is kept but not offered to auto-publish.
MIN_VIDEO_FACTS = 3
MAX_TITLE = 300
_HEADER_PREDICATES = {"co_quan_ban_hanh", "trang_thai_hieu_luc"}
_NEAR_DUPLICATE = 0.65

# How much a gov fact matters to a script. Money and scope first, issuer last.
PRIORITY = {
    "muc_tien": (0.85, "primary"),
    "hieu_luc": (0.8, "primary"),
    "trang_thai_hieu_luc": (0.75, "primary"),
    "doi_tuong": (0.75, "primary"),
    "pham_vi": (0.7, "primary"),
    "thoi_han": (0.65, "important"),
    "dieu_kien": (0.6, "important"),
    "muc": (0.6, "important"),
    "chuyen_tiep": (0.5, "important"),
    "co_quan_ban_hanh": (0.4, "supporting"),
}


class GovClusterStore(Protocol):
    def documents(self, days: int, limit: int) -> list[dict]: ...

    def full_text(self, item_id) -> str: ...

    def already_grouped(self, document_numbers: list[str]) -> set[str]:
        """Documents that already have a per-document cluster group: covered, do not repeat."""

    def cited_cluster_ids(self, document_numbers: list[str], min_confidence: float) -> list[str]: ...

    def rss_clusters(self, cluster_ids: list[str]) -> list[dict]:
        """[{cluster, sheet}] for existing non-gov clusters that have a fact sheet."""

    def find_by_documents(self, document_numbers: list[str]) -> list[dict]:
        """Existing gov clusters that already hold any of these documents, oldest first."""

    def latest_sheet(self, cluster_id: str) -> dict | None: ...

    def save(self, cluster: dict, sheet: dict, *, is_new: bool) -> None: ...

    def fold(self, cluster_id: str, into: str) -> None: ...


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # Mongo returns naive UTC


def _tokens(text: str) -> set[str]:
    plain = "".join(
        c for c in unicodedata.normalize("NFD", (text or "").casefold()) if unicodedata.category(c) != "Mn"
    ).replace("đ", "d")
    return set(re.findall(r"[a-z0-9]+", plain))


def _dedupe(facts: list[dict]) -> list[dict]:
    kept, seen = [], []
    for fact in facts:
        tokens = _tokens(fact.get("sentence", ""))
        if any(len(tokens & s) / max(1, len(tokens | s)) >= _NEAR_DUPLICATE for s in seen):
            continue
        seen.append(tokens)
        kept.append(fact)
    return kept


def _gov_timeline(facts: list[dict]) -> list[dict]:
    """One timeline entry per dated gov fact (effective date, deadlines)."""
    seen, out = set(), []
    for fact in facts:
        key = (fact.get("event_time"), fact["sentence"])
        if fact.get("basis") != "primary_document" or not fact.get("event_time") or key in seen:
            continue
        seen.add(key)
        out.append({
            "date": fact.get("normalized_value") or fact["event_time"],
            "event_time": fact["event_time"],
            "description": fact["sentence"],
            "fact_id": fact.get("fact_id"),
            "source_item_ids": fact.get("citation_source_item_ids", []),
            "independent_source_count": fact.get("independent_source_count", 1),
            "temporal_status": fact.get("temporal_status", "UNKNOWN"),
        })
    return out


def cluster_id_for(anchor_number: str) -> str:
    return "gov-" + hashlib.sha1(anchor_number.encode()).hexdigest()[:16]


def _clean_title(title: str) -> str:
    text = " ".join((title or "").split())
    text = re.sub(r"^(?:V/v|Về việc)\s+", "", text, flags=re.IGNORECASE)
    return (text[:1].upper() + text[1:])[:MAX_TITLE]


class GovClusterService:
    def __init__(self, store: GovClusterStore, window_days: int = WINDOW_DAYS):
        self.store = store
        self.window_days = window_days

    def eligible_documents(self) -> list[dict]:
        """Citizen-facing documents of the window that no per-document group already covers."""
        docs = [
            d for d in self.store.documents(self.window_days, MAX_DOCUMENTS)
            if d.get("document_number") and classify_topic(d.get("title") or "", d.get("topic"), self._summary(d))
        ]
        covered = self.store.already_grouped([d["document_number"] for d in docs])
        return [d for d in docs if d["document_number"] not in covered]

    def run(self, dry_run: bool = False, only: set[str] | None = None) -> dict:
        """`only`: just the groups that contain one of these document numbers
        (the pipeline worker passes the documents that changed)."""
        counters = {"documents": 0, "groups": 0, "merged_groups": 0, "created": 0, "updated": 0,
                    "unchanged": 0, "waiting": 0, "with_rss": 0, "facts": 0}
        docs = self.eligible_documents()
        counters["documents"] = len(docs)
        for group in group_documents(docs):
            if only is not None and not only & {d["document_number"] for d in group.members}:
                continue
            counters["groups"] += 1
            counters["merged_groups"] += group.merged
            outcome = self._sync(group, dry_run)
            counters[outcome["status"]] += 1
            counters["with_rss"] += bool(outcome.get("rss"))
            counters["facts"] += outcome.get("facts", 0)
        return counters

    @staticmethod
    def _summary(doc: dict) -> str:
        extraction = doc.get("extraction") or {}
        return " ".join(str(extraction.get(f) or "") for f in ("beneficiaries_text", "amount_text"))

    def _sync(self, group, dry_run: bool) -> dict:
        members = sorted(group.members, key=lambda d: (d.get("issue_date") or datetime.max, d["document_number"]))
        numbers = [d["document_number"] for d in members]

        existing = self.store.find_by_documents(numbers)
        cluster_id = existing[0]["cluster_id"] if existing else cluster_id_for(numbers[0])
        rss = self.store.rss_clusters(
            [c for c in self.store.cited_cluster_ids(numbers, CITATION_CONFIDENCE) if c != cluster_id]
        )
        facts = self._facts(members, rss)
        if not any(f.get("predicate") not in _HEADER_PREDICATES for f in facts) and not rss:
            return {"status": "waiting"}  # only header facts so far: wait for the text or for news
        content_hash = self._hash(facts, rss)
        latest = self.store.latest_sheet(cluster_id) if existing else None
        if latest and latest.get("content_hash") == content_hash:
            return {"status": "unchanged", "rss": len(rss), "facts": len(facts)}
        if dry_run:
            return {"status": "updated" if existing else "created", "rss": len(rss), "facts": len(facts)}

        cluster = self._cluster(cluster_id, members, rss, group, existing[0] if existing else None)
        # readiness counts what is about the document; context alone cannot carry a video
        substantive = [
            f for f in facts if f.get("predicate") not in _HEADER_PREDICATES and f.get("relevance") != "context"
        ]
        cluster["video_ready"] = len(substantive) >= MIN_VIDEO_FACTS
        cluster["video_blocker"] = (
            None
            if cluster["video_ready"]
            else f"Mới có {len(substantive)} fact về nội dung (cần ≥ {MIN_VIDEO_FACTS}): văn bản chưa có nội dung và tin báo chưa nói đúng chủ đề"
        )
        sheet = self._sheet(cluster, members, rss, facts, content_hash, latest)
        self.store.save(cluster, sheet, is_new=not existing)
        for duplicate in existing[1:]:  # two earlier clusters turned out to be one: keep the oldest
            self.store.fold(duplicate["cluster_id"], cluster_id)
        return {"status": "updated" if existing else "created", "rss": len(rss), "facts": len(facts)}

    def _facts(self, members: list[dict], rss: list[dict]) -> list[dict]:
        gov: list[dict] = []
        for doc in members:
            for fact in extract_facts(doc, self.store.full_text(doc["_id"])):
                score, level = PRIORITY.get(fact["predicate"], (0.5, "important"))
                gov.append({**fact, "priority": {"score": score, "level": level, "reasons": ["primary_document"]}})
        gov.sort(key=lambda f: -f["priority"]["score"])
        news = [
            {**fact, "status": status, "basis": "news"}
            for pair in rss
            for status, key in (("confirmed", "confirmed_facts"), ("single_source", "single_source_facts"))
            for fact in pair["sheet"].get(key, [])
        ]
        documents = [{"document_number": d.get("document_number"), "title": d.get("title")} for d in members]
        # Nothing from the related news is dropped: cases, effects and reactions
        # are what explains and analyses a policy. They are told apart instead:
        # "policy" = about the document itself (rules, amounts, effect),
        # "context" = illustration. Policy facts first, then context.
        for fact in news:
            fact["relevance"] = "policy" if is_policy_fact(fact.get("sentence", ""), documents) else "context"
        news.sort(key=lambda f: (f["relevance"] != "policy", -float((f.get("priority") or {}).get("score", 0.0))))
        # Gov facts first: they win a near-duplicate against the news retelling of the same sentence.
        merged = _dedupe(gov + news)
        confirmed = [f for f in merged if f["status"] == "confirmed"]
        single = [f for f in merged if f["status"] != "confirmed"]
        ordered = confirmed + single
        for index, fact in enumerate(ordered, 1):
            fact["fact_id"] = f"fact_{index:03d}"
        return ordered

    @staticmethod
    def _hash(facts: list[dict], rss: list[dict]) -> str:
        digest = hashlib.sha256()
        for fact in facts:
            digest.update((fact.get("predicate", "") + "|" + fact["sentence"]).encode())
        for pair in sorted(rss, key=lambda p: p["cluster"]["cluster_id"]):
            digest.update(pair["cluster"]["cluster_id"].encode())
        return digest.hexdigest()

    def _cluster(self, cluster_id, members, rss, group, previous) -> dict:
        now = _utcnow()
        first = members[0]
        rss_clusters = [pair["cluster"] for pair in rss]
        started = min([d.get("issue_date") or d.get("first_seen_at") or now for d in members]
                      + [c["first_published_at"] for c in rss_clusters if c.get("first_published_at")])
        last = max([d.get("last_seen_at") or d.get("first_seen_at") or now for d in members]
                   + [c["last_activity_at"] for c in rss_clusters if c.get("last_activity_at")])
        sources = sorted({SOURCE_ID, *(s for c in rss_clusters for s in c.get("source_ids", []))})
        bodies = sorted({(d.get("extraction") or {}).get("issuing_body") for d in members} - {None, ""})
        return {
            "cluster_id": cluster_id,
            "canonical_title": _clean_title(first.get("title")),
            "category_id": None,  # the topical category stays empty; the editorial label is chinh-sach
            "status": "developing",
            "origin": ORIGIN,
            "is_group": True,
            "member_cluster_ids": [c["cluster_id"] for c in rss_clusters],
            "gov_document_numbers": [d["document_number"] for d in members],
            "gov_item_ids": [d["_id"] for d in members],
            "gov_join_reasons": group.reasons,
            "source_ids": sources,
            "source_count": len(sources),
            "article_count": len(members) + sum(c.get("article_count", 0) for c in rss_clusters),
            "representative_item_id": members[0]["_id"],
            "entities": {"people": [], "organizations": bodies, "locations": []},
            "keywords": sorted({kw for c in rss_clusters for kw in (c.get("keywords") or [])})[:20],
            "candidate_tokens": [],
            "first_published_at": started,
            "last_activity_at": last,
            "independent_source_count": len(sources),
            "trend": {"score": 0, "level": "normal"},
            "trend_eligible": True,
            "created_at": (previous or {}).get("created_at", now),
            "updated_at": now,
        }

    @staticmethod
    def _sheet(cluster, members, rss, facts, content_hash, latest) -> dict:
        now = _utcnow()
        confirmed = [f for f in facts if f["status"] == "confirmed"]
        single = [f for f in facts if f["status"] != "confirmed"]
        sheets = [pair["sheet"] for pair in rss]
        return {
            "cluster_id": cluster["cluster_id"],
            "revision": (latest or {}).get("revision", 0) + 1,
            "status": "draft" if facts else "insufficient_data",
            "event": {
                "title": cluster["canonical_title"],
                "category_id": None,
                "started_at": cluster["first_published_at"],
                "last_updated_at": now,
            },
            "confirmed_facts": confirmed,
            "single_source_facts": single,
            "conflicting_facts": [c for s in sheets for c in s.get("conflicting_facts", [])],
            "unknowns": [u for s in sheets for u in s.get("unknowns", [])],
            "timeline": sorted(
                _gov_timeline(facts) + [e for s in sheets for e in s.get("timeline", [])],
                key=lambda e: e.get("event_time") or "",
            ),
            "source_summary": [
                {"source_id": SOURCE_ID, "source_item_id": d["_id"], "contribution": f"Văn bản {d['document_number']}"}
                for d in members
            ] + [e for s in sheets for e in s.get("source_summary", [])],
            "source_cluster_ids": cluster["member_cluster_ids"],
            "grounding_diagnostics": [],
            "content_hash": content_hash,
            "extraction_version": "gov-cluster-v1",
            "created_at": now,
            "updated_at": now,
        }
