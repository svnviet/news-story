"""Orchestrates proposing, reviewing, and materializing same-event cluster
groups -- the human-reviewed step between ClusterGroupMatcher's raw
candidate scoring and GroupMaterializer's merge, so a group only ever
becomes a video after someone confirms the matched clusters really are the
same event (cluster_matcher.py's own scoring allows false positives on
purpose, e.g. two unrelated stories sharing one mentioned official)."""

import uuid
from datetime import datetime, timezone

from settings.exceptions import ClusterGroupNotFound, ClusterNotFound


class ClusterGroupAlreadyExists(Exception):
    pass


class ClusterGroupingService:
    def __init__(self, clusters, groups, matcher, materializer):
        self.clusters = clusters
        self.groups = groups
        self.matcher = matcher
        self.materializer = materializer

    def propose(self, seed_cluster_id: str) -> dict:
        """Scores candidates against the seed via ClusterGroupMatcher and
        records a "proposed" group for a human to review. Raises
        ClusterGroupAlreadyExists if the seed is already a member of an
        unresolved group -- propose again from that group's own
        materialized/rejected outcome instead of creating an overlapping
        one."""
        seed = self.clusters.get(seed_cluster_id)
        if not seed:
            raise ClusterNotFound(seed_cluster_id)
        existing = self.groups.find_active_for_cluster(seed_cluster_id)
        if existing:
            raise ClusterGroupAlreadyExists(existing["group_id"])

        # A matched candidate already spoken for by another group is
        # dropped rather than failing the whole proposal -- the seed can
        # still usefully group with whichever of its matches are free.
        matches = [
            match
            for match in self.matcher.find_candidates(seed)
            if not self.groups.find_active_for_cluster(match["cluster_id"])
        ]
        now = datetime.now(timezone.utc)
        group = {
            "group_id": f"grp_{uuid.uuid4().hex[:16]}",
            "status": "proposed",
            "seed_cluster_id": seed_cluster_id,
            "member_cluster_ids": [seed_cluster_id] + [m["cluster_id"] for m in matches],
            "canonical_title": seed.get("canonical_title"),
            "category_id": seed.get("category_id"),
            "match_details": matches,
            "materialized_cluster_id": None,
            "created_at": now,
            "updated_at": now,
        }
        return self.groups.create(group)

    def list_proposals(self, status: str | None = None) -> list[dict]:
        return self.groups.list(status=status)

    def get(self, group_id: str) -> dict:
        group = self.groups.get(group_id)
        if not group:
            raise ClusterGroupNotFound(group_id)
        return group

    def _member_summary(self, cluster_id: str) -> dict:
        """Just enough of a member cluster for the review UI to show a
        human something more useful than a bare id -- never raises on a
        cluster that's since been deleted/merged away, since a stale
        reference shouldn't make the whole group unviewable."""
        cluster = self.clusters.get(cluster_id)
        if not cluster:
            return {
                "cluster_id": cluster_id,
                "canonical_title": None,
                "category_id": None,
                "article_count": None,
                "status": None,
                "missing": True,
            }
        return {
            "cluster_id": cluster_id,
            "canonical_title": cluster.get("canonical_title"),
            "category_id": cluster.get("category_id"),
            "article_count": cluster.get("article_count"),
            "status": cluster.get("status"),
        }

    def _with_members(self, group: dict) -> dict:
        return {
            **group,
            "members": [self._member_summary(cid) for cid in group["member_cluster_ids"]],
        }

    def get_detail(self, group_id: str) -> dict:
        return self._with_members(self.get(group_id))

    def list_with_members(self, status: str | None = None) -> list[dict]:
        return [self._with_members(group) for group in self.list_proposals(status=status)]

    def approve(self, group_id: str) -> dict:
        """Materializes the group into a synthetic cluster + merged fact
        sheet. Idempotent: approving an already-materialized group just
        returns it unchanged rather than merging a second time."""
        group = self.get(group_id)
        if group["status"] == "materialized":
            return group
        if len(group["member_cluster_ids"]) < 2:
            raise ValueError("A group needs at least 2 member clusters to be worth materializing")
        cluster_doc = self.materializer.materialize(group)
        return self.groups.update(
            group_id,
            {"status": "materialized", "materialized_cluster_id": cluster_doc["cluster_id"]},
        )

    def reject(self, group_id: str) -> dict:
        self.get(group_id)
        return self.groups.update(group_id, {"status": "rejected"})
