from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services.cluster_grouping_service import ClusterGroupAlreadyExists

from .responses import MongoJSONResponse


class ProposeGroupRequest(BaseModel):
    seed_cluster_id: str


def create_cluster_groups_router(pipeline) -> APIRouter:
    router = APIRouter()
    grouping = pipeline.cluster_grouping

    @router.post("/story-intelligence/cluster-groups")
    def propose_group(body: ProposeGroupRequest):
        try:
            group = grouping.propose(body.seed_cluster_id)
        except ClusterGroupAlreadyExists as exc:
            raise HTTPException(409, f"Cluster already belongs to group {exc}") from exc
        return MongoJSONResponse(group)

    @router.get("/story-intelligence/cluster-groups")
    def list_groups(status: str | None = None):
        return MongoJSONResponse(grouping.list_with_members(status=status))

    @router.get("/story-intelligence/cluster-groups/{group_id}")
    def get_group(group_id: str):
        return MongoJSONResponse(grouping.get_detail(group_id))

    @router.post("/story-intelligence/cluster-groups/{group_id}/approve")
    def approve_group(group_id: str):
        try:
            group = grouping.approve(group_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return MongoJSONResponse(group)

    @router.post("/story-intelligence/cluster-groups/{group_id}/reject")
    def reject_group(group_id: str):
        return MongoJSONResponse(grouping.reject(group_id))

    return router
