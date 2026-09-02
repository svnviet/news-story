"""The only executor for the Story pipeline's durable queues."""

from pipeline.clustering.worker import ClusterWorker
from pipeline.context.worker import ContextWorker
from pipeline.verification.worker import VerificationWorker


class StoryPipelineWorker:
    def __init__(self, db, *, facts_service=None, max_attempts=3):
        self.clustering = ClusterWorker(db, max_attempts=max_attempts)
        self.verification = VerificationWorker(db, max_attempts=max_attempts)
        self.context = ContextWorker(
            db, max_attempts=max_attempts, facts_service=facts_service
        )

    def process_queued_jobs(self, limit=100) -> dict:
        return {
            "clustering": self.clustering.run(limit),
            "verification": self.verification.run(limit),
            "context": self.context.run(limit),
        }
