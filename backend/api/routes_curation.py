"""Curation API: browse clusters/facts and build a ~30-minute curated story
(chapters + scenes) by hand or by Claude. Internal only -- see
services/curation_service.py and docs/curation-api.md."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from services.curation_service import CuratedStoryNotFound, CurationError

from .responses import MongoJSONResponse

PREFIX = "/story-intelligence/curation"


class Chapter(BaseModel):
    chapter_id: str | None = None
    title: str
    question: str | None = None
    cluster_ids: list[str] = Field(default_factory=list)
    target_seconds: int | None = None
    notes: str | None = None


class FactRef(BaseModel):
    cluster_id: str
    fact_id: str


class Scene(BaseModel):
    scene_id: str | None = None
    chapter_id: str
    headline: str = ""
    narration: str
    grounding_mode: str = "fact_grounded"
    fact_refs: list[FactRef] = Field(default_factory=list)
    visual_hint: str | None = None


class CreateStory(BaseModel):
    title: str
    central_question: str
    target_seconds: int | None = None
    notes: str | None = None
    created_by: str | None = None
    chapters: list[Chapter] | None = None


class UpdateStory(BaseModel):
    title: str | None = None
    central_question: str | None = None
    target_seconds: int | None = None
    notes: str | None = None
    status: str | None = None


class ChaptersBody(BaseModel):
    chapters: list[Chapter]


class ScenesBody(BaseModel):
    scenes: list[Scene]


def create_curation_router(curation) -> APIRouter:
    router = APIRouter()

    def call(fn, *args, **kwargs):
        try:
            return MongoJSONResponse(fn(*args, **kwargs))
        except CuratedStoryNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except CurationError as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.get(f"{PREFIX}/clusters")
    def catalog(
        q: str | None = None,
        category_id: str | None = None,
        since_days: int = 30,
        status: str | None = None,
        min_articles: int = 0,
        min_facts: int = 0,
        exclude_published: bool = False,
        sort: str = "recent",
        limit: int = 50,
        after: str | None = None,
    ):
        return call(
            curation.catalog,
            after=after,
            q=q,
            category_id=category_id,
            since_days=since_days,
            status=status,
            min_articles=min_articles,
            min_facts=min_facts,
            exclude_published=exclude_published,
            sort=sort,
            limit=limit,
        )

    @router.get(f"{PREFIX}/clusters/{{cluster_id}}/facts")
    def cluster_facts(cluster_id: str):
        return call(curation.cluster_facts, cluster_id)

    @router.post(f"{PREFIX}/stories")
    def create_story(body: CreateStory):
        data = body.model_dump()
        chapters = data.pop("chapters")
        return call(curation.create, **data, chapters=chapters)

    @router.get(f"{PREFIX}/stories")
    def list_stories(status: str | None = None, limit: int = 50):
        return call(curation.list, status=status, limit=limit)

    @router.get(f"{PREFIX}/stories/{{curated_id}}")
    def get_story(curated_id: str):
        return call(curation.get, curated_id)

    @router.patch(f"{PREFIX}/stories/{{curated_id}}")
    def update_story(curated_id: str, body: UpdateStory):
        return call(curation.update_meta, curated_id, body.model_dump())

    @router.delete(f"{PREFIX}/stories/{{curated_id}}")
    def delete_story(curated_id: str):
        return call(lambda: curation.delete(curated_id) or {"deleted": curated_id})

    @router.put(f"{PREFIX}/stories/{{curated_id}}/chapters")
    def set_chapters(curated_id: str, body: ChaptersBody):
        return call(curation.set_chapters, curated_id, [c.model_dump() for c in body.chapters])

    @router.put(f"{PREFIX}/stories/{{curated_id}}/scenes")
    def set_scenes(curated_id: str, body: ScenesBody):
        return call(curation.set_scenes, curated_id, [s.model_dump() for s in body.scenes])

    @router.get(f"{PREFIX}/stories/{{curated_id}}/estimate")
    def estimate(curated_id: str):
        return call(curation.estimate, curated_id)

    return router
