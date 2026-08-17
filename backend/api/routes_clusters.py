from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .responses import MongoJSONResponse


class BatchRequest(BaseModel):
    limit: int = 100


class MergeRequest(BaseModel):
    target_cluster_id: str


def create_cluster_router(pipeline) -> APIRouter:
    router = APIRouter()

    @router.post("/story-intelligence/process/{source_item_id}")
    async def process(source_item_id: str):
        result = await pipeline.process_new_item(source_item_id)
        if result is None:
            raise HTTPException(404, "Source item not found")
        return MongoJSONResponse(result)

    @router.post("/story-intelligence/process-batch")
    async def process_batch(body: BatchRequest):
        return MongoJSONResponse(await pipeline.process_batch(body.limit))

    @router.get("/story-clusters")
    def list_clusters(status: str | None = None, category: str | None = None, trend_level: str | None = None, limit: int = 100):
        limit = min(limit, 500)
        query = {k: v for k, v in (("status", status), ("category_id", category), ("trend.level", trend_level)) if v}
        return MongoJSONResponse(pipeline.clusters.list(query, limit))

    @router.get("/story-clusters/{cluster_id}")
    def get_cluster(cluster_id: str):
        cluster = pipeline.clusters.get(cluster_id)
        if not cluster:
            raise HTTPException(404, "Cluster not found")
        cluster["memberships"] = pipeline.memberships.list_for_cluster(cluster_id, include_items=True)
        return MongoJSONResponse(cluster)

    def _items_with_snapshots(cluster_id: str) -> list[dict]:
        # Unlike verify_and_enrich/ContextWorker, list_for_cluster alone
        # doesn't populate snapshot_text -- without this, fact generation
        # below silently falls back to title+summary_raw (short RSS blurbs)
        # instead of the full article body, producing sparse fact sheets.
        items = pipeline.memberships.list_for_cluster(cluster_id, include_items=True)
        for item in items:
            item["snapshot_text"] = pipeline.cluster_service.snapshots.clean_text(pipeline.cluster_service.snapshots.get(item))
        return items

    @router.post("/story-clusters/{cluster_id}/recalculate")
    def recalculate(cluster_id: str):
        cluster = pipeline.cluster_service.recalculate_cluster_metadata(cluster_id)
        trend = pipeline.cluster_service.trend_service.recalculate(cluster_id)
        sheet = pipeline.facts.generate(cluster, _items_with_snapshots(cluster_id), force=True)
        return MongoJSONResponse({"cluster": cluster, "trend": trend, "fact_sheet": sheet})

    @router.post("/story-clusters/{cluster_id}/merge")
    def merge(cluster_id: str, body: MergeRequest):
        return MongoJSONResponse(pipeline.cluster_service.merge_clusters(cluster_id, body.target_cluster_id))

    @router.post("/story-clusters/{cluster_id}/fact-sheet")
    def fact_sheet(cluster_id: str):
        cluster = pipeline.clusters.get(cluster_id)
        if not cluster:
            raise HTTPException(404, "Cluster not found")
        return MongoJSONResponse(pipeline.facts.generate(cluster, _items_with_snapshots(cluster_id), force=True))

    return router
