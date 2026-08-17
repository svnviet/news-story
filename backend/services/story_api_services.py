"""Dependencies exposed to HTTP routes; contains no pipeline executor."""

import asyncio

from pipeline.clustering.cluster_service import ClusterService
from pipeline.facts.fact_sheet_service import FactSheetService
from pipeline.scripting.script_planner import ScriptPlanner
from repositories import (
    ClusterRepository,
    ClusteringFeedbackRepository,
    FactSheetRepository,
    MembershipRepository,
    ScriptPlanRepository,
    SourceItemRepository,
    VideoJobRepository,
)
from services.pipeline_job_submitter import PipelineJobSubmitter
from settings.db import get_db


class StoryApiServices:
    def __init__(self, db, facts_service=None):
        self.db = db
        self.sources = SourceItemRepository(db)
        self.clusters = ClusterRepository(db)
        self.memberships = MembershipRepository(db)
        self.clustering_feedback = ClusteringFeedbackRepository(get_db("ml"))
        self.cluster_service = ClusterService(
            self.sources,
            self.clusters,
            self.memberships,
            clustering_feedback=self.clustering_feedback,
        )
        self.facts = facts_service or FactSheetService(FactSheetRepository(db))
        self.jobs = PipelineJobSubmitter(db)
        self.pipeline_worker_wakeup = asyncio.Event()
        self.script_plans = ScriptPlanRepository(db)
        self.script_planner = ScriptPlanner(repository=self.script_plans)
        self.video_jobs = VideoJobRepository(db)

    def wake_pipeline_worker(self):
        self.pipeline_worker_wakeup.set()
