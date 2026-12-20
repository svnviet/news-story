"""Keeps cluster groups (pipeline/grouping/) in sync with clustering on its
own, without a human clicking propose/approve/reject
(api/routes_cluster_groups.py) for every candidate. Five jobs, each tick:

1. Propose (same-event): scan open, ungrouped clusters for ones
   ClusterGroupMatcher finds real matches for, and propose a group for
   each (a seed with no match at all is proposed then immediately
   rejected -- nothing worth a review).
2. Resolve (same-event only): for every "same_event" group still
   "proposed", preview what materializing it would produce
   (GroupMaterializer.preview, never persisted) and run that past
   ScriptPlanner's own qna-news content-sufficiency gate *before* ever
   committing to fold a member -- approve only when it would actually
   pass; reject otherwise (members stay free, nothing was ever folded).
3. Reconcile (same-event only): for every "same_event" "materialized"
   group whose synthetic cluster has no video job yet (see _is_frozen --
   once generation starts, a group is frozen), re-run the same matching
   ClusterGroupMatcher.find_candidates used at propose time, anchored to
   the group's ORIGINAL seed cluster only (never re-seeded from a member
   the group has since absorbed -- that transitive chaining is what let a
   group drift into unrelated clusters over enough ticks; see _grow's own
   comment), to grow it with newly-matching clusters
   (ClusterGroupingService.add_members), then re-validate every current
   member's fit against the rest of the group
   (ClusterGroupMatcher.group_fit_score) and drop
   (ClusterGroupingService.remove_members) any that no longer clears
   GROUP_MATCH_THRESHOLD -- the same false-positive risk
   cluster_matcher.py's own docstring calls out at propose time, just
   checked again as the group's membership (and therefore its own
   aggregate profile) keeps changing. A group that shrinks below 2
   members, or no longer passes qna-news's content-sufficiency bar after
   shrinking, is dissolved (remove_members/_dissolve) rather than left a
   permanently-folded group that can never actually produce a video.
4. Flag follow-ups: scan open, unchecked clusters for ones
   FollowupMatcher finds a plausible earlier (closed) occurrence of --
   stamps `possible_followup_of` on the cluster itself for a human to see
   on the dashboard. Pure signal: never merges, blocks, or materializes
   anything. Each cluster is checked exactly once (`followup_checked_at`).
5. Propose topic series: scan ungrouped clusters for ones TopicMatcher
   finds a real keyword-theme match for (different events, same theme)
   and propose a "topic_series" group -- but, unlike job 1, NEVER runs
   the resolve step on it. A topic_series proposal stays "proposed"
   until a human clicks Approve/Reject on the existing /cluster-groups
   review UI; the lower, entity-free threshold TopicMatcher uses is
   noisier by design, so auto-resolving it the way job 2 does for
   same-event groups would be unsafe.

Invoked on its own interval by story-api's own process, same model as
pipeline/auto_publish/worker.py -- see
services/group_proposal_worker_loop.py, wired into api/app.py's lifespan.
No separate process or scheduler to run.

Deliberately does NOT wire a materialized group into
pipeline/auto_publish/worker.py's own selection -- that worker's selector
(pipeline/auto_publish/selector.py) and schedule-item config are untouched
by this change. This worker's job stops at keeping cluster_groups/
story_clusters/fact_sheets correct; feeding a materialized group cluster
into an actual qna-news video is a separate, not-yet-built step."""

import logging
from datetime import datetime, timezone

from settings.config import GROUP_MATCH_THRESHOLD

from .cluster_matcher import group_fit_score

log = logging.getLogger("story_api.group_proposal_worker")

# How many ungrouped open clusters to evaluate as a fresh seed per tick --
# bounds the per-tick matcher cost on a busy news day the same way
# ClusterGroupMatcher.find_candidates already bounds its own candidate pool
# (GROUP_MAX_CANDIDATES). A cluster not reached this tick is just as
# eligible next tick -- nothing about "seed" status is lost by skipping it
# for now.
MAX_NEW_SEEDS_PER_TICK = 20

