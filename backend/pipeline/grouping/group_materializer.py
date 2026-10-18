"""Turns an approved ClusterGroup into a synthetic cluster + merged fact
sheet, so the rest of the video pipeline (ScriptPlanner, build_story_plan,
VideoPublishService) can consume a group of same-event clusters exactly
like it already consumes a single cluster -- no downstream changes needed.

This is the one place the two "different reasons to change" from
cluster_matcher.py meet on purpose: cluster_matcher.py only ever decides
*which* clusters belong together; this module only ever decides *how* to
merge their already-decided data. Keeping them separate means a change to
the matching heuristic can never accidentally change what a merge produces,
and vice versa.
"""

import re
import unicodedata
import uuid
from collections import Counter
from datetime import datetime, timezone

# Same near-duplicate heuristic as script_planner.py's _distinct_timeline
# and fact_sheet_service.py's _build_timeline -- token-overlap on
# diacritic-stripped text, not exact string match. Needed here because
# member clusters describing the same event routinely produce near-
# identical sentences from different source articles (e.g. every
# publisher's own phrasing of "Bộ GD&ĐT công bố dự thảo..."), which would
# otherwise double up once their fact sheets are concatenated.
_NEAR_DUPLICATE_THRESHOLD = 0.65


def _normalized_tokens(text: str) -> set[str]:
    normalized = "".join(
        ch
        for ch in unicodedata.normalize("NFD", (text or "").casefold())
        if unicodedata.category(ch) != "Mn"
    ).replace("đ", "d")
    return set(re.findall(r"[a-z0-9]+", normalized))


def _dedupe_by_sentence(items: list[dict], text_field: str) -> list[dict]:
    kept, seen_token_sets = [], []
    for item in items:
        tokens = _normalized_tokens(item.get(text_field, ""))
        if any(
            len(tokens & previous) / max(1, len(tokens | previous))
            >= _NEAR_DUPLICATE_THRESHOLD
            for previous in seen_token_sets
        ):
            continue
        seen_token_sets.append(tokens)
        kept.append(item)
    return kept


