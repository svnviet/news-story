"""Weekly recap groups: an ordered, chaptered list of clusters whose published
videos vimo-ai stitches into one new video from the scripts and TTS it already
holds. This module only parses requests and calls services/recap_group_service.py;
see docs/vimo-recap-composition-api-spec.md section 9."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field
from services.recap_group_service import RecapGroupError
from services.signed_links import sign

from .responses import MongoJSONResponse

PREFIX = "/story-intelligence/recap-groups"


class TriggerBody(BaseModel):
    week: str | None = None
    dry_run: bool = False


class CreateBody(BaseModel):
    title: str
    cluster_ids: list[str] = Field(default_factory=list)
    period: dict | None = None
    created_by: str | None = None


class ClustersBody(BaseModel):
    cluster_ids: list[str]
    position: int | None = None


class OrderBody(BaseModel):
    cluster_ids: list[str]


class ChapterBody(BaseModel):
    chapter_id: str | None = None
    title: str


class ChaptersBody(BaseModel):
    chapters: list[ChapterBody]
    assignments: dict[str, str] = Field(default_factory=dict)


class OutputBody(BaseModel):
    width: int | None = None
    height: int | None = None
    fps: int | None = None


class PatchBody(BaseModel):
    title: str | None = None
    period: dict | None = None
    output: OutputBody | None = None
    drop_trailing_sentences: int | None = Field(default=None, ge=0, le=3)
    item_drop: dict[str, int | None] | None = None


class MergeBody(BaseModel):
    source_group_ids: list[str]
    mode: str = "append"


def create_recap_groups_router(service, vimo_client, link_secret: str = "") -> APIRouter:
    router = APIRouter()
    service.ensure_indexes()

    def call(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except RecapGroupError as exc:
            raise HTTPException(exc.status_code, str(exc) or type(exc).__name__) from exc

    @router.post(f"{PREFIX}/trigger-weekly")
    def trigger_weekly(body: TriggerBody | None = None):
        body = body or TriggerBody()
        result = call(service.trigger_weekly, week=body.week, dry_run=body.dry_run)
        # 201 only when a new group was written; an existing week is a plain 200.
        status = 201 if result.get("created") else 200
        return MongoJSONResponse(result, status_code=status)

    @router.post(PREFIX)
    def create_group(body: CreateBody):
        group = call(
            service.create, body.title, body.cluster_ids, body.period, body.created_by
        )
        return MongoJSONResponse(group, status_code=201)

    @router.get(PREFIX)
    def list_groups(status: str | None = None, week: str | None = None, limit: int = 50):
        return MongoJSONResponse(service.list(status=status, week=week, limit=limit))

    @router.get(PREFIX + "/{group_id}")
    def get_group(group_id: str):
        return MongoJSONResponse(call(service.get_detail, group_id))

    @router.post(PREFIX + "/{group_id}/clusters")
    def add_clusters(group_id: str, body: ClustersBody):
        return MongoJSONResponse(
            call(service.add_clusters, group_id, body.cluster_ids, body.position)
        )

    @router.delete(PREFIX + "/{group_id}/clusters")
    def remove_clusters(group_id: str, body: ClustersBody):
        return MongoJSONResponse(call(service.remove_clusters, group_id, body.cluster_ids))

    @router.put(PREFIX + "/{group_id}/order")
    def set_order(group_id: str, body: OrderBody):
        return MongoJSONResponse(call(service.set_order, group_id, body.cluster_ids))

    @router.put(PREFIX + "/{group_id}/chapters")
    def set_chapters(group_id: str, body: ChaptersBody):
        return MongoJSONResponse(
            call(
                service.set_chapters,
                group_id,
                [c.model_dump() for c in body.chapters],
                body.assignments,
            )
        )

    @router.patch(PREFIX + "/{group_id}")
    def patch_group(group_id: str, body: PatchBody):
        return MongoJSONResponse(
            call(
                service.patch,
                group_id,
                title=body.title,
                output=body.output.model_dump(exclude_none=True) if body.output else None,
                period=body.period,
                drop_trailing_sentences=body.drop_trailing_sentences,
                item_drop=body.item_drop,
            )
        )

    @router.post(PREFIX + "/{group_id}/merge")
    def merge_groups(group_id: str, body: MergeBody):
        return MongoJSONResponse(
            call(service.merge, group_id, body.source_group_ids, body.mode)
        )

    @router.post(PREFIX + "/{group_id}/refresh-sources")
    def refresh_sources(group_id: str):
        return MongoJSONResponse(call(service.refresh_sources, group_id))

    @router.post(PREFIX + "/{group_id}/send")
    def send_group(group_id: str, dry_run: bool = False):
        result = call(service.send, group_id, dry_run=dry_run)
        return MongoJSONResponse(result, status_code=200 if dry_run else 202)

    @router.get(PREFIX + "/{group_id}/status")
    def get_status(group_id: str):
        return MongoJSONResponse(call(service.refresh_status, group_id))

    @router.post(PREFIX + "/{group_id}/cancel")
    def cancel_group(group_id: str):
        return MongoJSONResponse(call(service.cancel, group_id))

    @router.post(PREFIX + "/{group_id}/reopen")
    def reopen_group(group_id: str):
        return MongoJSONResponse(call(service.reopen, group_id))

    @router.get(PREFIX + "/{group_id}/chapters.txt")
    def chapters_txt(group_id: str):
        return PlainTextResponse(call(service.chapters_text, group_id))

    @router.post(PREFIX + "/{group_id}/video-link")
    def video_link(group_id: str, ttl_seconds: int = 3600):
        """Relative URL a <video> element can play for the next hour."""
        group = call(service.get, group_id)
        if group["status"] != "completed":
            raise HTTPException(404, "Recap video is not ready")
        url = f"{PREFIX}/{group_id}/video"
        if link_secret:
            query = sign(link_secret, f"recap-video:{group_id}", min(max(ttl_seconds, 60), 86400))
            url += f"?exp={query['exp']}&sig={query['sig']}"
        return {"url": url}

    @router.get(PREFIX + "/{group_id}/video")
    def get_video(group_id: str, request: Request, download: bool = False):
        group = call(service.get, group_id)
        composition_id = group["vimo"].get("composition_id")
        if group["status"] != "completed" or not composition_id:
            raise HTTPException(404, "Recap video is not ready")
        try:
            upstream = vimo_client.stream_composition_video(
                composition_id, range_header=request.headers.get("range"), download=download
            )
        except Exception as exc:
            raise HTTPException(502, f"Không tải được video từ Vimo: {exc}") from exc

        def chunks():
            try:
                yield from upstream.iter_content(chunk_size=1024 * 256)
            finally:
                upstream.close()

        forwarded = {
            key: value
            for key, value in upstream.headers.items()
            if key.casefold()
            in {"content-length", "content-range", "accept-ranges", "content-disposition"}
        }
        return StreamingResponse(
            chunks(), status_code=upstream.status_code, media_type="video/mp4", headers=forwarded
        )

    return router
