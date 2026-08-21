"""Cluster -> vimo-ai video generation -> yb-integration YouTube upload,
for a story_intelligence cluster's approved fact sheet. Mirrors
web/app.py's per-article flow in the news-collection Flask app (see its
create-video/retry-video/upload-youtube routes), adapted for clusters --
see video/story_plan.py for how a cluster maps into vimo-ai's StoryPlan.
"""

import hashlib
import json
import re
import threading
import uuid

import requests
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from pipeline.video import story_plan as story_plan_builder
from settings import Config
from .responses import MongoJSONResponse


class UploadYoutubeRequest(BaseModel):
    channel_id: str | None = None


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


def _hashtag(text: str) -> str:
    """A tag/category string -> a single hashtag token: strip whitespace and
    hyphens (category slugs are hyphenated, e.g. "phap-luat"), no spaces
    left since a space would end the hashtag early on YouTube."""
    return "#" + re.sub(r"[\s-]+", "", text.strip())


def _youtube_metadata(job: dict) -> tuple[str, list[str]]:
    """Description/tags for the YouTube upload -- previously always sent
    empty, so every video published with no context or discoverability.
    Built from the same script/StoryPlan snapshot already stored on the
    job (see record_script/set_draft): each scene's headline as a short
    bullet (not the full narration -- that made descriptions very long),
    each source article as its own link line (YouTube auto-linkifies bare
    URLs), and a hashtag footer -- #Shorts so the API upload (unlike an
    in-app recording) reliably classifies as a Short, #tin360 as the fixed
    brand tag, then 2 more drawn from this cluster's own category/keywords
    instead of a static, identical-on-every-video #tintuc."""
    story_plan = ((job.get("story_plan_preview") or {}).get("story_plan")) or {}
    scenes = ((job.get("script_snapshot") or {}).get("scenes")) or []

    keywords: list[str] = []
    for scene in scenes:
        for keyword in (scene.get("visual_intent") or {}).get("keywords") or []:
            if keyword not in keywords:
                keywords.append(keyword)
    category = story_plan.get("category")
    candidate_tags = ([category] if category else []) + keywords

    tags, seen, total_length = [], set(), 0
    for tag in candidate_tags:
        tag = tag.strip()[:30]
        key = tag.casefold()
        if not tag or key in seen:
            continue
        total_length += len(tag) + 1  # YouTube caps combined tag length around 500 chars
        if total_length > 450:
            break
        seen.add(key)
        tags.append(tag)

    headlines = [scene["headline"].strip() for scene in scenes if scene.get("headline", "").strip()]
    bullets = "\n".join(f"• {headline}" for headline in headlines)
    source_urls = [source["article_url"] for source in story_plan.get("sources") or [] if source.get("article_url")]
    topic_hashtags = [_hashtag(tag) for tag in tags if tag != category][:2]
    hashtags = " ".join(part for part in ("#Shorts", "#tin360", *([_hashtag(category)] if category else []), *topic_hashtags) if part)
    description_lines = [line for line in (
        bullets,
        "Nguồn:\n" + "\n".join(source_urls) if source_urls else None,
        hashtags,
    ) if line]
    description = "\n\n".join(description_lines)[:4900]  # YouTube's description cap is 5000 chars
    return description, tags


