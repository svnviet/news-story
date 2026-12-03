"""Orchestration for the policy context. Two independent services:

- PolicyIntakeService: new gov document -> policy brief with sourced facts.
- PolicyLinkService: news articles -> cluster_policy_links for tracked briefs.

They share only the `policy_briefs` collection, so either can run, fail or
scale on its own schedule.
"""

from datetime import timedelta

from policy.facts import build_facts
from policy.references import (
    EXACT_CONFIDENCE,
    KIND_ONLY_CONFIDENCE,
    SHORT_REF_CONFIDENCE,
    extract_document_refs,
    extract_short_refs,
    kind_matches,
    shares_subject,
)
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
    SCAN_LIMIT = 5000

    def __init__(self, gov_items: GovItemRepository, briefs: PolicyBriefRepository, window_days: int = 30):
        self.gov_items = gov_items
        self.briefs = briefs
        self.window_days = window_days

    def run(self, limit: int = 200) -> dict:
        counters = {"facts_ready": 0, "awaiting_text": 0, "skipped": 0}
        # Look at the whole window, not just the newest `limit`: after a bulk
        # crawl the newest `limit` documents are all settled already, and the
        # older ones would never be reached. `limit` caps the work per run.
        candidates = self.gov_items.recent_documents(self.window_days, self.SCAN_LIMIT)
        numbered = [c for c in candidates if c.get("document_number")]
        settled = self.briefs.final_numbers([c["document_number"] for c in numbered])
        retry = self.gov_items.get_many([b["gov_item_id"] for b in self.briefs.awaiting_text(limit)])
        pending = {c["document_number"]: c for c in numbered if c["document_number"] not in settled}
        pending.update({c["document_number"]: c for c in retry if c.get("document_number")})
        for item in list(pending.values())[:limit]:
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
    # Newspapers often report a policy before the portal publishes it (and
    # before the crawler sees it): look this far back from the issue date.
    EARLY_DAYS = 45
    SHORT_REF_WINDOW_DAYS = 60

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
        docs = self.briefs.tracked_docs()
        if not docs:
            return {"scanned": 0, "linked": 0, "resolved": self._resolve_clusters(), "backfilled": 0}
        backfilled = self._backfill(docs)

        # First run starts at the backfill window instead of all history.
        since = self.state.get(self.CHECKPOINT) or utcnow() - timedelta(days=BACKFILL_DAYS)
        items = self.articles.items_since(since, batch)
        linked, touched = self._link(items, docs)
        if items:
            self.state.set(self.CHECKPOINT, items[-1]["first_seen_at"])
        for number in touched:
            self.briefs.set_link_stats(number, self.links.stats(number))
        return {"scanned": len(items), "linked": linked, "resolved": self._resolve_clusters(), "backfilled": backfilled}

    def _backfill(self, docs: dict) -> int:
        """Search the news published before newly tracked documents were seen.
        One pass serves every such document, from the earliest anchor."""
        pending = {b["document_number"]: b for b in self.briefs.needing_backfill()}
        if not pending:
            return 0
        anchors = [(b.get("issue_date") or b.get("created_at") or utcnow()) for b in pending.values()]
        since = min(anchors) - timedelta(days=self.EARLY_DAYS)
        linked = 0
        touched: set[str] = set()
        for items in self.articles.iter_published_since(since, self.BATCH):
            count, found = self._link(items, docs, only=set(pending))
            linked += count
            touched |= found
        for number in touched:
            self.briefs.set_link_stats(number, self.links.stats(number))
        for number in pending:
            self.briefs.mark_backfilled(number)
        return linked

    def _link(self, items: list[dict], docs: dict, only: set[str] | None = None) -> tuple[int, set[str]]:
        """Link articles to the tracked documents in `docs`. `only` keeps just
        those documents' links, but ambiguity is still judged against all."""
        if not items:
            return 0, set()
        by_number_year: dict[str, list[str]] = {}
        for number in docs:
            by_number_year.setdefault("/".join(number.split("/")[:2]), []).append(number)
        texts = self.articles.texts([i["source_item_key"] for i in items])
        clusters = self.articles.clusters_for([i["_id"] for i in items])
        linked = 0
        touched: set[str] = set()
        for item in items:
            body = texts.get(item["source_item_key"], "")
            # The summary is what a headline-level mention ("Thông tư 53") lives in.
            text = "\n".join([item.get("summary_raw") or "", body])
            found = [(*self._resolve(ref, by_number_year), ref.evidence) for ref in extract_document_refs(text)]
            headline = "\n".join([item.get("title_raw") or "", item.get("summary_raw") or "", body[:600]])
            found += [
                (*self._resolve_short(ref, item.get("published_at"), docs, headline), ref.evidence)
                for ref in extract_short_refs("\n".join([item.get("title_raw") or "", text]))
            ]
            for number, confidence, evidence in found:
                if not number or (only is not None and number not in only):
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
                        "evidence": evidence,
                    }
                )
                touched.add(number)
                linked += 1
        return linked, touched

    def _resolve_short(self, ref, published_at, docs: dict, headline: str) -> tuple[str | None, float]:
        """"Thông tư 53" -> the one tracked document with that number and kind,
        issued near the article date, whose subject the article is about.
        Every ministry has its own Thông tư 53, so the topic check is what
        keeps another issuer's circular from being taken for ours."""
        if not published_at:
            return None, 0
        window = timedelta(days=self.SHORT_REF_WINDOW_DAYS)
        matching = []
        for number, doc in docs.items():
            prefix, _, rest = number.partition("/")
            suffix = rest.partition("/")[2]
            if prefix != ref.number or not kind_matches(ref.kind, suffix):
                continue
            issued = doc.get("issue_date")
            if issued is None or abs(published_at - issued) <= window:
                matching.append((number, doc))
        if len(matching) != 1:
            return None, 0
        number, doc = matching[0]
        return (number, SHORT_REF_CONFIDENCE) if shares_subject(doc.get("title") or "", headline) else (None, 0)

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
