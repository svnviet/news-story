from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services.cluster_grouping_service import ClusterGroupAlreadyExists

from .responses import MongoJSONResponse


class ProposeGroupRequest(BaseModel):
    seed_cluster_id: str
    group_type: str = "same_event"


class AddMembersRequest(BaseModel):
    cluster_ids: list[str]


def create_cluster_groups_router(pipeline) -> APIRouter:
    router = APIRouter()
    grouping = pipeline.cluster_grouping

    def _grouping_for(group_type: str | None):
        # "topic_series" is a different real-world-event theme grouping
        # (pipeline/grouping/topic_matcher.py); every other/missing value
        # keeps today's default same-event matcher.
        return pipeline.topic_grouping if group_type == "topic_series" else grouping

    @router.post("/story-intelligence/cluster-groups")
    def propose_group(body: ProposeGroupRequest):
        try:
            group = _grouping_for(body.group_type).propose(body.seed_cluster_id)
        except ClusterGroupAlreadyExists as exc:
            raise HTTPException(409, f"Cluster already belongs to group {exc}") from exc
        return MongoJSONResponse(group)

    @router.get("/story-intelligence/cluster-groups")
    def list_groups(status: str | None = None, group_type: str | None = None):
        return MongoJSONResponse(
            grouping.list_with_members(status=status, group_type=group_type)
        )

    @router.get("/story-intelligence/cluster-groups/{group_id}")
    def get_group(group_id: str):
        return MongoJSONResponse(grouping.get_detail(group_id))

    @router.post("/story-intelligence/cluster-groups/{group_id}/members")
    def add_group_members(group_id: str, body: AddMembersRequest):
        group = grouping.get(group_id)
        service = _grouping_for(group.get("group_type"))
        try:
            service.add_members(group_id, body.cluster_ids)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return MongoJSONResponse(service.get_detail(group_id))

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
