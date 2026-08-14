import hashlib
import json
from datetime import datetime, timezone

from pipeline.clustering.cluster_service import ClusterService
from pipeline.facts.fact_sheet_service import FactSheetService
from repositories import (
    ClusterRepository,
    ClusteringFeedbackRepository,
    FactSheetRepository,
    MembershipRepository,
    ScriptPlanRepository,
    SourceItemRepository,
    VideoJobRepository,
)
from pipeline.scripting.script_planner import ScriptPlanner
from settings.db import get_db


class StoryPipeline:
    def __init__(self, db, facts_service=None):
        self.db = db
        self.sources, self.clusters, self.memberships = SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db)
        # Separate ML-training database (settings/__init__.py::Config.DB_TARGETS["ml"]) --
        # never the operational one. See ClusteringFeedbackRepository's docstring.
        self.clustering_feedback = ClusteringFeedbackRepository(get_db("ml"))
        self.cluster_service = ClusterService(self.sources, self.clusters, self.memberships, clustering_feedback=self.clustering_feedback)
        self.facts = facts_service or FactSheetService(FactSheetRepository(db))
        self.script_plans = ScriptPlanRepository(db)
        self.script_planner = ScriptPlanner(repository=self.script_plans)
        self.video_jobs = VideoJobRepository(db)

    async def process_new_item(self, source_item_id):
        raw = self.sources.get(source_item_id)
        if not raw:
            return None
        digest = hashlib.sha256(
            json.dumps({k: str(raw.get(k)) for k in ("_id", "title_raw", "summary_raw", "published_at")}, sort_keys=True).encode()
        ).hexdigest()
        # story_runs is this package's own audit log, separate from sync's
        # sync_runs collection. A deterministic run_id keeps these writes
        # idempotent and avoids Mongo treating repeated missing fields as
        # duplicate null keys.
        run_id = f"story_{digest}"
        prior = self.db.story_runs.find_one({"source_item_id": raw["_id"], "input_hash": digest, "status": "completed"})
        result = self.cluster_service.process_source_item(source_item_id)
        cluster_id = result["cluster_id"]
        enrichment = self.cluster_service.verify_and_enrich(cluster_id)
        cluster, items, trend = enrichment["cluster"], enrichment["items"], enrichment["trend"]
        sheet = self.facts.generate(cluster, items)
        plan = self.script_planner.generate(sheet)
        output = {
            "source_item_id": str(raw["_id"]),
            **result,
            "trend_score": trend["score"],
            "trend_level": trend["level"],
            "fact_sheet_revision": sheet["revision"],
            "script_plan_id": plan["script_plan_id"],
            "script_plan_status": plan["status"],
        }
        if not prior:
            self.db.story_runs.update_one(
                {"source_item_id": raw["_id"], "input_hash": digest},
                {
                    "$set": {
                        "run_id": run_id,
                        "run_type": "story_intelligence",
                        "status": "completed",
                        "result": output,
                        "completed_at": datetime.now(timezone.utc),
                    }
                },
                upsert=True,
            )
        return output

    async def process_batch(self, limit=100):
        return [await self.process_new_item(item["_id"]) for item in self.sources.list_unclustered(self.memberships, limit)]
