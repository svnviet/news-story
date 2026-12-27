"""Read-only bulk export for other services. Always needs a token (see api/auth.py)."""

from fastapi import APIRouter, HTTPException
from services.export_service import ExportError

from .responses import MongoJSONResponse


def create_export_router(export) -> APIRouter:
    router = APIRouter()

    @router.get("/story-intelligence/export/clusters")
    def export_clusters(
        category_id: str | None = None,
        cluster_category_id: str | None = None,
        entity: str | None = None,
        fact_status: str | None = None,
        q: str | None = None,
        updated_since: str | None = None,
        after: str | None = None,
        min_facts: int = 1,
        limit: int = 50,
    ):
        try:
            return MongoJSONResponse(export.clusters_with_facts(
                category_id=category_id, cluster_category_id=cluster_category_id,
                entity=entity, fact_status=fact_status, q=q, updated_since=updated_since,
                after=after, min_facts=min_facts, limit=limit,
            ))
        except ExportError as exc:
            raise HTTPException(400, str(exc)) from exc

    return router
