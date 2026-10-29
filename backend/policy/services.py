"""Orchestration for the policy context. Two independent services:

- PolicyIntakeService: new gov document -> policy brief with sourced facts.
- PolicyLinkService: news articles -> cluster_policy_links for tracked briefs.

They share only the `policy_briefs` collection, so either can run, fail or
scale on its own schedule.
"""

from datetime import timedelta

from policy.facts import build_facts
from policy.references import EXACT_CONFIDENCE, KIND_ONLY_CONFIDENCE, extract_document_refs, kind_matches
from policy.relevance import classify_topic
from policy.repositories import (
    GovItemRepository,
    NewsArticleRepository,
    PolicyBriefRepository,
    PolicyLinkRepository,
    PolicyStateRepository,
    utcnow,
)

BACKFILL_DAYS = 30
MIN_FACTS = 2  # a brief with fewer sourced facts is not worth a script


class PolicyIntakeService:
    def __init__(self, gov_items: GovItemRepository, briefs: PolicyBriefRepository, window_days: int = 30):
        self.gov_items = gov_items
        self.briefs = briefs
        self.window_days = window_days

    def run(self, limit: int = 200) -> dict:
        counters = {"facts_ready": 0, "awaiting_text": 0, "skipped": 0}
        candidates = self.gov_items.recent_documents(self.window_days, limit)
        numbered = [c for c in candidates if c.get("document_number")]
        settled = self.briefs.final_numbers([c["document_number"] for c in numbered])
        retry = self.gov_items.get_many([b["gov_item_id"] for b in self.briefs.awaiting_text(limit)])
        pending = {c["document_number"]: c for c in numbered if c["document_number"] not in settled}
        pending.update({c["document_number"]: c for c in retry if c.get("document_number")})
        for item in pending.values():
            counters[self._process(item)] += 1
        return counters

    def _process(self, item: dict) -> str:
        number = item["document_number"]
        topic = classify_topic(item.get("title") or "", item.get("topic"), self._summary(item))
        if not topic:
            self.briefs.upsert(number, self._base(item, "skipped", None) | {"skip_reason": "not_citizen_facing"})
            return "skipped"
        if not (item.get("extraction") or {}).get("has_text"):
            self.briefs.upsert(number, self._base(item, "awaiting_text", topic))
            return "awaiting_text"
        facts = build_facts(item, self.gov_items.full_text(item["_id"]))
        if len(facts) < MIN_FACTS:
            self.briefs.upsert(number, self._base(item, "awaiting_text", topic))
            return "awaiting_text"
        self.briefs.upsert(number, self._base(item, "facts_ready", topic) | {"facts": facts})
        return "facts_ready"

    @staticmethod
    def _summary(item: dict) -> str:
        extraction = item.get("extraction") or {}
        return " ".join(str(extraction.get(f) or "") for f in ("beneficiaries_text", "amount_text"))

    @staticmethod
    def _base(item: dict, status: str, topic: str | None) -> dict:
        return {
            "status": status,
            "topic": topic,
            "gov_item_id": item["_id"],
            "title": item.get("title"),
            "issue_date": item.get("issue_date"),
            "effective_date": (item.get("extraction") or {}).get("effective_date"),
            "url": item.get("canonical_url"),
        }


class PolicyLinkService:
    CHECKPOINT = "link_checkpoint"
    BATCH = 5000

    def __init__(
        self,
        briefs: PolicyBriefRepository,
        links: PolicyLinkRepository,
        articles: NewsArticleRepository,
        state: PolicyStateRepository,
    ):
        self.briefs = briefs
        self.links = links
        self.articles = articles
        self.state = state

    def run(self, batch: int = BATCH) -> dict:
        numbers = self.briefs.tracked_numbers()
        if not numbers:
            return {"scanned": 0, "linked": 0, "resolved": self._resolve_clusters()}
        by_number_year: dict[str, list[str]] = {}
        for number in numbers:
            by_number_year.setdefault("/".join(number.split("/")[:2]), []).append(number)

        # First run starts at the backfill window instead of all history.
        since = self.state.get(self.CHECKPOINT) or utcnow() - timedelta(days=BACKFILL_DAYS)
        items = self.articles.items_since(since, batch)
        texts = self.articles.texts([i["source_item_key"] for i in items])
        clusters = self.articles.clusters_for([i["_id"] for i in items])
        linked = 0
        touched: set[str] = set()
        for item in items:
            for ref in extract_document_refs(texts.get(item["source_item_key"], "")):
                number, confidence = self._resolve(ref, by_number_year)
                if not number:
                    continue
                self.links.upsert(
                    {
                        "source_item_id": item["_id"],
                        "document_number": number,
                        "cluster_id": clusters.get(str(item["_id"])),
                        "source_id": item["source_id"],
                        "published_at": item.get("published_at"),
                        "title": item.get("title_raw"),
                        "url": item.get("canonical_url"),
                        "confidence": confidence,
                        "evidence": ref.evidence,
                    }
                )
                touched.add(number)
                linked += 1
        if items:
            self.state.set(self.CHECKPOINT, items[-1]["first_seen_at"])
        for number in touched:
            self.briefs.set_link_stats(number, self.links.stats(number))
        return {"scanned": len(items), "linked": linked, "resolved": self._resolve_clusters()}

    @staticmethod
    def _resolve(ref, by_number_year: dict[str, list[str]]) -> tuple[str | None, float]:
        candidates = by_number_year.get(ref.number_year, [])
        if ref.full_number:
            return (ref.full_number, EXACT_CONFIDENCE) if ref.full_number in candidates else (None, 0)
        # No suffix in the article: accept only an unambiguous kind match.
        matching = [c for c in candidates if kind_matches(ref.kind, c.partition(ref.number_year + "/")[2])]
        return (matching[0], KIND_ONLY_CONFIDENCE) if len(matching) == 1 else (None, 0)

    def _resolve_clusters(self, limit: int = 2000) -> int:
        """Fill cluster_id for links whose article was not clustered yet."""
        pending = self.links.unresolved(limit)
        mapping = self.articles.clusters_for([row["source_item_id"] for row in pending])
        resolved = 0
        for row in pending:
            cluster_id = mapping.get(str(row["source_item_id"]))
            if cluster_id:
                self.links.set_cluster(row["_id"], cluster_id)
                resolved += 1
        return resolved
