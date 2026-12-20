"""Rematch layer: re-run clustering for existing clusters, retire the review flag.

For every active membership still flagged ``assignment_status="review_required"``
(the old review layer, now removed from live clustering) whose cluster is a
singleton, look for a cluster to merge into with the current candidate
retrieval and rules. Matched -> merge the singleton into it. No match -> keep it
as it is. Either way the flag is cleared, so the review layer disappears for
old data. A cluster that has since grown past one article is only unflagged.

Dry-run is the default and writes nothing. ``--apply`` merges and clears flags;
every decision is written to ``cluster_rematch_runs`` for audit. Merging is not
cleanly reversible, so inspect the dry-run plan (``--report`` writes it as
JSONL) before applying, and work in date slices (``--from-days`` / ``--to-days``).
"""

import argparse
import json
import uuid
from datetime import datetime, timedelta, timezone

from job_worker import enqueue_latest
from repositories import (
    ClusterRepository,
    MembershipRepository,
    SourceItemRepository,
    ensure_indexes,
)
from settings.config import AUTO_MERGE_THRESHOLD
from settings.db import get_db

from .cluster_service import ClusterService

SELECT_FLAGGED = "flagged"
SELECT_SINGLETONS = "singletons"


class ClusterRematchService:
    def __init__(self, db):
        self.db = db
        self.sources = SourceItemRepository(db)
        self.clusters = ClusterRepository(db)
        self.memberships = MembershipRepository(db)
        self.cluster_service = ClusterService(
            self.sources, self.clusters, self.memberships
        )

    def _select(self, start, end, select, limit, after=None):
        window = {"$lt": end}
        window["$gt" if after else "$gte"] = after or start
        match = {"active": True, "assigned_at": window}
        if select == SELECT_FLAGGED:
            match["assignment_status"] = "review_required"
        cursor = self.db.cluster_memberships.find(match).sort("assigned_at", 1)
        # singletons: any membership qualifies, one-article clusters are
        # filtered in run(), so over-fetch.
        factor = 1 if select == SELECT_FLAGGED else 4
        return list(cursor.limit(max(1, limit) * factor))

    def run(
        self,
        *,
        from_days: float = 7,
        to_days: float = 0,
        limit: int = 1000,
        select: str = SELECT_FLAGGED,
        min_title: float = 0.55,
        max_gap_hours: float = 48,
        apply: bool = False,
        start=None,
        end=None,
        after=None,
    ) -> dict:
        """One pass over at most `limit` memberships. `start`/`end` (datetimes)
        override the day offsets; `after` resumes from the `next_cursor` of a
        previous pass, which is how the queue worker works in small batches."""
        now = datetime.now(timezone.utc)
        start = start or now - timedelta(days=from_days)
        end = end or now - timedelta(days=to_days)
        run_id = f"cluster-rematch-{uuid.uuid4()}"
        decisions, merged_away = [], set()
        counts = {"visited": 0, "merge": 0, "no_match": 0, "grown": 0, "skipped": 0}

        selected = self._select(start, end, select, limit, after)
        fetch_limit = max(1, limit) * (1 if select == SELECT_FLAGGED else 4)
        next_cursor = after
        for membership in selected:
            if counts["visited"] >= limit:
                break
            next_cursor = membership["assigned_at"]
            cluster_id = membership["cluster_id"]
            cluster = self.clusters.get(cluster_id)
            if (
                not cluster
                or cluster.get("status") == "merged"
                or cluster_id in merged_away
            ):
                counts["skipped"] += 1
                continue
            if len(self.memberships.list_for_cluster(cluster_id)) > 1:
                if select == SELECT_FLAGGED:
                    counts["visited"] += 1
                    counts["grown"] += 1
                    decisions.append(self._decision(membership, cluster_id, "grown"))
                continue
            raw = self.sources.get(membership["source_item_id"])
            if not raw or not raw.get("title_raw"):
                counts["skipped"] += 1
                continue
            counts["visited"] += 1
            item = self.cluster_service.enrich(raw)
            match = self.cluster_service.find_matching_cluster(
                item,
                exclude_cluster_ids=[cluster_id, *merged_away],
                include_later=True,
            )
            decision = self._decide(
                membership, cluster_id, item, match, min_title, max_gap_hours
            )
            decisions.append(decision)
            counts[decision["action"]] += 1
            if apply and decision["action"] == "merge":
                self.cluster_service.merge_clusters(
                    cluster_id, decision["target_cluster_id"]
                )
                merged_away.add(cluster_id)

        plan = {
            "mode": "apply" if apply else "dry-run",
            "run_id": run_id,
            "from": start.isoformat(),
            "to": end.isoformat(),
            "select": select,
            "min_title": min_title,
            "max_gap_hours": max_gap_hours,
            "next_cursor": next_cursor,
            "exhausted": len(selected) < fetch_limit,
            **counts,
        }
        if not apply:
            return {**plan, "decisions": decisions}

        flagged_ids = [
            d["membership_id"] for d in decisions if d["action"] != "skipped"
        ]
        if select == SELECT_FLAGGED and flagged_ids:
            self.db.cluster_memberships.update_many(
                {"_id": {"$in": flagged_ids}, "assignment_status": "review_required"},
                {
                    "$set": {
                        "assignment_status": "automatic",
                        "review_cleared_by": run_id,
                    }
                },
            )
        touched = {
            d["target_cluster_id"] if d["action"] == "merge" else d["cluster_id"]
            for d in decisions
        }
        for cluster_id in touched:
            self.db.story_clusters.update_one(
                {"cluster_id": cluster_id},
                {
                    "$set": {"clustering.review_required": False},
                    "$unset": {"clustering.review_candidate": ""},
                },
            )
        for target in {
            d["target_cluster_id"] for d in decisions if d["action"] == "merge"
        }:
            enqueue_latest(
                self.db.verification_jobs,
                {"cluster_id": target},
                {"trigger": "cluster_rematch", "rematch_run_id": run_id},
            )
        self.db.cluster_rematch_runs.insert_one(
            {
                **plan,
                "completed_at": datetime.now(timezone.utc),
                "decisions": [
                    {**d, "membership_id": str(d["membership_id"])} for d in decisions
                ],
            }
        )
        return {**plan, "decisions": decisions}

    @staticmethod
    def _decision(membership, cluster_id, action, **extra):
        return {
            "membership_id": membership["_id"],
            "cluster_id": cluster_id,
            "action": action,
            **extra,
        }

    def _decide(self, membership, cluster_id, item, match, min_title, max_gap_hours):
        if not match:
            return self._decision(membership, cluster_id, "no_match")
        threshold = ClusterService._size_scaled_merge_threshold(
            match["member_count"] + 1
        )
        title = max(c["title_tfidf_similarity"] for c in match["member_comparisons"])
        target = self.clusters.get(match["cluster_id"])
        gap = (
            abs((item.published_at - target["last_activity_at"]).total_seconds())
            / 3600
        )
        evidence = {
            "target_cluster_id": match["cluster_id"],
            "score": match["score"],
            "threshold": max(threshold, AUTO_MERGE_THRESHOLD),
            "best_title_similarity": round(title, 3),
            "gap_hours": round(gap, 1),
            "cross_category": match.get("cross_category", False),
            "reason_codes": match["reason_codes"],
            "title": item.title_raw,
            "target_title": target.get("canonical_title"),
        }
        if (
            match["score"] >= threshold
            and match["auto_merge_eligible"]
            and title >= min_title
            and gap <= max_gap_hours
        ):
            return self._decision(membership, cluster_id, "merge", **evidence)
        return self._decision(membership, cluster_id, "no_match", **evidence)


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-days", type=float, default=7)
    parser.add_argument("--to-days", type=float, default=0)
    parser.add_argument("--limit", type=int, default=1000)
    parser.add_argument(
        "--select", choices=[SELECT_FLAGGED, SELECT_SINGLETONS], default=SELECT_FLAGGED
    )
    parser.add_argument("--min-title", type=float, default=0.55)
    parser.add_argument("--max-gap-hours", type=float, default=48)
    parser.add_argument("--report", help="Write every decision as JSONL to this path")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Merge and clear flags; without this flag the command is read-only",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    db = get_db("core")
    ensure_indexes(db)
    result = ClusterRematchService(db).run(
        from_days=args.from_days,
        to_days=args.to_days,
        limit=args.limit,
        select=args.select,
        min_title=args.min_title,
        max_gap_hours=args.max_gap_hours,
        apply=args.apply,
    )
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            for decision in result["decisions"]:
                fh.write(json.dumps(decision, ensure_ascii=False, default=str) + "\n")
    summary = {k: v for k, v in result.items() if k != "decisions"}
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
