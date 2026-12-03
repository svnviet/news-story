"""Layer 5 worker: cluster members → versioned fact sheet."""

from job_worker import MongoJobWorker
from pipeline.facts.fact_sheet_service import FactSheetService
from repositories import ClusterRepository, FactSheetRepository, MembershipRepository
from services.snapshot_service import SnapshotService

CONTEXT_VERSION = "context-v3"  # bumped: fact identification is now LLM-backed, see facts/fact_sheet_service.py


class ContextWorker(MongoJobWorker):
    def __init__(self, db, max_attempts=3, facts_service=None):
        super().__init__(db.context_jobs, max_attempts=max_attempts)
        self.db = db
        self.clusters = ClusterRepository(db)
        self.memberships = MembershipRepository(db)
        self.snapshots = SnapshotService(db)
        self.facts = facts_service or FactSheetService(FactSheetRepository(db))

    def run(self, limit=100):
        counters = {"completed": 0, "failed": 0, "insufficient_data": 0, "missing": 0}
        for _ in range(max(0, limit)):
            job = self.claim()
            if not job:
                break
            try:
                cluster = self.clusters.get(job["cluster_id"])
                if not cluster:
                    self.finish(job, "missing", error="cluster_missing")
                    counters["missing"] += 1
                    continue
                items = self.memberships.list_for_cluster(
                    job["cluster_id"], include_items=True
                )
                # Members whose facts verification switched off stay in the
                # cluster but write nothing into its fact sheet.
                disabled = {
                    str(item_id)
                    for item_id in (cluster.get("clustering") or {}).get(
                        "fact_disabled_source_item_ids"
                    )
                    or []
                }
                if disabled:
                    items = [item for item in items if str(item["_id"]) not in disabled]
                for item in items:
                    item["snapshot_text"] = self.snapshots.clean_text(
                        self.snapshots.get(item)
                    )
                sheet = self.facts.generate(
                    cluster, items, force=bool(job.get("force"))
                )
                result = {
                    "cluster_id": job["cluster_id"],
                    "fact_sheet_id": sheet["_id"],
                    "revision": sheet["revision"],
                    "status": sheet["status"],
                    "context_version": CONTEXT_VERSION,
                }
                if sheet["status"] == "insufficient_data":
                    self.finish(job, "insufficient_data", result=result)
                    counters["insufficient_data"] += 1
                    continue
                # No script_jobs enqueue here: that queue had zero
                # consumers (script plan generation is on-demand via
                # scripting.ScriptPlanner, not a durable-queue stage).
                self.finish(job, "completed", result=result)
                counters["completed"] += 1
            except Exception as exc:
                self.finish(job, "failed", error=f"{type(exc).__name__}: {exc}")
                counters["failed"] += 1
        return counters