class GroupMaterializer:
    def __init__(self, cluster_repository, fact_sheet_repository):
        self.clusters = cluster_repository
        self.fact_sheets = fact_sheet_repository

    def _load_members(self, member_ids: list[str]) -> tuple[list[dict], list[dict]]:
        """Raises ValueError if any member cluster, or any member cluster's
        fact sheet, is missing -- a group can't produce a usable video with
        a gap in its source material. Shared by preview()/materialize() and
        by GroupProposalWorker's own content-sufficiency pre-check, so both
        paths fail the exact same way on the exact same gap."""
        members = [self.clusters.get(cluster_id) for cluster_id in member_ids]
        missing_clusters = [
            cluster_id
            for cluster_id, member in zip(member_ids, members)
            if not member
        ]
        if missing_clusters:
            raise ValueError(f"Member cluster(s) not found: {missing_clusters}")

        fact_sheets = [self.fact_sheets.get_latest(cluster_id) for cluster_id in member_ids]
        missing_sheets = [
            cluster_id for cluster_id, sheet in zip(member_ids, fact_sheets) if not sheet
        ]
        if missing_sheets:
            raise ValueError(f"Cluster(s) have no fact sheet yet: {missing_sheets}")
        return members, fact_sheets

    def preview(self, group: dict, group_cluster_id: str | None = None) -> tuple[dict, dict]:
        """Builds (never persists, never folds anything) the synthetic
        cluster + merged fact sheet `materialize()`/`rematerialize()` would
        produce for `group`'s *current* member_cluster_ids. Lets a caller
        evaluate a group's membership -- GroupProposalWorker's
        content-sufficiency pre-check before ever approving a proposal, or
        before committing to grow/shrink an already-materialized one --
        without risking folding/unfolding a member into a group that turns
        out unusable. group_cluster_id: pass an already-materialized
        group's own id to preview what rematerialize() would produce for it;
        omitted (the default), a fresh id is minted, matching what
        materialize() would create for a brand-new group."""
        group_cluster_id = group_cluster_id or f"group_{uuid.uuid4().hex}"
        members, fact_sheets = self._load_members(group["member_cluster_ids"])
        cluster_doc = self._build_cluster(group_cluster_id, group, members)
        fact_sheet_doc = self._build_fact_sheet(group_cluster_id, members, fact_sheets)
        return cluster_doc, fact_sheet_doc

    def materialize(self, group: dict) -> dict:
        """Builds and persists the synthetic cluster + merged fact sheet
        for an approved group, then marks every member cluster as folded
        into it (so pipeline/auto_publish/selector.py stops offering them
        as standalone video candidates). Returns the new cluster document.

        Raises ValueError if any member cluster, or any member cluster's
        fact sheet, is missing -- a group can't produce a usable video with
        a gap in its source material."""
        cluster_doc, fact_sheet_doc = self.preview(group)
        self.clusters.create(cluster_doc)
        self.fact_sheets.create(fact_sheet_doc)
        for cluster_id in group["member_cluster_ids"]:
            self.clusters.update(cluster_id, {"folded_into_group_id": cluster_doc["cluster_id"]})
        return cluster_doc

    def rematerialize(
        self, group: dict, group_cluster_id: str, previous_member_ids: list[str]
    ) -> dict:
        """Re-builds an ALREADY materialized group's synthetic cluster +
        fact sheet in place (same group_cluster_id, never a new one) after
        ClusterGroupingService.add_members/remove_members changed its
        member_cluster_ids -- a developing story keeps producing new
        clusters clustering itself can't retroactively fold in, and a
        matching heuristic that let in a false positive (see
        cluster_matcher.py's own docstring) needs a way back out. Updates
        the cluster doc's aggregate fields in place (created_at is kept,
        not reset to now) and inserts a new, higher-revision fact sheet --
        FactSheetRepository.create supersedes the previous revision for the
        same cluster_id automatically, same as any other fact sheet
        refresh. Then reconciles fold flags: folds any newly-added member
        not yet folded, unfolds (ClusterRepository.unset) any member in
        previous_member_ids no longer in group["member_cluster_ids"] -- free
        again for standalone auto-publish."""
        cluster_doc, fact_sheet_doc = self.preview(group, group_cluster_id=group_cluster_id)
        latest_revision = (self.fact_sheets.get_latest(group_cluster_id) or {}).get(
            "revision", 0
        )
        fact_sheet_doc["revision"] = latest_revision + 1
        updates = {
            key: value
            for key, value in cluster_doc.items()
            if key not in ("cluster_id", "created_at")
        }
        self.clusters.update(group_cluster_id, updates)
        self.fact_sheets.create(fact_sheet_doc)

        current_member_ids = set(group["member_cluster_ids"])
        for cluster_id in current_member_ids:
            self.clusters.update(cluster_id, {"folded_into_group_id": group_cluster_id})
        for cluster_id in set(previous_member_ids) - current_member_ids:
            self.clusters.unset(cluster_id, ["folded_into_group_id"])
        return self.clusters.get(group_cluster_id)

    @staticmethod
    def _build_cluster(group_cluster_id: str, group: dict, members: list[dict]) -> dict:
        now = datetime.now(timezone.utc)
        representative = max(members, key=lambda member: member["last_activity_at"])
        categories = [member.get("category_id") for member in members if member.get("category_id")]
        entities = {
            key: sorted(
                {
                    token
                    for member in members
                    for token in (member.get("entities", {}).get(key) or [])
                }
            )
            for key in ("people", "organizations", "locations")
        }
        source_ids = sorted({sid for member in members for sid in member.get("source_ids", [])})
        return {
            "cluster_id": group_cluster_id,
            "canonical_title": group.get("canonical_title") or representative.get("canonical_title", ""),
            "category_id": Counter(categories).most_common(1)[0][0] if categories else None,
            "status": "developing",
            # Traceability back to the member clusters this was merged
            # from -- the inverse of each member's own folded_into_group_id.
            "is_group": True,
            "member_cluster_ids": list(group["member_cluster_ids"]),
            "source_ids": source_ids,
            "source_count": len(source_ids),
            "article_count": sum(member.get("article_count", 0) for member in members),
            "representative_item_id": representative.get("representative_item_id"),
            "entities": entities,
            "keywords": sorted({kw for member in members for kw in (member.get("keywords") or [])}),
            "candidate_tokens": sorted(
                {tok for member in members for tok in (member.get("candidate_tokens") or [])}
            ),
            "first_published_at": min(member["first_published_at"] for member in members),
            "last_activity_at": max(member["last_activity_at"] for member in members),
            "independent_source_count": sum(
                member.get("independent_source_count", 0) for member in members
            ),
            "trend": max(
                (member.get("trend") or {"score": 0, "level": "normal"} for member in members),
                key=lambda trend: trend.get("score", 0),
            ),
            "trend_eligible": any(member.get("trend_eligible") for member in members),
            "created_at": now,
            "updated_at": now,
        }

    @staticmethod
    def _build_fact_sheet(group_cluster_id: str, members: list[dict], fact_sheets: list[dict]) -> dict:
        now = datetime.now(timezone.utc)

        confirmed = _dedupe_by_sentence(
            [fact for sheet in fact_sheets for fact in sheet.get("confirmed_facts", [])],
            "sentence",
        )
        single = _dedupe_by_sentence(
            [fact for sheet in fact_sheets for fact in sheet.get("single_source_facts", [])],
            "sentence",
        )
        # Re-sequence fact_id across the merged pool -- each source sheet
        # minted its own fact_001.. independently (FactSheetService
        # .classify_facts' own convention), so IDs collide once merged.
        for index, fact in enumerate(confirmed + single, 1):
            fact["fact_id"] = f"fact_{index:03d}"

        timeline = _dedupe_by_sentence(
            [event for sheet in fact_sheets for event in sheet.get("timeline", [])],
            "description",
        )
        # Each event's fact_id referenced its sheet-of-origin's own
        # (now-superseded) numbering -- null it out rather than leave a
        # stale reference that looks like it resolves within this merged
        # sheet's confirmed/single_source lists but doesn't. ScriptPlanner
        # never reads timeline fact_id anyway (see its own timeline_items).
        for event in timeline:
            event["fact_id"] = None
        timeline.sort(key=lambda event: event.get("event_time") or "")

        latest_sheet = max(fact_sheets, key=lambda sheet: sheet.get("updated_at", now))
        return {
            "cluster_id": group_cluster_id,
            "revision": 1,
            "status": "draft" if confirmed or single else "insufficient_data",
            "event": {
                "title": latest_sheet.get("event", {}).get("title", ""),
                "category_id": latest_sheet.get("event", {}).get("category_id"),
                "started_at": min(member["first_published_at"] for member in members),
                "last_updated_at": now,
            },
            "confirmed_facts": confirmed,
            "single_source_facts": single,
            "conflicting_facts": [
                conflict for sheet in fact_sheets for conflict in sheet.get("conflicting_facts", [])
            ],
            "unknowns": [unknown for sheet in fact_sheets for unknown in sheet.get("unknowns", [])],
            "timeline": timeline,
            "source_summary": [
                entry for sheet in fact_sheets for entry in sheet.get("source_summary", [])
            ],
            # Traceability back to the member fact sheets this was merged
            # from, for anyone auditing why a given fact_id shows up here.
            "source_cluster_ids": [member["cluster_id"] for member in members],
            "content_hash": None,
            "extraction_version": "cluster-group-merge-v1",
            "created_at": now,
            "updated_at": now,
        }
