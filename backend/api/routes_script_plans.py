from fastapi import APIRouter, HTTPException

from .responses import MongoJSONResponse


def create_script_plan_router(pipeline) -> APIRouter:
    router = APIRouter()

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

    return router
