"""Cluster -> vimo-ai video generation -> yb-integration YouTube upload,
for a story_intelligence cluster's approved fact sheet. Mirrors
web/app.py's per-article flow in the news-collection Flask app (see its
create-video/retry-video/upload-youtube routes), adapted for clusters --
see video/story_plan.py for how a cluster maps into vimo-ai's StoryPlan.

The actual create/poll/approve/upload orchestration lives in
services/video_publish_service.py, shared with the autonomous publisher
(pipeline/auto_publish/worker.py) -- this file stays a thin HTTP shell that
translates service exceptions to HTTP responses.
"""

import uuid

import requests
from clients import ThumbnailServiceError
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from services.video_publish_service import (
    PublicationAlreadyExists,
    VideoNotReady,
    VideoPublishService,
)
from settings.exceptions import ClusterNotFound

from .responses import MongoJSONResponse


class UploadYoutubeRequest(BaseModel):
    channel_id: str | None = None
    # UI groundwork for multi-platform upload -- only "youtube" is actually
    # wired to a working integration today (yb-integration is YouTube-only
    # end to end). Any other value is accepted here so the frontend can
    # offer the option, but VideoPublishService.upload() rejects it with a
    # clear "not available yet" error instead of a broken/unhandled call.
    platform: str = "youtube"


class SeoUpdateRequest(BaseModel):
    # PUT replaces the whole override set: a field left out / null reverts
    # to the auto-generated value (see VideoPublishService.update_seo).
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None


class PublishedSeoUpdateRequest(BaseModel):
    # PATCH: null / omitted = keep what is currently on YouTube.
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    category_id: str | None = None


class ThumbnailRegenerateRequest(BaseModel):
    # Omitted text/background_image_url fall back to what vimo-ai picked.
    # badge_text/footer_text: "" hides them (banner style only), null keeps
    # the thumbnail service's defaults.
    text: str | None = None
    background_image_url: str | None = None
    style: str | None = None
    width: int | None = None
    height: int | None = None
    badge_text: str | None = None
    footer_text: str | None = None


class ImageKeywordSearchScene(BaseModel):
    scene_id: str
    # Editor's edited search text for this scene, replacing the script's
    # own visual_intent-derived default (see VideoPublishService.
    # _default_scene_keywords) for this one search only -- not persisted.
    keywords: str


class ImageKeywordSearchRequest(BaseModel):
    scenes: list[ImageKeywordSearchScene]


class ImageSelectionScene(BaseModel):
    scene_id: str
    image_url: str


class ImageSelectionRequest(BaseModel):
    # Ordered -- persisted in this order and later handed to vimo-ai's
    # round-robin provided-images pool in the same order (see
    # pipeline/video/story_plan.py's manual_image_urls).
    selections: list[ImageSelectionScene]


class PreviewStoryPlanRequest(BaseModel):
    # None (the default/omitted body) means "let ScriptPlanner pick
    # automatically", same as before this existed. An empty list is a
    # real, deliberate selection (the editor unchecked everything), not
    # "no selection" -- so this must stay a plain None default, not [].
    selected_fact_ids: list[str] | None = None
    # None means "short-news" (VideoPublishService._generate_script_plan's
    # own default) -- editor's manual choice of template (e.g. "long-news"),
    # never touched by the autonomous schedule worker.
    template_id: str | None = None


def _service_error(exc: Exception, prefix: str) -> HTTPException:
    """Surfaces the upstream service's actual status/detail (e.g. vimo-ai's
    409 IDEMPOTENCY_KEY_REUSED when a cluster's video project already
    exists under a different StoryPlan snapshot) instead of always
    reporting a blanket 502, which made a real conflict indistinguishable
    from vimo-ai being down."""
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        status = exc.response.status_code
        try:
            detail = exc.response.json()
        except ValueError:
            detail = exc.response.text
        return HTTPException(status, f"{prefix}: {detail}")
    return HTTPException(502, f"{prefix}: {exc}")


