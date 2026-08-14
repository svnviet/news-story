from fastapi import APIRouter
from pydantic import BaseModel

from .responses import MongoJSONResponse


class AddMembershipRequest(BaseModel):
    source_item_id: str


def create_verification_router(pipeline) -> APIRouter:
    router = APIRouter()

    @router.post("/story-intelligence/clusters/{cluster_id}/verification/recalculate")
    def recalculate_verification(cluster_id: str):
        result = pipeline.cluster_service.evaluate_cluster(cluster_id)
        if result["passed"]:
            pipeline.cluster_service.verify_and_enrich(cluster_id)
        return MongoJSONResponse(result)

    @router.get("/story-intelligence/source-items/search")
    def search_source_items(q: str = "", exclude_cluster_id: str | None = None):
        results = pipeline.sources.search(pipeline.memberships, q, exclude_cluster_id=exclude_cluster_id)
        return MongoJSONResponse(results)

    @router.post("/story-intelligence/clusters/{cluster_id}/memberships")
    def add_membership(cluster_id: str, body: AddMembershipRequest):
        cluster = pipeline.cluster_service.move_item_between_clusters(body.source_item_id, cluster_id)
        return MongoJSONResponse(cluster)

    @router.delete("/story-intelligence/clusters/{cluster_id}/memberships/{source_item_id}")
    def remove_membership(cluster_id: str, source_item_id: str):
        cluster = pipeline.cluster_service.remove_item_from_cluster(source_item_id)
        return MongoJSONResponse(cluster)

    return router
