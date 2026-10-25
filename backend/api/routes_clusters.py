from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .responses import MongoJSONResponse


class BatchRequest(BaseModel):
    limit: int = 100


class MergeRequest(BaseModel):
    target_cluster_id: str


def create_cluster_router(pipeline) -> APIRouter:
    router = APIRouter()

    @router.post("/story-intelligence/process/{source_item_id}", status_code=202)
    async def process(source_item_id: str):
        job = pipeline.jobs.submit_item(source_item_id)
        pipeline.wake_pipeline_worker()
        return MongoJSONResponse(job, status_code=202)

    @router.post("/story-intelligence/process-batch", status_code=202)
    async def process_batch(body: BatchRequest):
        jobs = pipeline.jobs.submit_batch(body.limit)
        pipeline.wake_pipeline_worker()
        return MongoJSONResponse(jobs, status_code=202)

    @router.get("/story-intelligence/pipeline-jobs/{job_id}")
    def job_status(job_id: str):
        result = pipeline.jobs.get_job_status(job_id)
        if result is None:
            raise HTTPException(404, "Pipeline run not found")
        return MongoJSONResponse(result)

    @router.get("/story-clusters")
    def list_clusters(
        status: str | None = None,
        category: str | None = None,
        trend_level: str | None = None,
        limit: int = 100,
    ):
        limit = min(limit, 500)
        query = {
            k: v
            for k, v in (
                ("status", status),
                ("category_id", category),
                ("trend.level", trend_level),
            )
            if v
        }
        if not status:
            # Same default as DashboardService.list_clusters -- without
            # this, a closed/merged cluster (stale story, dissolved
            # same-event group, manual merge) stays listed forever,
            # showing up as a same-titled duplicate of whatever superseded
            # it.
            query["status"] = {"$nin": ["closed", "merged"]}
        return MongoJSONResponse(pipeline.clusters.list(query, limit))

    @router.get("/story-clusters/{cluster_id}")
    def get_cluster(cluster_id: str):
        cluster = pipeline.clusters.get(cluster_id)
        if not cluster:
            raise HTTPException(404, "Cluster not found")
        cluster["memberships"] = pipeline.memberships.list_for_cluster(
            cluster_id, include_items=True
        )
        return MongoJSONResponse(cluster)

    @router.post("/story-clusters/{cluster_id}/recalculate", status_code=202)
    async def recalculate(cluster_id: str):
        if not pipeline.clusters.get(cluster_id):
            raise HTTPException(404, "Cluster not found")
        job = pipeline.jobs.submit_cluster_refresh(cluster_id, force=True)
        pipeline.wake_pipeline_worker()
        return MongoJSONResponse(job, status_code=202)

    @router.post("/story-clusters/{cluster_id}/merge")
    def merge(cluster_id: str, body: MergeRequest):
        cluster = pipeline.cluster_service.merge_clusters(
            cluster_id, body.target_cluster_id
        )
        # Memberships leave the source and enter the target, so both stored
        # projections must be invalidated and rebuilt.
        for affected_cluster_id in dict.fromkeys((cluster_id, body.target_cluster_id)):
            pipeline.jobs.submit_cluster_refresh(affected_cluster_id, force=True)
        pipeline.wake_pipeline_worker()
        return MongoJSONResponse(cluster)

    @router.post("/story-clusters/{cluster_id}/fact-sheet", status_code=202)
    async def fact_sheet(cluster_id: str):
        if not pipeline.clusters.get(cluster_id):
            raise HTTPException(404, "Cluster not found")
        job = pipeline.jobs.submit_cluster_refresh(
            cluster_id, context_only=True, force=True
        )
        pipeline.wake_pipeline_worker()
        return MongoJSONResponse(job, status_code=202)

    return router
