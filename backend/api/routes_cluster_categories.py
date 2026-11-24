from fastapi import APIRouter, HTTPException
from services.cluster_category_service import (
    ClusterCategoryNotFound,
    ClusterCategoryService,
    ClusterNotFound,
)

from .responses import MongoJSONResponse


def create_cluster_categories_router(db) -> APIRouter:
    router = APIRouter()
    service = ClusterCategoryService(db)

    @router.get("/story-intelligence/cluster-categories")
    def list_categories():
        return MongoJSONResponse(service.list_categories())

    @router.get("/story-intelligence/cluster-categories/{category_id}/clusters")
    def list_category_clusters(category_id: str, page: int = 1, package: str | None = None):
        try:
            return MongoJSONResponse(service.list_clusters(category_id, page=page, package=package))
        except ClusterCategoryNotFound:
            raise HTTPException(404, "Cluster category not found")

    @router.put("/story-intelligence/clusters/{cluster_id}/cluster-categories/{category_id}")
    def assign_category(cluster_id: str, category_id: str):
        try:
            return MongoJSONResponse(
                service.assign(cluster_id, category_id, assigned_by="editor")
            )
        except ClusterCategoryNotFound:
            raise HTTPException(404, "Cluster category not found")
        except ClusterNotFound:
            raise HTTPException(404, "Cluster not found")

    @router.delete("/story-intelligence/clusters/{cluster_id}/cluster-categories/{category_id}")
    def remove_category(cluster_id: str, category_id: str):
        try:
            return MongoJSONResponse(service.remove(cluster_id, category_id))
        except ClusterCategoryNotFound:
            raise HTTPException(404, "Cluster category not found")

    return router
