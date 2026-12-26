"""The only executor for the Story pipeline's durable queues."""

from pipeline.clustering.worker import ClusterWorker
from pipeline.context.worker import ContextWorker
from pipeline.gov.worker import GovClusterWorker
from pipeline.verification.worker import VerificationWorker


class StoryPipelineWorker:
    def __init__(self, db, *, facts_service=None, max_attempts=3, gov_clusters=False):
        self.clustering = ClusterWorker(db, max_attempts=max_attempts)
        self.verification = VerificationWorker(db, max_attempts=max_attempts)
        self.context = ContextWorker(
            db, max_attempts=max_attempts, facts_service=facts_service
        )
        # Gov documents -> "Chính sách" clusters, a stage like the others.
        # Off until POLICY_GOV_CLUSTERS_ENABLED (settings), see pipeline/gov/.
        self.gov = GovClusterWorker(db, max_attempts=max_attempts) if gov_clusters else None

    def process_queued_jobs(self, limit=100, clustering_limit=None) -> dict:
        result = {
            "clustering": self.clustering.run(clustering_limit or limit),
            "verification": self.verification.run(limit),
            "context": self.context.run(limit),
        }
        if self.gov:
            result["gov"] = self.gov.run(limit)
        return result
