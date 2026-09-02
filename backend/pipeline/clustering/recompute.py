"""Safely recompute event memberships with the current clustering algorithm.

Dry-run is the default. Pass ``--apply`` to archive active memberships in the
selected publication window and assign those articles again in chronological
order. Historical memberships and clusters are retained for audit/recovery.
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
from settings.db import get_db

from .cluster_service import ClusterService


class ClusterRecomputeService:
    def __init__(self, db):
        self.db = db
        self.sources = SourceItemRepository(db)
        self.clusters = ClusterRepository(db)
        self.memberships = MembershipRepository(db)
        self.cluster_service = ClusterService(
            self.sources, self.clusters, self.memberships
        )

    def run(
        self,
        *,
        since_hours: int,
        limit: int,
        sources: list[str] | None = None,
        apply: bool = False,
    ) -> dict:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, since_hours))
        query = {"published_at": {"$gte": cutoff}, "title_raw": {"$nin": [None, ""]}}
        if sources:
            query["source_id"] = {"$in": sources}
        items = list(
            self.db.source_items.find(query)
            .sort("published_at", 1)
            .limit(max(1, limit))
        )
        item_ids = [item["_id"] for item in items]
        old_memberships = list(
            self.db.cluster_memberships.find(
                {"source_item_id": {"$in": item_ids}, "active": True}
            )
        )
        affected_cluster_ids = sorted(
            {member["cluster_id"] for member in old_memberships}
        )
        plan = {
            "mode": "apply" if apply else "dry-run",
            "since_hours": since_hours,
            "cutoff": cutoff.isoformat(),
            "selected_articles": len(items),
            "active_memberships_to_archive": len(old_memberships),
            "affected_clusters": len(affected_cluster_ids),
            "source_filter": sources or [],
        }
        if not apply or not items:
            return plan

        now = datetime.now(timezone.utc)
        run_id = f"cluster-recompute-{uuid.uuid4()}"
        old_by_item = {member["source_item_id"]: member for member in old_memberships}
        self.db.cluster_memberships.update_many(
            {"source_item_id": {"$in": item_ids}, "active": True},
            {
                "$set": {
                    "active": False,
                    "removed_at": now,
                    "removal_reason": "cluster_recompute",
                    "recompute_run_id": run_id,
                }
            },
        )

        empty_old_clusters = []
        for cluster_id in affected_cluster_ids:
            if (
                self.db.cluster_memberships.count_documents(
                    {"cluster_id": cluster_id, "active": True}
                )
                == 0
            ):
                self.clusters.update(
                    cluster_id,
                    {
                        "status": "recomputing",
                        "recompute_run_id": run_id,
                        "updated_at": now,
                    },
                )
                empty_old_clusters.append(cluster_id)
            else:
                self.cluster_service.recalculate_cluster_metadata(cluster_id)

        results, errors, output_clusters = [], [], set()
        for item in items:
            try:
                result = self.cluster_service.process_source_item(item["_id"])
                results.append({"source_item_id": str(item["_id"]), **result})
                output_clusters.add(result["cluster_id"])
            except Exception as exc:
                errors.append(
                    {
                        "source_item_id": str(item["_id"]),
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
                self._restore_membership(old_by_item.get(item["_id"]), run_id)

        finished_at = datetime.now(timezone.utc)
        for cluster_id in empty_old_clusters:
            if (
                self.db.cluster_memberships.count_documents(
                    {"cluster_id": cluster_id, "active": True}
                )
                == 0
            ):
                self.clusters.update(
                    cluster_id,
                    {
                        "status": "superseded",
                        "recompute_run_id": run_id,
                        "updated_at": finished_at,
                    },
                )
            else:
                self.cluster_service.recalculate_cluster_metadata(cluster_id)
                output_clusters.add(cluster_id)

        for cluster_id in output_clusters:
            enqueue_latest(
                self.db.verification_jobs,
                {"cluster_id": cluster_id},
                {
                    "trigger": "cluster_recompute",
                    "recompute_run_id": run_id,
                    "input_version": "title-vector-rule-v2",
                },
            )

        audit = {
            **plan,
            "run_id": run_id,
            "status": "completed_with_errors" if errors else "completed",
            "completed_at": finished_at,
            "results": results,
            "errors": errors,
            "output_cluster_ids": sorted(output_clusters),
        }
        self.db.cluster_recompute_runs.insert_one(audit.copy())
        return {**audit, "completed_at": finished_at.isoformat()}

    def _restore_membership(self, old: dict | None, run_id: str) -> None:
        if not old:
            return
        self.memberships.add(
            {
                "cluster_id": old["cluster_id"],
                "source_item_id": old["source_item_id"],
                "source_id": old.get("source_id", "unknown"),
                "similarity_score": old.get("similarity_score", 0.0),
                "assignment_method": "recompute-rollback",
                "assignment_status": "automatic",
                "active": True,
                "assigned_at": datetime.now(timezone.utc),
                "removed_at": None,
                "recompute_run_id": run_id,
            }
        )


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since-hours", type=int, default=48)
    parser.add_argument("--limit", type=int, default=1000)
    parser.add_argument("--sources", nargs="*", help="Optional source_id allow-list")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply the plan; without this flag the command is read-only",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    db = get_db("core")
    ensure_indexes(db)
    result = ClusterRecomputeService(db).run(
        since_hours=args.since_hours,
        limit=args.limit,
        sources=args.sources,
        apply=args.apply,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
