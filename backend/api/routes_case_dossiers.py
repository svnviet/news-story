from fastapi import APIRouter, HTTPException

from services.case_dossier_service import CaseDossierClusterNotFound

from .responses import MongoJSONResponse


def create_case_dossiers_router(service) -> APIRouter:
    router = APIRouter()

    @router.get("/story-intelligence/case-dossiers")
    def list_dossiers(ready: bool | None = None, limit: int = 50):
        return MongoJSONResponse(service.list(ready=ready, limit=min(limit, 200)))

    @router.get("/story-intelligence/clusters/{cluster_id}/case-dossier")
    def get_dossier(cluster_id: str, refresh: bool = False):
        try:
            return MongoJSONResponse(service.get(cluster_id, refresh=refresh))
        except CaseDossierClusterNotFound:
            raise HTTPException(404, "Cluster not found")

    @router.get("/story-intelligence/clusters/{cluster_id}/case-links")
    def get_case_links(cluster_id: str):
        try:
            return MongoJSONResponse(service.case_links(cluster_id))
        except CaseDossierClusterNotFound:
            raise HTTPException(404, "Cluster not found")

    @router.put("/story-intelligence/cases/{case_id}/links/{kind}/{ref_id}")
    def set_link_status(case_id: str, kind: str, ref_id: str, body: dict):
        if kind not in ("cluster", "article"):
            raise HTTPException(422, "kind must be cluster or article")
        try:
            updated = service.set_link_status(case_id, kind, ref_id, body.get("status"))
        except ValueError as error:
            raise HTTPException(422, str(error))
        if not updated:
            raise HTTPException(404, "Link not found")
        return {"case_id": case_id, "kind": kind, "ref_id": ref_id, "status": body["status"]}

    return router
