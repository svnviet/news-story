from fastapi import APIRouter, HTTPException

from .responses import MongoJSONResponse


def create_fact_sheet_router(pipeline) -> APIRouter:
    router = APIRouter()

    @router.get("/fact-sheets/{fact_sheet_id}")
    def get_sheet(fact_sheet_id: str):
        sheet = pipeline.facts.repository.get(fact_sheet_id)
        if not sheet:
            raise HTTPException(404, "Fact sheet not found")
        return MongoJSONResponse(sheet)

    @router.patch("/fact-sheets/{fact_sheet_id}/facts/{fact_id}")
    def edit_fact(fact_sheet_id: str, fact_id: str, changes: dict):
        sheet = pipeline.facts.repository.replace_fact(fact_sheet_id, fact_id, changes)
        if not sheet:
            raise HTTPException(404, "Fact sheet not found")
        return MongoJSONResponse(sheet)

    @router.post("/fact-sheets/{fact_sheet_id}/generate-script")
    def generate(fact_sheet_id: str, template_id: str = "short-news-v1"):
        sheet = pipeline.facts.repository.get(fact_sheet_id)
        if not sheet:
            raise HTTPException(404, "Fact sheet not found")
        items = pipeline.memberships.list_for_cluster(sheet["cluster_id"], include_items=True)
        return MongoJSONResponse(pipeline.scripts.generate(sheet, items, template_id))

    return router
