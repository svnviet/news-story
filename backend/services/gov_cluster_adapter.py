"""Implements policy.gov_clusters.GovClusterStore on top of the story
repositories, so policy/ never imports story code. Writes a synthetic cluster,
its fact sheet and the "chinh-sach" label; reads gov documents and the RSS
clusters that cite them."""

from policy.gov_clusters import ASSIGNED_BY, CATEGORY_ID, ORIGIN
from policy.repositories import GovItemRepository, PolicyLinkRepository
from repositories import (
    ClusterCategoryMapRepository,
    ClusterGroupRepository,
    ClusterRepository,
    FactSheetRepository,
)


class GovClusterAdapter:
    def __init__(self, db):
        self.gov_items = GovItemRepository(db)
        self.links = PolicyLinkRepository(db)
        self.clusters = ClusterRepository(db)
        self.sheets = FactSheetRepository(db)
        self.categories = ClusterCategoryMapRepository(db)
        self.groups = ClusterGroupRepository(db)

    def documents(self, days: int, limit: int) -> list[dict]:
        return self.gov_items.recent_documents(days, limit)

    def full_text(self, item_id) -> str:
        return self.gov_items.full_text(item_id)

    def already_grouped(self, document_numbers: list[str]) -> set[str]:
        rows = self.groups.collection.find(
            {"group_type": "policy", "policy_document_number": {"$in": document_numbers}, "status": {"$ne": "rejected"}},
            {"policy_document_number": 1},
        )
        return {row["policy_document_number"] for row in rows}

    def cited_cluster_ids(self, document_numbers: list[str], min_confidence: float) -> list[str]:
        found: set[str] = set()
        for number in document_numbers:
            found.update(self.links.cluster_ids(number, min_confidence))
        return sorted(found)

    def sheet_revisions(self, cluster_ids: list[str]) -> dict[str, int]:
        return {
            cluster_id: (self.sheets.get_latest(cluster_id) or {}).get("revision", 0)
            for cluster_id in cluster_ids
        }

    def rss_clusters(self, cluster_ids: list[str]) -> list[dict]:
        out = []
        for cluster_id in cluster_ids:
            cluster = self.clusters.get(cluster_id)
            if not cluster or cluster.get("origin") == ORIGIN:
                continue
            sheet = self.sheets.get_latest(cluster_id)
            if sheet and (sheet.get("confirmed_facts") or sheet.get("single_source_facts")):
                out.append({"cluster": cluster, "sheet": sheet})
        return out

    def find_by_documents(self, document_numbers: list[str]) -> list[dict]:
        return list(
            self.clusters.collection.find(
                {"origin": ORIGIN, "gov_document_numbers": {"$in": document_numbers},
                 "folded_into_group_id": {"$exists": False}}
            ).sort("created_at", 1)
        )

    def latest_sheet(self, cluster_id: str) -> dict | None:
        return self.sheets.get_latest(cluster_id)

    def save(self, cluster: dict, sheet: dict, *, is_new: bool) -> None:
        if is_new:
            self.clusters.create(cluster)
        else:
            self.clusters.update(
                cluster["cluster_id"],
                {k: v for k, v in cluster.items() if k not in ("cluster_id", "created_at")},
            )
        self.sheets.create(sheet)
        self.categories.assign(
            cluster["cluster_id"], CATEGORY_ID, assigned_by=ASSIGNED_BY,
            meta={"origin": ORIGIN, "documents": cluster["gov_document_numbers"]},
        )

    def fold(self, cluster_id: str, into: str) -> None:
        self.clusters.update(cluster_id, {"folded_into_group_id": into})