def create_video_router(pipeline, db) -> APIRouter:
    router = APIRouter()
    jobs = pipeline.video_jobs
    vimo_client = pipeline.vimo_client
    youtube_client = pipeline.youtube_client
    jobs.ensure_indexes()

    def _run_poll(cluster_id, project_id, video_generation_id):
        try:
            project = vimo_client.poll_video_project(
                project_id, lambda p: jobs.record_poll_progress(cluster_id, p, video_generation_id)
            )
            if project["status"] == "COMPLETED":
                jobs.mark_video_ready(cluster_id, vimo_client.get_video_project_output(project_id), video_generation_id)
            elif project["status"] == "SCRIPT_READY" and not project.get("script_approved"):
                script = vimo_client.get_script(project_id)
                if script:
                    jobs.record_script(cluster_id, script, video_generation_id)
                jobs.mark_script_ready(cluster_id, video_generation_id)
            else:
                jobs.mark_video_failed(
                    cluster_id, project.get("failure_message") or f"status={project['status']}", video_generation_id
                )
        except Exception as exc:
            jobs.mark_video_failed(cluster_id, str(exc), video_generation_id)

    @router.get("/story-intelligence/clusters/{cluster_id}/video")
    def get_video_job(cluster_id: str):
        return MongoJSONResponse(jobs.get(cluster_id))

    @router.get("/story-intelligence/clusters/{cluster_id}/generations")
    def get_generation_history(cluster_id: str):
        if not pipeline.clusters.get(cluster_id):
            raise HTTPException(404, "Cluster not found")
        return MongoJSONResponse(jobs.history(cluster_id))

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
            key: value for key, value in upstream.headers.items()
            if key.casefold() in {"content-length", "content-range", "accept-ranges", "content-disposition"}
        }
        return StreamingResponse(chunks(), status_code=upstream.status_code, media_type="video/mp4", headers=forwarded)

    @router.get("/story-intelligence/clusters/{cluster_id}/video/file")
    def get_video_file(cluster_id: str, request: Request):
        job = jobs.get(cluster_id)
        if not job or not job.get("vimo_project_id") or job.get("status") not in ("VIDEO_READY", "UPLOADING", "UPLOAD_FAILED", "PUBLISHED"):
            raise HTTPException(404, "Video not ready")
        return _stream_vimo_video(job["vimo_project_id"], request)

    @router.get("/story-intelligence/clusters/{cluster_id}/videos/{video_generation_id}")
    def get_video_generation(cluster_id: str, video_generation_id: str):
        generation = jobs.get_video_generation(cluster_id, video_generation_id)
        if not generation:
            raise HTTPException(404, "Video generation not found")
        if not generation.get("script_snapshot") and generation.get("vimo_project_id"):
            try:
                script = vimo_client.get_script(generation["vimo_project_id"])
                if script:
                    jobs.record_script(cluster_id, script, video_generation_id)
                    generation["script_snapshot"] = script
            except Exception:
                pass
        return MongoJSONResponse(generation)

    @router.get("/story-intelligence/clusters/{cluster_id}/videos/{video_generation_id}/file")
    def get_generation_video_file(cluster_id: str, video_generation_id: str, request: Request, download: bool = False):
        generation = jobs.get_video_generation(cluster_id, video_generation_id)
        if not generation or not generation.get("vimo_project_id") or generation.get("status") not in ("VIDEO_READY", "UPLOADING", "UPLOAD_FAILED", "PUBLISHED"):
            raise HTTPException(404, "Video generation not ready")
        return _stream_vimo_video(generation["vimo_project_id"], request, download)

    def _generate_script_plan(cluster_id):
        """Editorial Plan first, then Vimo StoryPlan only changes its shape."""
        fact_sheet = pipeline.facts.repository.get_latest(cluster_id)
        if not fact_sheet:
            return None
        return pipeline.script_planner.generate(fact_sheet)

    @router.post("/story-intelligence/clusters/{cluster_id}/video/preview")
    def preview_story_plan(cluster_id: str):
        """Step 7: build the StoryPlan (vimo-ai's actual input) and store it
        as a DRAFT for review -- does not submit anything yet. Mirrors
        news-collection's web/app.py create-llm-input route."""
        cluster = pipeline.clusters.get(cluster_id)
        if not cluster:
            raise HTTPException(404, "Cluster not found")
        script_plan = _generate_script_plan(cluster_id)
        try:
            plan = story_plan_builder.build_story_plan(db, cluster, script_plan)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        # Always append a new story snapshot. Completed/failed video attempts
        # remain linked to the previous story generation.
        return MongoJSONResponse(jobs.set_draft(cluster_id, plan, script_plan))

    @router.post("/story-intelligence/clusters/{cluster_id}/video/create")
    def create_video(cluster_id: str):
        """Step 8: submit the StoryPlan built in step 7 to vimo-ai. Falls
        back to building it fresh if step 7 was skipped."""
        cluster = pipeline.clusters.get(cluster_id)
        if not cluster:
            raise HTTPException(404, "Cluster not found")
        existing_job = jobs.get(cluster_id)
        plan = (existing_job or {}).get("story_plan_preview")
        if not plan:
            script_plan = _generate_script_plan(cluster_id)
            try:
                plan = story_plan_builder.build_story_plan(db, cluster, script_plan)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
            jobs.set_draft(cluster_id, plan, script_plan)
        try:
            # Bind idempotency to the reviewed StoryPlan snapshot. Reusing a
            # cluster-wide `:v1` key made a new Editorial Plan collide with
            # the old payload after the cluster/fact sheet changed.
            plan_hash = hashlib.sha256(
                json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            ).hexdigest()[:16]
            story_generation_id = (jobs.get(cluster_id) or {}).get("story_generation_id") or "legacy"
            created = vimo_client.create_video_project(
                plan,
                idempotency_key=f"story-intelligence:{cluster_id}:{story_generation_id}:{plan_hash}",
            )
            project_id = created["video_project_id"]
        except Exception as exc:
            raise _service_error(exc, "Không tạo được video") from exc

        job = jobs.set_generating(cluster_id, project_id, plan)
        threading.Thread(
            target=_run_poll, args=(cluster_id, project_id, job["video_generation_id"]), daemon=True
        ).start()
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
            raise HTTPException(409, "Missing project/stage -- create the video again from scratch")
        try:
            vimo_client.retry_video_project(
                project_id,
                stage,
                idempotency_key=f"story-intelligence:retry:{project_id}:{stage}:{uuid.uuid4()}",
            )
        except Exception as exc:
            raise _service_error(exc, "Không thử lại được") from exc
        jobs.mark_retrying(cluster_id)
        threading.Thread(
            target=_run_poll, args=(cluster_id, project_id, job.get("video_generation_id")), daemon=True
        ).start()
        return MongoJSONResponse({"status": "GENERATING"})

    @router.post("/story-intelligence/clusters/{cluster_id}/video/approve-script")
    def approve_script(cluster_id: str):
        job = jobs.get(cluster_id)
        if not job or job.get("status") != "SCRIPT_READY" or not job.get("vimo_project_id"):
            raise HTTPException(409, "Script is not ready for approval")
        project_id = job["vimo_project_id"]
        try:
            vimo_client.approve_script(
                project_id,
                idempotency_key=f"story-intelligence:approve-script:{project_id}:{uuid.uuid4()}",
            )
        except Exception as exc:
            raise _service_error(exc, "Không duyệt được script") from exc
        jobs.mark_retrying(cluster_id)
        threading.Thread(
            target=_run_poll, args=(cluster_id, project_id, job.get("video_generation_id")), daemon=True
        ).start()
        return MongoJSONResponse({"status": "GENERATING", "script_approved": True})

    @router.get("/story-intelligence/clusters/{cluster_id}/video/script")
    def get_generated_script(cluster_id: str):
        job = jobs.get(cluster_id)
        if not job or not job.get("vimo_project_id"):
            raise HTTPException(404, "Video project not found")
        try:
            script = vimo_client.get_script(job["vimo_project_id"])
        except Exception as exc:
            raise _service_error(exc, "Không lấy được script") from exc
        if script is None:
            raise HTTPException(404, "Generated script not ready")
        return MongoJSONResponse(script)

    @router.get("/story-intelligence/youtube-channels")
    def list_channels():
        try:
            return MongoJSONResponse(youtube_client.list_active_channels())
        except Exception as exc:
            raise _service_error(exc, "Không lấy được danh sách kênh YouTube") from exc

    @router.post("/story-intelligence/clusters/{cluster_id}/video/upload-youtube")
    def upload_youtube(cluster_id: str, body: UploadYoutubeRequest = UploadYoutubeRequest()):
        job = jobs.get(cluster_id)
        if not job or job.get("status") not in ("VIDEO_READY", "UPLOAD_FAILED"):
            raise HTTPException(409, "Video not ready to upload")
        cluster = pipeline.clusters.get(cluster_id) or {}
        headline = (cluster.get("canonical_title") or "Untitled")[:100]
        # yb-integration no longer shares a filesystem with vimo-ai/story-api
        # (see clients/youtube_integration_client.py), so it fetches the
        # render over HTTP from this same route instead of a local path.
        file_url = f"{Config.STORY_API_PUBLIC_URL.rstrip('/')}/story-intelligence/clusters/{cluster_id}/video/file"
        description, tags = _youtube_metadata(job)

        jobs.mark_uploading(cluster_id)

        def run():
            try:
                job_id = youtube_client.publish(
                    cluster_id,
                    job["vimo_project_id"],
                    headline,
                    file_url,
                    job.get("video_checksum"),
                    job.get("video_file_size"),
                    job.get("duration_seconds"),
                    channel_id=body.channel_id,
                    description=description,
                    tags=tags,
                )
                jobs.link_upload_job(cluster_id, job_id)
                result = youtube_client.poll_publication_job(
                    job_id, lambda pub_job: jobs.record_upload_progress(cluster_id, pub_job["status"])
                )
                if result["status"] == "PUBLISHED":
                    youtube_url = (result.get("published_video") or {}).get("youtube_url")
                    jobs.mark_published(cluster_id, youtube_url)
                else:
                    jobs.mark_upload_failed(cluster_id, f"status={result['status']}")
            except Exception as exc:
                jobs.mark_upload_failed(cluster_id, str(exc))

        threading.Thread(target=run, daemon=True).start()
        return MongoJSONResponse({"status": "UPLOADING"})

    return router
