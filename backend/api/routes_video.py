"""Cluster -> vimo-ai video generation -> yb-integration YouTube upload,
for a story_intelligence cluster's approved fact sheet. Mirrors
web/app.py's per-article flow in the news-collection Flask app (see its
create-video/retry-video/upload-youtube routes), adapted for clusters --
see video/story_plan.py for how a cluster maps into vimo-ai's StoryPlan.
"""

import threading
import uuid
from pathlib import Path

import requests
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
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


def create_video_router(pipeline, db) -> APIRouter:
    router = APIRouter()
    jobs = pipeline.video_jobs
    vimo_client = pipeline.vimo_client
    youtube_client = pipeline.youtube_client
    jobs.ensure_indexes()

    def _run_poll(cluster_id, project_id):
        try:
            project = vimo_client.poll_video_project(project_id, lambda p: jobs.record_poll_progress(cluster_id, p))
            if project["status"] == "COMPLETED":
                jobs.mark_video_ready(cluster_id, vimo_client.get_video_project_output(project_id))
            elif project["status"] == "SCRIPT_READY" and not project.get("script_approved"):
                jobs.mark_script_ready(cluster_id)
            else:
                jobs.mark_video_failed(cluster_id, project.get("failure_message") or f"status={project['status']}")
        except Exception as exc:
            jobs.mark_video_failed(cluster_id, str(exc))

    @router.get("/story-intelligence/clusters/{cluster_id}/video")
    def get_video_job(cluster_id: str):
        return MongoJSONResponse(jobs.get(cluster_id))

    @router.get("/story-intelligence/clusters/{cluster_id}/video/file")
    def get_video_file(cluster_id: str):
        """Streams the rendered MP4 so the review UI can play it directly.
        story-api has no network access to vimo-ai's storage layer (see
        VIMO_AI_URL's docstring) -- video_uri is a path on the same shared
        volume yb-integration reads from to upload to YouTube, so this just
        reads it off disk. FileResponse handles Range requests (seeking)
        natively."""
        job = jobs.get(cluster_id)
        if not job or not job.get("video_uri"):
            raise HTTPException(404, "Video not ready")
        root = Path(Config.VIMO_ARTIFACT_ROOT).resolve()
        path = Path(job["video_uri"]).resolve()
        if root not in path.parents:
            raise HTTPException(404, "Video not ready")
        if not path.is_file():
            raise HTTPException(404, "Video file missing on disk")
        return FileResponse(path, media_type="video/mp4", filename=f"{cluster_id}.mp4")

    def _generate_script_plan(cluster_id):
        """Script Plan first, then StoryPlan is built from its selected
        content -- see pipeline/video/story_plan.py's module docstring.
        Returns None when there's no fact sheet yet (build_story_plan
        degrades to the cluster headline in that case, same as before)."""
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
        plan = story_plan_builder.build_story_plan(db, cluster, script_plan)
        existing_job = jobs.get(cluster_id)
        if existing_job and existing_job.get("vimo_project_id"):
            # A video has already been submitted for this cluster (create or
            # approve-script already ran) -- return the freshly built plan
            # for display, but don't persist it or touch status. Previously
            # this unconditionally called set_draft(), which reset status
            # back to DRAFT and overwrote the stored story_plan_preview even
            # for an already-GENERATING/VIDEO_READY job: the UI lost track
            # of the real state, and a later /video/create retry rebuilt the
            # plan fresh and submitted it under the same per-cluster
            # idempotency key as the original, 409ing against vimo-ai
            # (IDEMPOTENCY_KEY_REUSED) because the payload no longer matched
            # byte-for-byte.
            return MongoJSONResponse({"status": existing_job.get("status", "DRAFT"), "story_plan_preview": plan})
        jobs.set_draft(cluster_id, plan)
        return MongoJSONResponse({"status": "DRAFT", "story_plan_preview": plan})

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
            plan = story_plan_builder.build_story_plan(db, cluster, script_plan)
        try:
            created = vimo_client.create_video_project(
                plan,
                idempotency_key=f"story-intelligence:{cluster_id}:v1",
            )
            project_id = created["video_project_id"]
        except Exception as exc:
            raise _service_error(exc, "Không tạo được video") from exc

        jobs.set_generating(cluster_id, project_id, plan)
        threading.Thread(target=_run_poll, args=(cluster_id, project_id), daemon=True).start()
        return MongoJSONResponse({"status": "GENERATING", "vimo_project_id": project_id})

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
        threading.Thread(target=_run_poll, args=(cluster_id, project_id), daemon=True).start()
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
        threading.Thread(target=_run_poll, args=(cluster_id, project_id), daemon=True).start()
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
        absolute_file_path = job["video_uri"]  # vimo-ai's own output path, already absolute

        jobs.mark_uploading(cluster_id)

        def run():
            try:
                job_id = youtube_client.publish(
                    cluster_id,
                    job["vimo_project_id"],
                    headline,
                    absolute_file_path,
                    job.get("video_checksum"),
                    job.get("video_file_size"),
                    job.get("duration_seconds"),
                    channel_id=body.channel_id,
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
