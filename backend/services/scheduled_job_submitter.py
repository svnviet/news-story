"""Find normalized, unprocessed articles and submit them to the pipeline."""

import logging

from job_worker import SCHEDULE_PRIORITY, enqueue_latest
from repositories import MembershipRepository

logger = logging.getLogger(__name__)


class ScheduledJobSubmitter:
    def __init__(self, db):
        self.db = db
        self.memberships = MembershipRepository(db)

    def submit_pending_items(self, limit=100) -> dict:
        counters = {"queued": 0, "skipped": 0, "missing": 0, "failed": 0}
        snapshots = (
            self.db.source_snapshots.find(
                {"normalization.status": {"$in": ["valid", "partial"]}}
            )
            .sort("normalization.normalized_at", -1)
            .limit(max(0, limit))
        )
        for snapshot in snapshots:
            item = self.db.source_items.find_one(
                {"source_item_key": snapshot.get("source_item_id")}
            )
            if not item:
                counters["missing"] += 1
                continue
            if self.memberships.collection.find_one(
                {"source_item_id": item["_id"], "active": True}
            ):
                counters["skipped"] += 1
                continue
            try:
                enqueue_latest(
                    self.db.cluster_jobs,
                    {"source_item_id": item["_id"]},
                    {
                        "source_item_key": item.get("source_item_key"),
                        "normalization_version": snapshot.get("normalization", {}).get(
                            "version"
                        ),
                        "trigger": "schedule",
                        "priority": SCHEDULE_PRIORITY,
                    },
                )
                counters["queued"] += 1
            except Exception:
                counters["failed"] += 1
                logger.exception(
                    "Scheduled submit failed for %s", item.get("canonical_url")
                )
        return counters
