"""Keep one cluster group per government document, so each new article
about a document lands in the group that feeds the analysis video.

The only place the policy context touches the story pipeline, and only
through ClusterGroupPort: this module never imports cluster/group code.
A group is created as soon as 2+ clusters cite the document and is
materialized (becoming a video candidate) right away: many government PDFs
are scanned images with no extractable text, so waiting for document facts
would block them forever. The brief records the basis -- `document_facts`
when the document text was read, `news_only` otherwise -- so downstream
steps can tell the two apart.
"""

from typing import Protocol

from policy.references import FOCUSED_COVERAGE
from policy.repositories import PolicyBriefRepository, PolicyLinkRepository

ASSIGNED_BY = "policy-group"

MIN_CONFIDENCE = 0.9  # exact "number/year/SUFFIX" citations only
MIN_CLUSTERS = 2  # a group needs at least two clusters (merge floor)


class ClusterGroupPort(Protocol):
    def eligible_cluster_ids(self, cluster_ids: list[str]) -> list[str]:
        """Existing clusters that may join a group (not folded elsewhere)."""

    def find_policy_group(self, document_number: str) -> dict | None: ...

    def create_policy_group(self, document_number: str, title: str, cluster_ids: list[str]) -> dict: ...

    def add_members(self, group_id: str, cluster_ids: list[str]) -> dict: ...

    def materialize(self, group_id: str) -> dict:
        """Raises ValueError when a member has no fact sheet yet."""


class SyntheticClusterCategoryPort(Protocol):
    def assign(self, cluster_id: str, assigned_by: str, meta: dict) -> None: ...


class PolicyGroupSyncService:
    def __init__(
        self,
        briefs: PolicyBriefRepository,
        links: PolicyLinkRepository,
        groups: ClusterGroupPort,
        categories: SyntheticClusterCategoryPort | None = None,
    ):
        self.categories = categories
        self.briefs = briefs
        self.links = links
        self.groups = groups

    def run(self) -> dict:
        counters = {"created": 0, "grown": 0, "materialized": 0, "waiting": 0}
        for brief in self.briefs.tracked(statuses=("facts_ready", "awaiting_text")):
            number = brief["document_number"]
            # Only clusters about the document itself; a story that merely
            # names it in passing would drag the video off topic.
            focused = self.links.focused_cluster_ids(number, brief.get("title") or "", MIN_CONFIDENCE, FOCUSED_COVERAGE)
            cluster_ids = self.groups.eligible_cluster_ids(focused)
            group = self.groups.find_policy_group(number)
            if group is None:
                if len(cluster_ids) < MIN_CLUSTERS:
                    continue
                group = self.groups.create_policy_group(number, brief.get("title") or number, cluster_ids)
                counters["created"] += 1
            else:
                new_ids = [c for c in cluster_ids if c not in group["member_cluster_ids"]]
                if new_ids:
                    group = self.groups.add_members(group["group_id"], new_ids)
                    counters["grown"] += 1
            self.briefs.set_group(number, group["group_id"])
            basis = "document_facts" if brief["status"] == "facts_ready" else "news_only"
            if group["status"] == "proposed":
                if self._materialize(number, group, basis):
                    counters["materialized"] += 1
                    group = self.groups.find_policy_group(number)
                else:
                    counters["waiting"] += 1
            self._file_synthetic_cluster(number, group)
        return counters

    def _file_synthetic_cluster(self, number: str, group: dict) -> None:
        """The materialized group's own cluster is what auto-publish picks,
        so it must sit in the policy category like its member clusters."""
        cluster_id = group.get("materialized_cluster_id")
        if self.categories and group["status"] == "materialized" and cluster_id:
            self.categories.assign(cluster_id, ASSIGNED_BY, {"document_number": number})

    def _materialize(self, number: str, group: dict, basis: str) -> bool:
        try:
            self.groups.materialize(group["group_id"])
        except ValueError as exc:  # a member has no fact sheet / nothing uncovered left
            self.briefs.set_group_blocker(number, str(exc))
            return False
        self.briefs.set_group_blocker(number, None)
        self.briefs.set_group_basis(number, basis)
        return True
