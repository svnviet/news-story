"""Implements policy.group_sync.ClusterGroupPort on top of the existing
cluster-group machinery (group_type "policy"), so policy/ itself never
imports story code. Reuses ClusterGroupingService.add_members/approve, which
already rematerialize a materialized group in place."""

import uuid
from datetime import datetime, timezone

from pipeline.grouping.group_materializer import GroupMaterializer
from repositories import (
    ClusterCategoryMapRepository,
    ClusterGroupRepository,
    ClusterRepository,
    FactSheetRepository,
)
from services.cluster_grouping_service import ClusterGroupingService

GROUP_TYPE = "policy"


class PolicyClusterGroupAdapter:
    def __init__(self, db):
        self.clusters = ClusterRepository(db)
        self.video_jobs = db.cluster_video_jobs
        self.groups = ClusterGroupRepository(db)
        materializer = GroupMaterializer(self.clusters, FactSheetRepository(db))
        # matcher unused: membership comes from explicit document citations.
        self.grouping = ClusterGroupingService(
            self.clusters, self.groups, matcher=None, materializer=materializer, group_type=GROUP_TYPE
        )

    def eligible_cluster_ids(self, cluster_ids: list[str]) -> list[str]:
        """Skip missing clusters and ones already folded into another group
        (folding is single-valued: joining would overwrite that fold)."""
        eligible = []
        for cluster_id in cluster_ids:
            cluster = self.clusters.get(cluster_id)
            if cluster and not cluster.get("folded_into_group_id") and not cluster.get("is_group"):
                eligible.append(cluster_id)
        return eligible

    def _covered(self, cluster_ids: list[str]) -> set[str]:
        """Clusters that already have a video: re-using them would repeat it."""
        return set(self.video_jobs.distinct("cluster_id", {"cluster_id": {"$in": cluster_ids}}))

    def find_policy_group(self, document_number: str) -> dict | None:
        return self.groups.find_by_policy_document(document_number)

    def create_policy_group(self, document_number: str, title: str, cluster_ids: list[str]) -> dict:
        now = datetime.now(timezone.utc)
        return self.groups.create(
            {
                "group_id": f"grp_{uuid.uuid4().hex[:16]}",
                "status": "proposed",
                "group_type": GROUP_TYPE,
                "policy_document_number": document_number,
                "seed_cluster_id": cluster_ids[0],
                "member_cluster_ids": list(cluster_ids),
                "canonical_title": title,
                "category_id": None,
                "match_details": [],
                "materialized_cluster_id": None,
                "created_at": now,
                "updated_at": now,
            }
        )

    def add_members(self, group_id: str, cluster_ids: list[str]) -> dict:
        return self.grouping.add_members(group_id, cluster_ids)

    def materialize(self, group_id: str) -> dict:
        group = self.grouping.get(group_id)
        covered = self._covered(group["member_cluster_ids"])
        if covered:
            group = self.grouping.remove_members(group_id, sorted(covered))
            if group["status"] == "rejected":  # fewer than 2 uncovered clusters left
                raise ValueError("not enough clusters without an existing video")
        return self.grouping.approve(group_id)


class PolicyCategoryAdapter:
    """policy.classifier.CategoryPort over the cluster_category_map table."""

    def __init__(self, db, category_id: str):
        self.category_id = category_id
        self.map = ClusterCategoryMapRepository(db)

    def assigned_cluster_ids(self, cluster_ids: list[str]) -> set[str]:
        rows = self.map.collection.find(
            {"category_id": self.category_id, "cluster_id": {"$in": cluster_ids}}, {"cluster_id": 1}
        )
        return {row["cluster_id"] for row in rows}

    def assign(self, cluster_id: str, assigned_by: str, meta: dict) -> None:
        self.map.assign(cluster_id, self.category_id, assigned_by=assigned_by, meta=meta)

    def categories_by_cluster(self, cluster_ids: list[str]) -> dict[str, list[str]]:
        return self.map.category_ids_by_cluster(cluster_ids)
