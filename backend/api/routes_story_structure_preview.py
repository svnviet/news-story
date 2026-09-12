from fastapi import APIRouter, HTTPException

from .responses import MongoJSONResponse


def create_story_structure_preview_router(pipeline) -> APIRouter:
    """Review-only routes for the shadow pipeline (see
    docs/scriptplan-generation-flow.html). Deliberately separate from
    routes_script_plans.py: this never touches `script_plans` and nothing
    else in the API depends on it."""
    router = APIRouter()

    @router.get("/story-intelligence/clusters/{cluster_id}/story-structure-preview")
    def get_story_structure_preview(cluster_id: str):
        preview = pipeline.story_structure_previews.get_latest(cluster_id)
        if not preview:
            raise HTTPException(404, "Story structure preview not found")
        return MongoJSONResponse(preview)

    @router.post(
        "/story-intelligence/clusters/{cluster_id}/story-structure-preview/generate"
    )
    def generate_story_structure_preview(cluster_id: str, template_id: str | None = None):
        preview = pipeline.story_structure_previews.generate(
            cluster_id, template_id=template_id or "short-news"
        )
        return MongoJSONResponse(preview)

    return router
