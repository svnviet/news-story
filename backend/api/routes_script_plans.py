from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from repositories import ClusterTemplateFactSelectionRepository

from .responses import MongoJSONResponse


class FactSelectionRequest(BaseModel):
    template_id: str
    fact_ids: list[str]


def create_script_plan_router(pipeline) -> APIRouter:
    router = APIRouter()
    fact_selections = ClusterTemplateFactSelectionRepository(pipeline.db)
    fact_selections.ensure_indexes()

    @router.get("/story-intelligence/clusters/{cluster_id}/script-plan")
    def get_script_plan(cluster_id: str):
        plan = pipeline.script_plans.get_latest_for_cluster(cluster_id)
        if not plan:
            raise HTTPException(404, "Script plan not found")
        return MongoJSONResponse(plan)

    @router.post("/story-intelligence/clusters/{cluster_id}/script-plan/generate")
    def generate_script_plan(cluster_id: str, template_id: str | None = None):
        fact_sheet = pipeline.facts.repository.get_latest(cluster_id)
        if not fact_sheet:
            raise HTTPException(404, "Fact sheet not found")
        plan = pipeline.script_planner.generate(
            fact_sheet, template_id=template_id or "short-news", force=True
        )
        return MongoJSONResponse(plan)

    @router.get("/story-intelligence/clusters/{cluster_id}/fact-selection")
    def get_fact_selection(cluster_id: str, template_id: str):
        """The editor's manual fact pick for this (cluster, template) pair
        from "Tạo story chi tiết" -- saved independently of ever clicking
        "Tạo Story..." (see save_fact_selection), so switching templates
        back and forth doesn't lose a pick that was never submitted."""
        return MongoJSONResponse(fact_selections.get(cluster_id, template_id))

    @router.post("/story-intelligence/clusters/{cluster_id}/fact-selection")
    def save_fact_selection(cluster_id: str, body: FactSelectionRequest):
        return MongoJSONResponse(
            fact_selections.save(cluster_id, body.template_id, body.fact_ids)
        )

    return router
