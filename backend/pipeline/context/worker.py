"""Layer 5 worker: cluster members → versioned fact sheet."""

from opentelemetry.trace import Status, StatusCode

from job_worker import MongoJobWorker
from pipeline.facts.fact_sheet_service import FactSheetService
from repositories import ClusterRepository, FactSheetRepository, MembershipRepository
from services.snapshot_service import SnapshotService
from tracing import get_tracer

CONTEXT_VERSION = "context-v3"  # bumped: fact identification is now LLM-backed, see facts/fact_sheet_service.py
tracer = get_tracer(__name__)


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
            with tracer.start_as_current_span("story.fact_grounding") as span:
                span.set_attribute("job.id", str(job["_id"]))
                span.set_attribute("story.id", str(job["cluster_id"]))
                try:
                    cluster = self.clusters.get(job["cluster_id"])
                    if not cluster:
                        self.finish(job, "missing", error="cluster_missing")
                        counters["missing"] += 1
                        span.set_attribute("fact_grounding.outcome", "missing")
                        continue
                    items = self.memberships.list_for_cluster(
                        job["cluster_id"], include_items=True
                    )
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
                    span.set_attribute(
                        "fact.count",
                        len(sheet.get("confirmed_facts") or [])
                        + len(sheet.get("single_source_facts") or []),
                    )
                    if sheet["status"] == "insufficient_data":
                        self.finish(job, "insufficient_data", result=result)
                        counters["insufficient_data"] += 1
                        span.set_attribute(
                            "fact_grounding.outcome", "insufficient_data"
                        )
                        continue
                    # No script_jobs enqueue here: that queue had zero
                    # consumers (script plan generation is on-demand via
                    # scripting.ScriptPlanner, not a durable-queue stage).
                    span.set_attribute("fact_grounding.outcome", "completed")
                    self.finish(job, "completed", result=result)
                    counters["completed"] += 1
                except Exception as exc:
                    self.finish(job, "failed", error=f"{type(exc).__name__}: {exc}")
                    counters["failed"] += 1
                    span.record_exception(exc)
                    span.set_status(Status(StatusCode.ERROR, str(exc)))
        return counters