# Same bound, applied separately to the follow-up-flagging and
# topic-series-proposing jobs so a busy day in one doesn't starve the
# others within the same tick.
MAX_FOLLOWUP_SEEDS_PER_TICK = 20
MAX_NEW_TOPIC_SEEDS_PER_TICK = 20


class GroupProposalWorker:
    def __init__(
        self,
        grouping,
        clusters,
        script_planner,
        video_jobs,
        followup_matcher=None,
        topic_grouping=None,
        legal_case_worker=None,
    ):
        self.grouping = grouping
        self.clusters = clusters
        self.script_planner = script_planner
        self.video_jobs = video_jobs
        # Both optional: existing call sites/tests that only pass the
        # original 4 args keep working unchanged, with jobs 4/5 simply
        # skipped (see run()).
        self.followup_matcher = followup_matcher
        self.topic_grouping = topic_grouping
        # Optional like the two above; runs as the tick's last job (see
        # pipeline/legal_case/worker.py) so case dossiers refresh on the
        # same schedule that gathers clusters.
        self.legal_case_worker = legal_case_worker

    def run(self) -> dict:
        counters = {
            "proposed": 0,
            "approved": 0,
            "rejected": 0,
            "grown": 0,
            "shrunk": 0,
            "dissolved": 0,
            "flagged_followups": 0,
            "topic_proposed": 0,
            "legal_dossiers_built": 0,
            "errors": 0,
        }
        self._propose_new_groups(counters)
        self._resolve_proposed_groups(counters)
        self._reconcile_materialized_groups(counters)
        if self.followup_matcher:
            self._flag_followups(counters)
        if self.topic_grouping:
            self._propose_topic_groups(counters)
        if self.legal_case_worker:
            self._build_legal_dossiers(counters)
        return counters

    def _build_legal_dossiers(self, counters):
        try:
            result = self.legal_case_worker.run()
        except Exception:
            counters["errors"] += 1
            log.warning("group_proposal_worker: legal dossier job failed", exc_info=True)
            return
        counters["legal_dossiers_built"] += result["built"]
        counters["errors"] += result["errors"]

    def _propose_new_groups(self, counters):
        seeds = self.clusters.list(
            query={
                "status": {"$in": ["developing", "active"]},
                "clustering.review_required": {"$ne": True},
                "folded_into_group_id": {"$exists": False},
                "is_group": {"$ne": True},
            },
            limit=MAX_NEW_SEEDS_PER_TICK,
            sort=[("trend.score", -1), ("last_activity_at", -1)],
        )
        for seed in seeds:
            if self.grouping.groups.find_active_for_cluster(seed["cluster_id"]):
                continue
            try:
                group = self.grouping.propose(seed["cluster_id"])
            except Exception:
                counters["errors"] += 1
                log.warning(
                    "group_proposal_worker: propose failed for seed=%s",
                    seed["cluster_id"],
                    exc_info=True,
                )
                continue
            if len(group["member_cluster_ids"]) < 2:
                # No real match (ClusterGroupMatcher found nothing above
                # GROUP_MATCH_THRESHOLD) -- nothing worth a resolve step.
                self.grouping.reject(group["group_id"])
                continue
            counters["proposed"] += 1

    def _would_pass_qna_news(self, group, group_cluster_id=None) -> bool:
        """Whether materializing `group`'s *current* membership would
        clear qna-news.yaml's content_sufficiency gate -- computed via
        GroupMaterializer.preview() (never persisted/folded) and
        ScriptPlanner.build() (the pure-computation half of generate(),
        skipping its script_plan-repository persistence entirely, since a
        preview fact sheet has no real _id for that to key off of).
        False -- never raises -- for a group a member/fact-sheet gap makes
        unresolvable right now; try again once that gap is filled."""
        try:
            _, fact_sheet_doc = self.grouping.materializer.preview(
                group, group_cluster_id=group_cluster_id
            )
        except ValueError:
            return False
        script_plan = self.script_planner.build(fact_sheet_doc, template_id="qna-news")
        return script_plan["status"] != "INSUFFICIENT"

    def _resolve_proposed_groups(self, counters):
        # group_type="same_event" explicitly -- a "topic_series" proposal
        # must never be auto-resolved here (see module docstring job 5).
        for group in self.grouping.list_proposals(
            status="proposed", group_type="same_event"
        ):
            try:
                if self._would_pass_qna_news(group):
                    self.grouping.approve(group["group_id"])
                    counters["approved"] += 1
                else:
                    self.grouping.reject(group["group_id"])
                    counters["rejected"] += 1
            except Exception:
                counters["errors"] += 1
                log.warning(
                    "group_proposal_worker: resolve failed for group=%s",
                    group["group_id"],
                    exc_info=True,
                )

    def _is_frozen(self, group) -> bool:
        """Once a materialized group's synthetic cluster has a video job,
        restructuring it (adding/removing members, which rewrites its
        fact sheet) would pull the rug out from under generation already
        in flight -- freeze it instead, same conservative stance as
        selector.py's own has_video_job exclusion."""
        return bool(self.video_jobs.get(group["materialized_cluster_id"]))

    def _reconcile_materialized_groups(self, counters):
        # group_type="same_event" explicitly -- a materialized
        # "topic_series" group is never grown/shrunk by this job (see
        # module docstring job 5); it stays exactly as a human approved it.
        for group in self.grouping.list_proposals(
            status="materialized", group_type="same_event"
        ):
            if self._is_frozen(group):
                continue
            try:
                self._grow(group, counters)
                self._shrink(group, counters)
            except Exception:
                counters["errors"] += 1
                log.warning(
                    "group_proposal_worker: reconcile failed for group=%s",
                    group["group_id"],
                    exc_info=True,
                )

    def _grow(self, group, counters):
        # Anchored to the group's ORIGINAL seed only -- re-seeding from
        # every absorbed member (as this used to) lets the group's profile
        # drift a little each tick and then matches the NEXT candidate
        # against that drifted profile, chaining transitively into
        # completely unrelated clusters over enough ticks (confirmed live:
        # a Tô Lâm state-visit group chained its way into a BIGBANG concert
        # cluster, a tax-fraud probe, etc., each link individually
        # plausible but the end-to-end chain not). Matching every new
        # candidate against the seed's own fixed profile keeps "grow" true
        # to "more coverage of the SAME event", not "more coverage of
        # whatever the group has drifted into."
        seed = self.clusters.get(group["seed_cluster_id"])
        if not seed:
            return
        new_ids = set()
        for match in self.grouping.matcher.find_candidates(seed):
            candidate_id = match["cluster_id"]
            if candidate_id in group["member_cluster_ids"]:
                continue
            if self.grouping.groups.find_active_for_cluster(
                candidate_id, group_type="same_event"
            ):
                continue
            new_ids.add(candidate_id)
        if not new_ids:
            return
        self.grouping.add_members(group["group_id"], sorted(new_ids))
        counters["grown"] += 1

    def _shrink(self, group, counters):
        # Re-read -- _grow (run just before this, same tick) may have just
        # changed this group's own membership.
        group = self.grouping.get(group["group_id"])
        members = [self.clusters.get(cid) for cid in group["member_cluster_ids"]]
        members_by_id = {member["cluster_id"]: member for member in members if member}
        bad_fits = [
            cluster_id
            for cluster_id, member in members_by_id.items()
            if group_fit_score(
                member,
                [other for cid, other in members_by_id.items() if cid != cluster_id],
            )
            < GROUP_MATCH_THRESHOLD
        ]
        if not bad_fits:
            return
        group = self.grouping.remove_members(group["group_id"], bad_fits)
        counters["shrunk"] += 1
        if group["status"] == "rejected":
            counters["dissolved"] += 1
            return
        if not self._would_pass_qna_news(
            group, group_cluster_id=group["materialized_cluster_id"]
        ):
            # Lost enough depth that the survivors no longer earn
            # qna-news's own content-sufficiency bar (see
            # _evaluate_content_sufficiency's require_multiple_related_events)
            # -- dissolving now frees them for standalone auto-publish
            # instead of leaving a permanently-folded group that can never
            # actually produce a video.
            self.grouping.remove_members(group["group_id"], group["member_cluster_ids"])
            counters["dissolved"] += 1

    def _flag_followups(self, counters):
        """Job 4 (see module docstring): checks each open, not-yet-checked
        cluster against FollowupMatcher once, stamping the result
        regardless of outcome (`followup_checked_at`) so it's never
        re-scored -- v1 is deliberately a one-shot check, not a
        time-decayed re-check, to keep this simple and avoid a cross-field
        Mongo query mongomock (used by this worker's own test suite)
        handles less reliably. A match is pure signal
        (`possible_followup_of`) for a human to see on the cluster's own
        dashboard page -- never merges, blocks, or materializes anything."""
        seeds = self.clusters.list(
            query={
                "status": {"$in": ["developing", "active"]},
                "is_group": {"$ne": True},
                "folded_into_group_id": {"$exists": False},
                "followup_checked_at": {"$exists": False},
            },
            limit=MAX_FOLLOWUP_SEEDS_PER_TICK,
            sort=[("last_activity_at", -1)],
        )
        for seed in seeds:
            try:
                matches = self.followup_matcher.find_candidates(seed)
            except Exception:
                counters["errors"] += 1
                log.warning(
                    "group_proposal_worker: followup check failed for cluster=%s",
                    seed["cluster_id"],
                    exc_info=True,
                )
                continue
            now = datetime.now(timezone.utc)
            changes = {"followup_checked_at": now}
            if matches:
                changes["possible_followup_of"] = [
                    {**match, "flagged_at": now} for match in matches
                ]
                counters["flagged_followups"] += 1
            self.clusters.update(seed["cluster_id"], changes)

    def _propose_topic_groups(self, counters):
        """Job 5 (see module docstring): same shape as
        _propose_new_groups, but against TopicMatcher/self.topic_grouping
        instead of ClusterGroupMatcher/self.grouping, and with no resolve
        step ever called on the result -- a topic_series proposal stays
        "proposed" until a human clicks Approve/Reject on the existing
        /cluster-groups review UI."""
        seeds = self.clusters.list(
            query={
                "status": {"$ne": "merged"},
                "clustering.review_required": {"$ne": True},
                "folded_into_group_id": {"$exists": False},
                "is_group": {"$ne": True},
            },
            limit=MAX_NEW_TOPIC_SEEDS_PER_TICK,
            sort=[("last_activity_at", -1)],
        )
        for seed in seeds:
            if self.topic_grouping.groups.find_active_for_cluster(
                seed["cluster_id"], group_type=self.topic_grouping.group_type
            ):
                continue
            try:
                group = self.topic_grouping.propose(seed["cluster_id"])
            except Exception:
                counters["errors"] += 1
                log.warning(
                    "group_proposal_worker: topic propose failed for seed=%s",
                    seed["cluster_id"],
                    exc_info=True,
                )
                continue
            if len(group["member_cluster_ids"]) < 2:
                # No real theme match (TopicMatcher found nothing above
                # TOPIC_MATCH_THRESHOLD) -- nothing worth a review.
                self.topic_grouping.reject(group["group_id"])
                continue
            counters["topic_proposed"] += 1
            # Deliberately never calls _would_pass_qna_news/approve here --
            # topic_series stays "proposed" for a human (see module
            # docstring job 5).
