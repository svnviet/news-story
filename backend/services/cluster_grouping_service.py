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
    def __init__(self, clusters, groups, matcher, materializer, group_type="same_event"):
        self.clusters = clusters
        self.groups = groups
        self.matcher = matcher
        self.materializer = materializer
        # Scopes every "already in an active group" membership check to
        # this instance's own type -- see find_active_for_cluster's own
        # docstring. Lets a cluster be a "same_event" member and a
        # "topic_series" member at once: StoryApiServices wires up two
        # ClusterGroupingService instances (one per matcher/group_type)
        # sharing the same clusters/groups/materializer, and neither
        # instance's propose()/add_members() ever locks a cluster against
        # the other type.
        self.group_type = group_type

    def propose(self, seed_cluster_id: str) -> dict:
        """Scores candidates against the seed via self.matcher and
        records a "proposed" group for a human to review. Raises
        ClusterGroupAlreadyExists if the seed is already a member of an
        unresolved group OF THIS SAME group_type -- propose again from
        that group's own materialized/rejected outcome instead of
        creating an overlapping one."""
        seed = self.clusters.get(seed_cluster_id)
        if not seed:
            raise ClusterNotFound(seed_cluster_id)
        existing = self.groups.find_active_for_cluster(
            seed_cluster_id, group_type=self.group_type
        )
        if existing:
            raise ClusterGroupAlreadyExists(existing["group_id"])

        # A matched candidate already spoken for by another group of the
        # same type is dropped rather than failing the whole proposal --
        # the seed can still usefully group with whichever of its matches
        # are free.
        matches = [
            match
            for match in self.matcher.find_candidates(seed)
            if not self.groups.find_active_for_cluster(
                match["cluster_id"], group_type=self.group_type
            )
        ]
        now = datetime.now(timezone.utc)
        group = {
            "group_id": f"grp_{uuid.uuid4().hex[:16]}",
            "status": "proposed",
            "group_type": self.group_type,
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

    def list_proposals(
        self, status: str | None = None, group_type: str | None = None
    ) -> list[dict]:
        return self.groups.list(status=status, group_type=group_type)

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

    def list_with_members(
        self, status: str | None = None, group_type: str | None = None
    ) -> list[dict]:
        return [
            self._with_members(group)
            for group in self.list_proposals(status=status, group_type=group_type)
        ]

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

    def add_members(self, group_id: str, candidate_cluster_ids: list[str]) -> dict:
        """Grows a "proposed" or "materialized" group with clusters found
        after it was first proposed -- GroupProposalWorker's own use case:
        a multi-day developing story keeps producing new clusters
        clustering itself can't retroactively fold into an existing one
        (see cluster_matcher.py's module docstring). Already a member, or
        already claimed by another active group, is silently dropped --
        same discipline as propose()'s own match filtering. No-op (returns
        the group unchanged, no rematerialize) if nothing new survives
        that filter. A "materialized" group is rematerialized in place
        (same materialized_cluster_id), so anything already pointing at
        it keeps pointing at the same id."""
        group = self.get(group_id)
        new_ids = [
            cluster_id
            for cluster_id in candidate_cluster_ids
            if cluster_id not in group["member_cluster_ids"]
            and not self.groups.find_active_for_cluster(
                cluster_id, group_type=self.group_type
            )
        ]
        if not new_ids:
            return group
        previous_member_ids = group["member_cluster_ids"]
        group = self.groups.update(
            group_id, {"member_cluster_ids": previous_member_ids + new_ids}
        )
        if group["status"] == "materialized":
            self.materializer.rematerialize(
                group, group["materialized_cluster_id"], previous_member_ids
            )
        return group

    def remove_members(self, group_id: str, cluster_ids: list[str]) -> dict:
        """Corrects a group whose matching heuristic let in a false
        positive (cluster_matcher.py's own docstring: expected and
        intentional at propose time) or that no longer fits as the group
        grew (GroupProposalWorker's periodic
        ClusterGroupMatcher.group_fit_score re-check). Unfolds every
        removed cluster immediately, regardless of the group's status --
        free for standalone auto-publish again. Dropping below 2 members
        dissolves the whole group instead of leaving an unmergeable
        single-member group materialized (approve()'s own floor)."""
        group = self.get(group_id)
        removed = [cid for cid in cluster_ids if cid in group["member_cluster_ids"]]
        if not removed:
            return group
        previous_member_ids = group["member_cluster_ids"]
        remaining = [cid for cid in previous_member_ids if cid not in removed]
        if len(remaining) < 2:
            return self._dissolve(group, previous_member_ids)

        group = self.groups.update(group_id, {"member_cluster_ids": remaining})
        for cluster_id in removed:
            self.clusters.unset(cluster_id, ["folded_into_group_id"])
        if group["status"] == "materialized":
            self.materializer.rematerialize(
                group, group["materialized_cluster_id"], previous_member_ids
            )
        return group

    def _dissolve(self, group: dict, previous_member_ids: list[str]) -> dict:
        """Every member unfolded and free again, the group marked
        "rejected" (terminal -- find_active_for_cluster/list_active both
        stop considering it), and the synthetic cluster (if this group had
        ever been materialized) closed so it can never surface as a video
        candidate on its own either. Never called while the synthetic
        cluster already has a video job -- GroupProposalWorker checks that
        before it ever calls add_members/remove_members on a materialized
        group."""
        for cluster_id in previous_member_ids:
            self.clusters.unset(cluster_id, ["folded_into_group_id"])
        if group.get("materialized_cluster_id"):
            self.clusters.update(group["materialized_cluster_id"], {"status": "closed"})
        return self.groups.update(group["group_id"], {"status": "rejected"})
