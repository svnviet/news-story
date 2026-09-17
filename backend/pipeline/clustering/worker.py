"""Durable worker for normalized article → story cluster assignment."""

from opentelemetry.trace import Status, StatusCode

from job_worker import MongoJobWorker, enqueue_latest
from pipeline.features import ArticleExtractionService
from repositories import ClusterRepository, MembershipRepository, SourceItemRepository
from tracing import get_tracer

from .cluster_service import ClusterService

tracer = get_tracer(__name__)


class ClusterWorker(MongoJobWorker):
    def __init__(self, db, max_attempts=3, lease_minutes=15):
        super().__init__(
            db.cluster_jobs, max_attempts=max_attempts, lease_minutes=lease_minutes
        )
        self.db = db
        self.items = SourceItemRepository(db)
        self.clusters = ClusterRepository(db)
        self.memberships = MembershipRepository(db)
        self.features = ArticleExtractionService(db)
        self.service = ClusterService(self.items, self.clusters, self.memberships)

    def run(self, limit=100):
        counters = {"completed": 0, "failed": 0, "ineligible": 0}
        for _ in range(max(0, limit)):
            job = self.claim()
            if not job:
                break
            with tracer.start_as_current_span("story.clustering") as span:
                span.set_attribute("job.id", str(job["_id"]))
                span.set_attribute("source_item.id", str(job["source_item_id"]))
                try:
                    item = self.items.get(job["source_item_id"])
                    reason = self._ineligible_reason(item, job)
                    if reason:
                        self.finish(job, "ineligible", error=reason)
                        counters["ineligible"] += 1
                        span.set_attribute("clustering.outcome", "ineligible")
                        continue
                    snapshot = self.db.source_snapshots.find_one(
                        {"source_item_id": item.get("source_item_key")}
                    )
                    with tracer.start_as_current_span("story.fact_extraction") as x_span:
                        x_span.set_attribute("source_item.id", str(item["_id"]))
                        self.features.extract_item(item, snapshot)
                    result = self.service.process_source_item(item["_id"])
                    span.set_attribute("story.id", result["cluster_id"])
                    span.set_attribute("clustering.outcome", "completed")
                    enqueue_latest(
                        self.db.verification_jobs,
                        {"cluster_id": result["cluster_id"]},
                        {
                            "trigger_source_item_id": item["_id"],
                            "cluster_job_id": job["_id"],
                            "input_version": "cluster-v1",
                            "priority": job.get("priority", 0),
                        },
                    )
                    self.finish(job, "completed", result=result)
                    counters["completed"] += 1
                except Exception as exc:
                    self.finish(job, "failed", error=f"{type(exc).__name__}: {exc}")
                    counters["failed"] += 1
                    span.record_exception(exc)
                    span.set_status(Status(StatusCode.ERROR, str(exc)))
        return counters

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
