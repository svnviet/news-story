from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from .responses import MongoJSONResponse


def create_script_router(pipeline) -> APIRouter:
    router = APIRouter()

    @router.get("/scripts/{project_id}")
    def get_script(project_id: str):
        script = pipeline.scripts.repository.get(project_id)
        if not script:
            raise HTTPException(404, "Script not found")
        return MongoJSONResponse(script)

    @router.post("/scripts/{project_id}/regenerate")
    def regenerate(project_id: str, template_id: str = "short-news-v1"):
        old = pipeline.scripts.repository.get(project_id)
        if not old:
            raise HTTPException(404, "Script not found")
        sheet = pipeline.facts.repository.get(old["fact_sheet_id"])
        items = pipeline.memberships.list_for_cluster(old["cluster_id"], include_items=True)
        content, citations = pipeline.scripts.renderer.render(sheet, template_id)
        validation = pipeline.scripts.validator.validate(content["full_script"], items)
        return MongoJSONResponse(
            pipeline.scripts.repository.update(
                project_id,
                {
                    "content": content,
                    "citations": citations,
                    "validation": validation,
                    "template_id": template_id,
                    "updated_at": datetime.now(timezone.utc),
                },
            )
        )

    @router.patch("/scripts/{project_id}")
    def edit(project_id: str, changes: dict):
        return MongoJSONResponse(pipeline.scripts.repository.update(project_id, changes))

    @router.post("/scripts/{project_id}/validate")
    def validate(project_id: str):
        script = pipeline.scripts.repository.get(project_id)
        if not script:
            raise HTTPException(404, "Script not found")
        items = pipeline.memberships.list_for_cluster(script["cluster_id"], include_items=True)
        validation = pipeline.scripts.validator.validate(script["content"]["full_script"], items)
        pipeline.scripts.repository.update(project_id, {"validation": validation})
        return MongoJSONResponse(validation)

    return router
