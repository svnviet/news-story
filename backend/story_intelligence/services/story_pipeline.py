import hashlib
import json
from datetime import datetime, timezone

from story_intelligence.clustering.cluster_service import ClusterService
from story_intelligence.facts.fact_sheet_service import FactSheetService
from story_intelligence.images import ClusterImageCollector
from story_intelligence.repositories import (
    ClusterImageRepository,
    ClusterRepository,
    FactSheetRepository,
    MembershipRepository,
    ScriptRepository,
    SourceItemRepository,
)
from story_intelligence.scripting.script_service import ScriptService
from story_intelligence.trending.trend_calculator import TrendCalculator
from story_intelligence.trending.trend_service import TrendService

from .content_intelligence import ContentTypeDetector, SyndicationDetector
from .snapshot_service import SnapshotService


class StoryPipeline:
    def __init__(self, db, facts_service=None):
        self.db = db
        self.snapshot_service = SnapshotService(db)
        self.content_types = ContentTypeDetector()
        self.syndication = SyndicationDetector()
        self.sources, self.clusters, self.memberships = SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db)
        self.cluster_service = ClusterService(self.sources, self.clusters, self.memberships)
        self.trends = TrendService(self.clusters, self.memberships, TrendCalculator())
        self.facts = facts_service or FactSheetService(FactSheetRepository(db))
        self.scripts = ScriptService(ScriptRepository(db))
        self.images = ClusterImageCollector(db, ClusterImageRepository(db))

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
        cluster = self.clusters.get(cluster_id)
        items = self.memberships.list_for_cluster(cluster_id, include_items=True)
        for item in items:
            snapshot = self.snapshot_service.get(item)
            item["snapshot_text"] = self.snapshot_service.clean_text(snapshot)
            content = self.content_types.detect(item.get("title_raw", ""), item["snapshot_text"] or item.get("summary_raw", ""))
            item.update(content)
        self.syndication.group(items)
        for item in items:
            self.db.source_items.update_one(
                {"_id": item["_id"]},
                {
                    "$set": {
                        "content_intelligence": {
                            "content_type": item["content_type"],
                            "trend_eligible": item["trend_eligible"],
                            "markers": item["markers"],
                            "syndication_group_id": item["syndication_group_id"],
                        },
                        "syndication_group_id": item["syndication_group_id"],
                    }
                },
            )
        independent_count = len({item["syndication_group_id"] for item in items})
        trend_eligible = any(item["trend_eligible"] for item in items)
        cluster = self.clusters.update(
            cluster_id,
            {
                "independent_source_count": independent_count,
                "content_type": "promotion" if not trend_eligible else "editorial_news",
                "trend_eligible": trend_eligible,
            },
        )
        trend = self.trends.recalculate(cluster_id)
        self.images.collect_for_cluster(cluster_id, items)
        sheet = self.facts.generate(cluster, items)
        script = self.scripts.generate(sheet, items)
        output = {
            "source_item_id": str(raw["_id"]),
            **result,
            "trend_score": trend["score"],
            "trend_level": trend["level"],
            "fact_sheet_revision": sheet["revision"],
            "script_project_id": script["project_id"],
            "script_status": script["status"],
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
