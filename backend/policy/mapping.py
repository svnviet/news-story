"""Build policy_cluster_mapping: document <-> cluster <-> categories.

One row per (document, cluster). It denormalizes everything a reader needs
to answer "which clusters cover this document, and where do they sit?" (or
the reverse) without joining four collections: the gov document's identity
and status, the cluster's title and its automatic category, the editorial
categories it was filed under (e.g. "chinh-sach"), and the citation
evidence. Derived data: rows are upserted from the sources each cycle and
rows whose link disappeared are removed.
"""

from typing import Protocol

from policy.references import EXACT_CONFIDENCE
from policy.repositories import ClusterReadRepository, PolicyBriefRepository, PolicyLinkRepository, PolicyMappingRepository


class ClusterCategoriesPort(Protocol):
    def categories_by_cluster(self, cluster_ids: list[str]) -> dict[str, list[str]]:
        """cluster_id -> editorial category ids it is filed under."""


class PolicyMappingService:
    def __init__(
        self,
        links: PolicyLinkRepository,
        briefs: PolicyBriefRepository,
        clusters: ClusterReadRepository,
        categories: ClusterCategoriesPort,
        mappings: PolicyMappingRepository,
    ):
        self.links = links
        self.briefs = briefs
        self.clusters = clusters
        self.categories = categories
        self.mappings = mappings

    def run(self) -> dict:
        pairs = self._group_links(self.links.all_cluster_rows())
        briefs = {b["document_number"]: b for b in self.briefs.tracked(("facts_ready", "awaiting_text"))}
        cluster_ids = sorted({cid for _, cid in pairs})
        clusters = {c["cluster_id"]: c for c in self.clusters.get_any(cluster_ids)}
        categories = self.categories.categories_by_cluster(cluster_ids)
        live: set[tuple[str, str]] = set()
        for (number, cluster_id), agg in pairs.items():
            brief, cluster = briefs.get(number), clusters.get(cluster_id)
            if not brief or not cluster:  # skipped document or cluster no longer exists
                continue
            live.add((number, cluster_id))
            self.mappings.upsert(self._row(number, cluster_id, agg, brief, cluster, categories.get(cluster_id, [])))
        return {"rows": len(live), "removed": self.mappings.delete_stale(live)}

    @staticmethod
    def _group_links(rows: list[dict]) -> dict[tuple[str, str], dict]:
        pairs: dict[tuple[str, str], dict] = {}
        for row in rows:
            agg = pairs.setdefault(
                (row["document_number"], row["cluster_id"]),
                {"articles": 0, "sources": set(), "confidence": 0.0, "first": None, "last": None, "evidence": None},
            )
            agg["articles"] += 1
            agg["sources"].add(row["source_id"])
            published = row.get("published_at")
            if published:
                agg["first"] = min(agg["first"], published) if agg["first"] else published
                agg["last"] = max(agg["last"], published) if agg["last"] else published
            if row.get("confidence", 0) >= agg["confidence"]:
                agg["confidence"], agg["evidence"] = row.get("confidence", 0), row.get("evidence")
        return pairs

    @staticmethod
    def _row(number, cluster_id, agg, brief, cluster, category_ids) -> dict:
        return {
            "document_number": number,
            "gov_item_id": brief.get("gov_item_id"),
            "document_title": brief.get("title"),
            "document_topic": brief.get("topic"),
            "document_status": brief.get("status"),
            "effective_date": brief.get("effective_date"),
            "group_id": brief.get("group_id"),
            "cluster_id": cluster_id,
            "cluster_title": cluster.get("canonical_title"),
            "cluster_auto_category_id": cluster.get("category_id"),
            "cluster_category_ids": sorted(category_ids),
            "match": "exact" if agg["confidence"] >= EXACT_CONFIDENCE else "kind_only",
            "confidence": agg["confidence"],
            "article_count": agg["articles"],
            "source_count": len(agg["sources"]),
            "source_ids": sorted(agg["sources"]),
            "first_article_at": agg["first"],
            "last_article_at": agg["last"],
            "evidence": agg["evidence"],
        }
