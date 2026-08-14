"""Layer 4 worker: verify cluster composition and compute trend."""

from story_intelligence.job_worker import MongoJobWorker, enqueue_latest
from story_intelligence.images import ClusterImageCollector
from story_intelligence.repositories import ClusterRepository, ClusterImageRepository, MembershipRepository
from story_intelligence.repositories import SourceItemRepository
from story_intelligence.clustering.cluster_service import ClusterService
from story_intelligence.services.content_intelligence import ContentTypeDetector, SyndicationDetector
from story_intelligence.services.snapshot_service import SnapshotService
from story_intelligence.trending.trend_calculator import TrendCalculator
from story_intelligence.trending.trend_service import TrendService

VERIFICATION_VERSION = "verification-v1"


class VerificationWorker(MongoJobWorker):
    def __init__(self, db, max_attempts=3):
        super().__init__(db.verification_jobs, max_attempts=max_attempts)
        self.db = db
        self.clusters = ClusterRepository(db)
        self.memberships = MembershipRepository(db)
        self.cluster_service = ClusterService(SourceItemRepository(db), self.clusters, self.memberships)
        self.snapshots = SnapshotService(db)
        self.content_types = ContentTypeDetector()
        self.syndication = SyndicationDetector()
        self.trends = TrendService(self.clusters, self.memberships, TrendCalculator())
        self.images = ClusterImageCollector(db, ClusterImageRepository(db))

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
                cluster_quality = self.cluster_service.evaluate_cluster(job["cluster_id"])
                self.clusters.update(
                    job["cluster_id"],
                    {
                        "clustering.verification": cluster_quality,
                        "clustering.review_required": cluster_quality["review_required"],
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
                    result = {"cluster_id": job["cluster_id"], "cluster_quality": cluster_quality}
                    self.finish(job, "review_required", result=result, error="cluster_cohesion_review_required")
                    counters["review_required"] += 1
                    continue
                items = self.memberships.list_for_cluster(job["cluster_id"], include_items=True)
                for item in items:
                    item["snapshot_text"] = self.snapshots.clean_text(self.snapshots.get(item))
                    item.update(
                        self.content_types.detect(item.get("title_raw", ""), item["snapshot_text"] or item.get("summary_raw", ""))
                    )
                self.syndication.group(items)
                for item in items:
                    self.db.source_items.update_one(
                        {"_id": item["_id"]},
                        {
                            "$set": {
                                "syndication_group_id": item["syndication_group_id"],
                                "content_intelligence": {
                                    "content_type": item["content_type"],
                                    "trend_eligible": item["trend_eligible"],
                                    "markers": item["markers"],
                                    "syndication_group_id": item["syndication_group_id"],
                                    "version": VERIFICATION_VERSION,
                                },
                            }
                        },
                    )
                independent_count = len({item["syndication_group_id"] for item in items})
                trend_eligible = any(item["trend_eligible"] for item in items)
                self.clusters.update(
                    job["cluster_id"],
                    {
                        "independent_source_count": independent_count,
                        "content_type": "promotion" if not trend_eligible else "editorial_news",
                        "trend_eligible": trend_eligible,
                        "verification_version": VERIFICATION_VERSION,
                    },
                )
                trend = self.trends.recalculate(job["cluster_id"])
                self.images.collect_for_cluster(job["cluster_id"], items)
                enqueue_latest(
                    self.db.context_jobs,
                    {"cluster_id": job["cluster_id"]},
                    {"verification_job_id": job["_id"], "verification_version": VERIFICATION_VERSION},
                )
                result = {
                    "cluster_id": job["cluster_id"],
                    "independent_source_count": independent_count,
                    "trend_score": trend["score"],
                    "trend_level": trend["level"],
                }
                self.finish(job, "completed", result=result)
                counters["completed"] += 1
            except Exception as exc:
                self.finish(job, "failed", error=f"{type(exc).__name__}: {exc}")
                counters["failed"] += 1
        return counters
