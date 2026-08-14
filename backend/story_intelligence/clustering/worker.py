"""Durable worker for normalized article → story cluster assignment."""

from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument

from story_intelligence.job_worker import enqueue_latest
from story_intelligence.repositories import ClusterRepository, MembershipRepository, SourceItemRepository

from .cluster_service import ClusterService


class ClusterWorker:
    def __init__(self, db, max_attempts=3, lease_minutes=15):
        self.db = db
        self.jobs = db.cluster_jobs
        self.items = SourceItemRepository(db)
        self.clusters = ClusterRepository(db)
        self.memberships = MembershipRepository(db)
        self.service = ClusterService(self.items, self.clusters, self.memberships)
        self.max_attempts = max_attempts
        self.lease_minutes = lease_minutes

    def run(self, limit=100):
        counters = {"completed": 0, "failed": 0, "ineligible": 0}
        for _ in range(max(0, limit)):
            job = self._claim()
            if not job:
                break
            try:
                item = self.items.get(job["source_item_id"])
                reason = self._ineligible_reason(item, job)
                if reason:
                    self._finish(job, "ineligible", error=reason)
                    counters["ineligible"] += 1
                    continue
                result = self.service.process_source_item(item["_id"])
                enqueue_latest(
                    self.db.verification_jobs,
                    {"cluster_id": result["cluster_id"]},
                    {
                        "trigger_source_item_id": item["_id"],
                        "cluster_job_id": job["_id"],
                        "input_version": "cluster-v1",
                    },
                )
                self._finish(job, "completed", result=result)
                counters["completed"] += 1
            except Exception as exc:
                self._finish(job, "failed", error=f"{type(exc).__name__}: {exc}")
                counters["failed"] += 1
        return counters

    def _claim(self):
        now = datetime.now(timezone.utc)
        stale = now - timedelta(minutes=self.lease_minutes)
        query = {
            "attempts": {"$lt": self.max_attempts},
            "$or": [
                {"status": {"$in": ["pending", "failed"]}},
                {"status": "processing", "started_at": {"$lt": stale}},
            ],
        }
        return self.jobs.find_one_and_update(
            query,
            {"$set": {"status": "processing", "started_at": now, "updated_at": now}, "$inc": {"attempts": 1}},
            sort=[("queued_at", 1)],
            return_document=ReturnDocument.AFTER,
        )

    def _ineligible_reason(self, item, job):
        if not item:
            return "source_item_missing"
        if not item.get("title_raw"):
            return "title_missing"
        if not item.get("published_at"):
            return "published_at_missing"
        snapshot = self.db.source_snapshots.find_one(
            {"source_item_id": item.get("source_item_key")},
            {"normalization": 1},
        )
        normalization = (snapshot or {}).get("normalization", {})
        if normalization.get("status") not in {"valid", "partial"}:
            return "normalization_not_eligible"
        if normalization.get("version") != job.get("normalization_version"):
            return "normalization_version_mismatch"
        return None

    def _finish(self, job, status, error=None, result=None):
        self.jobs.update_one(
            {"_id": job["_id"]},
            {
                "$set": {
                    "status": status,
                    "result": result,
                    "last_error": error,
                    "finished_at": datetime.now(timezone.utc),
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
