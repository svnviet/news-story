"""Layer 4 worker: verify cluster composition and compute trend."""

from job_worker import MongoJobWorker, enqueue_latest
from pipeline.clustering.cluster_service import ClusterService
from repositories import ClusterRepository, MembershipRepository, SourceItemRepository

VERIFICATION_VERSION = "verification-v1"


class VerificationWorker(MongoJobWorker):
    def __init__(self, db, max_attempts=3):
        super().__init__(db.verification_jobs, max_attempts=max_attempts)
        self.db = db
        self.clusters = ClusterRepository(db)
        self.memberships = MembershipRepository(db)
        self.cluster_service = ClusterService(
            SourceItemRepository(db), self.clusters, self.memberships
        )

    def run(self, limit=100):
        counters = {"completed": 0, "failed": 0, "missing": 0, "review_required": 0}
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
                cluster_quality = self.cluster_service.evaluate_cluster(
                    job["cluster_id"]
                )
                self.clusters.update(
                    job["cluster_id"],
                    {
                        "clustering.verification": cluster_quality,
                        "clustering.review_required": cluster_quality[
                            "review_required"
                        ],
                        **(
                            {
                                "trend_eligible": False,
                                "trend.score": 0.0,
                                "trend.level": "normal",
                                "trend.suppressed_reason": "cluster_review_required",
                            }
                            if cluster_quality["review_required"]
                            else {}
                        ),
                    },
                )
                if cluster_quality["review_required"]:
                    result = {
                        "cluster_id": job["cluster_id"],
                        "cluster_quality": cluster_quality,
                    }
                    self.finish(
                        job,
                        "review_required",
                        result=result,
                        error="cluster_cohesion_review_required",
                    )
                    counters["review_required"] += 1
                    continue
                enrichment = self.cluster_service.verify_and_enrich(
                    job["cluster_id"], version=VERIFICATION_VERSION
                )
                enqueue_latest(
                    self.db.context_jobs,
                    {"cluster_id": job["cluster_id"]},
                    {
                        "verification_job_id": job["_id"],
                        "verification_version": VERIFICATION_VERSION,
                        "priority": job.get("priority", 0),
                    },
                )
                result = {
                    "cluster_id": job["cluster_id"],
                    "independent_source_count": enrichment[
                        "independent_source_count"
                    ],
                    "trend_score": enrichment["trend"]["score"],
                    "trend_level": enrichment["trend"]["level"],
                }
                self.finish(job, "completed", result=result)
                counters["completed"] += 1
            except Exception as exc:
                self.finish(job, "failed", error=f"{type(exc).__name__}: {exc}")
                counters["failed"] += 1
        return counters