def create_video_router(pipeline, db) -> APIRouter:
    router = APIRouter()
    jobs = pipeline.video_jobs
    vimo_client = pipeline.vimo_client
    youtube_client = pipeline.youtube_client
    jobs.ensure_indexes()
    publisher = VideoPublishService(pipeline, db)

    @router.get("/story-intelligence/clusters/{cluster_id}/video")
    def get_video_job(cluster_id: str):
        return MongoJSONResponse(jobs.get(cluster_id))

    @router.get("/story-intelligence/clusters/{cluster_id}/generations")
    def get_generation_history(cluster_id: str):
        if not pipeline.clusters.get(cluster_id):
            raise HTTPException(404, "Cluster not found")
        history = jobs.history(cluster_id)
        history["videos"] = publisher.with_publications(
            cluster_id, [publisher.sync_generation(v) for v in history["videos"]]
        )
        return MongoJSONResponse(history)

    def _stream_vimo_video(project_id, request, download=False):
        try:
            upstream = vimo_client.stream_video(
                project_id, range_header=request.headers.get("range"), download=download
            )
        except Exception as exc:
            raise _service_error(exc, "Không tải được video từ Vimo") from exc

        def chunks():
            try:
                yield from upstream.iter_content(chunk_size=1024 * 256)
            finally:
                upstream.close()

        forwarded = {
            key: value
            for key, value in upstream.headers.items()
            if key.casefold()
            in {
                "content-length",
                "content-range",
                "accept-ranges",
                "content-disposition",
            }
        }
        return StreamingResponse(
            chunks(),
            status_code=upstream.status_code,
            media_type="video/mp4",
            headers=forwarded,
        )

    @router.get("/story-intelligence/clusters/{cluster_id}/video/file")
    def get_video_file(cluster_id: str, request: Request, download: bool = False):
        job = jobs.get(cluster_id)
        if (
            not job
            or not job.get("vimo_project_id")
            or job.get("status")
            not in ("VIDEO_READY", "UPLOADING", "UPLOAD_FAILED", "PUBLISHED")
        ):
            raise HTTPException(404, "Video not ready")
        return _stream_vimo_video(job["vimo_project_id"], request, download)

    @router.get(
        "/story-intelligence/clusters/{cluster_id}/videos/{video_generation_id}"
    )
    def get_video_generation(cluster_id: str, video_generation_id: str):
        generation = jobs.get_video_generation(cluster_id, video_generation_id)
        if not generation:
            raise HTTPException(404, "Video generation not found")
        generation = publisher.sync_generation(generation)
        if not generation.get("script_snapshot") and generation.get("vimo_project_id"):
            try:
                script = vimo_client.get_script(generation["vimo_project_id"])
                if script:
                    jobs.record_script(cluster_id, script, video_generation_id)
                    generation["script_snapshot"] = script
            except Exception:
                pass
        return MongoJSONResponse(
            publisher.with_publications(cluster_id, [generation])[0]
        )

    @router.get(
        "/story-intelligence/clusters/{cluster_id}/videos/{video_generation_id}/file"
    )
    def get_generation_video_file(
        cluster_id: str,
        video_generation_id: str,
        request: Request,
        download: bool = False,
    ):
        generation = jobs.get_video_generation(cluster_id, video_generation_id)
        if (
            not generation
            or not generation.get("vimo_project_id")
            or generation.get("status")
            not in ("VIDEO_READY", "UPLOADING", "UPLOAD_FAILED", "PUBLISHED")
        ):
            raise HTTPException(404, "Video generation not ready")
        return _stream_vimo_video(generation["vimo_project_id"], request, download)

    @router.post("/story-intelligence/clusters/{cluster_id}/video/preview")
    def preview_story_plan(cluster_id: str, body: PreviewStoryPlanRequest = PreviewStoryPlanRequest()):
        """Step 7: build the StoryPlan (vimo-ai's actual input) and store it
        as a DRAFT for review -- does not submit anything yet. Mirrors
        news-collection's web/app.py create-llm-input route.

        body.selected_fact_ids, when given, is the editor's manual pick of
        which fact sheet facts feed the StoryPlan (include/exclude only --
        see VideoPublishService._generate_script_plan for why sentence text
        itself is never editable here)."""
        try:
            return MongoJSONResponse(
                publisher.build_preview(
                    cluster_id,
                    selected_fact_ids=body.selected_fact_ids,
                    template_id=body.template_id,
                )
            )
        except ClusterNotFound:
            raise HTTPException(404, "Cluster not found")
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.post("/story-intelligence/clusters/{cluster_id}/video/create")
    def create_video(cluster_id: str):
        """Step 8: submit the StoryPlan built in step 7 to vimo-ai. Falls
        back to building it fresh if step 7 was skipped."""
        try:
            job = publisher.submit(cluster_id)
        except ClusterNotFound:
            raise HTTPException(404, "Cluster not found")
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            raise _service_error(exc, "Không tạo được video") from exc
        return MongoJSONResponse(job)

    @router.post("/story-intelligence/clusters/{cluster_id}/video/retry")
    def retry_video(cluster_id: str):
        """Actually re-runs the failed stage (unlike resubmitting create,
        which just replays vimo-ai's cached response for the same
        Idempotency-Key and does nothing new)."""
        job = jobs.get(cluster_id)
        if not job or job.get("status") != "VIDEO_FAILED":
            raise HTTPException(409, "No failed video job to retry")
        project_id = job.get("vimo_project_id")
        stage = job.get("current_stage")
        if not project_id or not stage:
            raise HTTPException(
                409, "Missing project/stage -- create the video again from scratch"
            )
        try:
            vimo_client.retry_video_project(
                project_id,
                stage,
                idempotency_key=f"story-intelligence:retry:{project_id}:{stage}:{uuid.uuid4()}",
            )
        except Exception as exc:
            raise _service_error(exc, "Không thử lại được") from exc
        jobs.mark_retrying(cluster_id, stage=stage)
        publisher.continue_polling(
            cluster_id, project_id, job.get("video_generation_id")
        )
        return MongoJSONResponse({"status": "GENERATING"})

    @router.post("/story-intelligence/clusters/{cluster_id}/video/rebuild")
    def rebuild_video(cluster_id: str):
        """Forces a fresh render regardless of the job's current status --
        unlike /video/retry, which only unlocks once status is already
        VIDEO_FAILED. Needed because vimo-ai can report a project
        COMPLETED (job stays VIDEO_READY) while the actual render file is
        missing from its storage (observed in production: vimo-ai's own
        artifact went missing after the fact, with no automatic way for
        this side to detect it) -- there was previously no way to force a
        do-over without editing the job's status directly in MongoDB.
        Always retries VIDEO_RENDERING specifically (not current_stage),
        since that's the stage that actually produces the file; OUTPUT_VALIDATION
        alone would just re-check a file that isn't there."""
        job = jobs.get(cluster_id)
        if not job or not job.get("vimo_project_id"):
            raise HTTPException(
                409, "No video project to rebuild -- create the video first"
            )
        if job.get("status") in ("GENERATING", "UPLOADING"):
            raise HTTPException(409, "A generation or upload is already in progress")
        project_id = job["vimo_project_id"]
        try:
            vimo_client.retry_video_project(
                project_id,
                "VIDEO_RENDERING",
                idempotency_key=f"story-intelligence:rebuild:{project_id}:{uuid.uuid4()}",
            )
        except Exception as exc:
            raise _service_error(exc, "Không rebuild được video") from exc
        jobs.mark_retrying(cluster_id, stage="VIDEO_RENDERING")
        publisher.continue_polling(
            cluster_id, project_id, job.get("video_generation_id")
        )
        return MongoJSONResponse({"status": "GENERATING"})

    @router.post("/story-intelligence/clusters/{cluster_id}/video/approve-script")
    def approve_script(cluster_id: str):
        try:
            publisher.approve_script(cluster_id)
        except VideoNotReady as exc:
            raise HTTPException(409, str(exc)) from exc
        except PublicationAlreadyExists as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            raise _service_error(exc, "Không duyệt được script") from exc
        return MongoJSONResponse({"status": "GENERATING", "script_approved": True})

    @router.get("/story-intelligence/clusters/{cluster_id}/video/script")
    def get_generated_script(cluster_id: str):
        job = jobs.get(cluster_id)
        if not job or not job.get("vimo_project_id"):
            raise HTTPException(404, "Video project not found")
        # Already durably saved locally (record_script, called the moment
        # SCRIPT_GENERATION first succeeds -- see _run_poll/worker.py's
        # _check_generation) -- serve that instead of always making a fresh
        # call to vimo-ai, which needlessly fails this page whenever vimo-ai
        # is slow/down even though the script itself hasn't changed. Same
        # local-first pattern as get_video_generation below.
        if job.get("script_snapshot"):
            return MongoJSONResponse(job["script_snapshot"])
        try:
            script = vimo_client.get_script(job["vimo_project_id"])
        except Exception as exc:
            raise _service_error(exc, "Không lấy được script") from exc
        if script is None:
            raise HTTPException(404, "Generated script not ready")
        jobs.record_script(cluster_id, script, job.get("video_generation_id"))
        return MongoJSONResponse(script)

    @router.get(
        "/story-intelligence/clusters/{cluster_id}/video/images/candidates"
    )
    def get_image_candidates(cluster_id: str):
        try:
            return MongoJSONResponse(publisher.get_image_candidates(cluster_id))
        except VideoNotReady as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            raise _service_error(exc, "Không lấy được danh sách ảnh") from exc

    @router.post(
        "/story-intelligence/clusters/{cluster_id}/video/images/search"
    )
    def search_image_candidates(cluster_id: str, body: ImageKeywordSearchRequest):
        try:
            return MongoJSONResponse(
                publisher.search_images(
                    cluster_id,
                    {scene.scene_id: scene.keywords for scene in body.scenes},
                )
            )
        except VideoNotReady as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            raise _service_error(exc, "Không tìm được ảnh mới") from exc

    @router.put(
        "/story-intelligence/clusters/{cluster_id}/video/images/selection"
    )
    def save_image_selection(cluster_id: str, body: ImageSelectionRequest):
        """"Lưu lựa chọn" -- persists reusable cluster picks and a separate,
        project-scoped script-scene image mapping for the script currently
        being reviewed. It does not yet mutate Vimo's media plan."""
        try:
            return MongoJSONResponse(
                publisher.save_image_selection(
                    cluster_id,
                    [scene.model_dump() for scene in body.selections],
                )
            )
        except ClusterNotFound:
            raise HTTPException(404, "Cluster not found")
        except VideoNotReady as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.get(
        "/story-intelligence/clusters/{cluster_id}/video/images/selection"
    )
    def get_image_selection(cluster_id: str):
        return MongoJSONResponse(publisher.get_image_selection(cluster_id))

    @router.post(
        "/story-intelligence/clusters/{cluster_id}/video/render-assemble"
    )
    def render_assemble_from_saved_image_selections(cluster_id: str):
        """Render the current SCRIPT_READY project using mappings saved by
        the manual image-review page. Uses Vimo's DTO-backed render-assemble
        integration boundary rather than the normal auto-image approval path.
        """
        try:
            return MongoJSONResponse(
                publisher.render_assemble_from_saved_image_selections(cluster_id)
            )
        except VideoNotReady as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            raise _service_error(exc, "Không thể render với ảnh đã chọn") from exc

    @router.get("/story-intelligence/video/lookup")
    def lookup_video(youtube_video_id: str):
        """YouTube video id -> the cluster (and generation) that published
        it, for callers that only know the YouTube side."""
        results = publisher.lookup_by_youtube_video_id(youtube_video_id.strip())
        if not results:
            raise HTTPException(404, "Không có video nào khớp youtube_video_id")
        return MongoJSONResponse({"youtube_video_id": youtube_video_id, "matches": results})

    @router.get("/story-intelligence/clusters/{cluster_id}/video/seo")
    def get_seo(cluster_id: str):
        """Auto-generated, manually overridden and effective (what upload
        will send) title/description/tags."""
        try:
            return MongoJSONResponse(publisher.get_seo(cluster_id))
        except ClusterNotFound:
            raise HTTPException(404, "Cluster not found")
        except VideoNotReady as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.put("/story-intelligence/clusters/{cluster_id}/video/seo")
    def update_seo(cluster_id: str, body: SeoUpdateRequest):
        try:
            return MongoJSONResponse(
                publisher.update_seo(
                    cluster_id,
                    title=body.title,
                    description=body.description,
                    tags=body.tags,
                )
            )
        except ClusterNotFound:
            raise HTTPException(404, "Cluster not found")
        except VideoNotReady as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.patch("/story-intelligence/clusters/{cluster_id}/video/seo/youtube")
    def update_published_seo(cluster_id: str, body: PublishedSeoUpdateRequest):
        """Edits the live YouTube video; unlike PUT .../seo, omitted fields
        are left as they are on YouTube."""
        try:
            return MongoJSONResponse(
                publisher.update_published_seo(
                    cluster_id,
                    title=body.title,
                    description=body.description,
                    tags=body.tags,
                    category_id=body.category_id,
                )
            )
        except ClusterNotFound:
            raise HTTPException(404, "Cluster not found")
        except VideoNotReady as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            raise _service_error(exc, "Không sửa được metadata trên YouTube") from exc

    @router.delete("/story-intelligence/clusters/{cluster_id}/video/seo")
    def reset_seo(cluster_id: str):
        try:
            return MongoJSONResponse(publisher.reset_seo(cluster_id))
        except ClusterNotFound:
            raise HTTPException(404, "Cluster not found")
        except VideoNotReady as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.get("/story-intelligence/clusters/{cluster_id}/video/thumbnail")
    def get_thumbnail(cluster_id: str):
        try:
            return MongoJSONResponse(publisher.get_thumbnail(cluster_id))
        except VideoNotReady as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.put("/story-intelligence/clusters/{cluster_id}/video/thumbnail")
    def regenerate_thumbnail(cluster_id: str, body: ThumbnailRegenerateRequest):
        """Re-renders the thumbnail (new text and/or background) via the
        thumbnail service; upload then uses it."""
        try:
            return MongoJSONResponse(
                publisher.regenerate_thumbnail(cluster_id, **body.model_dump())
            )
        except VideoNotReady as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ThumbnailServiceError as exc:
            raise HTTPException(
                exc.status if exc.status in (415, 422) else 502,
                f"Thumbnail service: {exc.detail}",
            ) from exc
        except Exception as exc:
            raise _service_error(exc, "Không tạo được thumbnail") from exc

    @router.delete("/story-intelligence/clusters/{cluster_id}/video/thumbnail")
    def reset_thumbnail(cluster_id: str):
        """Drops the regenerated thumbnail; upload goes back to vimo-ai's."""
        try:
            return MongoJSONResponse(publisher.reset_thumbnail(cluster_id))
        except VideoNotReady as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.get("/story-intelligence/facebook-channels")
    def list_facebook_channels():
        try:
            return MongoJSONResponse(youtube_client.list_active_channels("facebook"))
        except Exception as exc:
            raise _service_error(exc, "Không lấy được danh sách Page Facebook") from exc

    @router.get("/story-intelligence/youtube-channels")
    def list_channels():
        try:
            return MongoJSONResponse(youtube_client.list_active_channels())
        except Exception as exc:
            raise _service_error(exc, "Không lấy được danh sách kênh YouTube") from exc

    @router.post("/story-intelligence/clusters/{cluster_id}/video/upload-youtube")
    def upload_youtube(
        cluster_id: str, body: UploadYoutubeRequest = UploadYoutubeRequest()
    ):
        return _upload(cluster_id, body)

    @router.post(
        "/story-intelligence/clusters/{cluster_id}/videos/{video_generation_id}/upload-youtube"
    )
    def upload_generation_youtube(
        cluster_id: str, video_generation_id: str, body: UploadYoutubeRequest
    ):
        return _upload(cluster_id, body, video_generation_id)

    def _upload(cluster_id, body, video_generation_id=None):
        try:
            publisher.upload(
                cluster_id,
                channel_id=body.channel_id,
                platform=body.platform,
                video_generation_id=video_generation_id,
            )
        except (VideoNotReady, PublicationAlreadyExists) as exc:
            raise HTTPException(409, str(exc)) from exc
        return MongoJSONResponse({"status": "UPLOADING"})

    @router.get("/story-intelligence/clusters/{cluster_id}/video/facebook")
    def get_facebook_reel(cluster_id: str, video_generation_id: str | None = None):
        """Caption and QA result for a Reel, and its publication if any."""
        try:
            prepared = publisher.facebook.prepare(cluster_id, video_generation_id)
        except VideoNotReady as exc:
            raise HTTPException(409, str(exc)) from exc
        row = publisher.publications.current(
            cluster_id, "facebook", prepared["video_generation_id"]
        )
        return MongoJSONResponse({**prepared, "publication": row})

    return router
