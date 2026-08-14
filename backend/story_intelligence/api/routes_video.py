"""Cluster -> vimo-ai video generation -> yb-integration YouTube upload,
for a story_intelligence cluster's approved fact sheet. Mirrors
web/app.py's per-article flow in the news-collection Flask app (see its
create-video/retry-video/upload-youtube routes), adapted for clusters --
see video/story_plan.py for how a cluster maps into vimo-ai's StoryPlan.
"""

import threading
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from story_intelligence.video import story_plan as story_plan_builder
from story_intelligence.video import vimo_client, yb_client

from .responses import MongoJSONResponse


class UploadYoutubeRequest(BaseModel):
    channel_id: str | None = None


def create_video_router(pipeline, db) -> APIRouter:
    router = APIRouter()
    jobs = db.cluster_video_jobs
    jobs.create_index("cluster_id", unique=True)

    def _run_poll(cluster_id, project_id):
        def on_update(project):
            jobs.update_one(
                {"cluster_id": cluster_id},
                {
                    "$set": {
                        "pipeline_status": project["status"],
                        "current_stage": project.get("current_stage"),
                        "stage_runs": project.get("stage_runs", []),
                        "updated_at": datetime.now(timezone.utc),
                    }
                },
            )

        try:
            project = vimo_client.poll_video_project(project_id, on_update)
            if project["status"] == "COMPLETED":
                output = vimo_client.get_output(project_id)
                jobs.update_one(
                    {"cluster_id": cluster_id},
                    {
                        "$set": {
                            "status": "VIDEO_READY",
                            "video_uri": output["videoUri"],
                            "video_checksum": output["contentHash"],
                            "video_file_size": output["fileSize"],
                            "duration_seconds": output["durationMs"] / 1000,
                            "updated_at": datetime.now(timezone.utc),
                        }
                    },
                )
            else:
                jobs.update_one(
                    {"cluster_id": cluster_id},
                    {
                        "$set": {
                            "status": "VIDEO_FAILED",
                            "error_message": project.get("failure_message") or f"status={project['status']}",
                            "updated_at": datetime.now(timezone.utc),
                        }
                    },
                )
        except Exception as exc:
            jobs.update_one(
                {"cluster_id": cluster_id},
                {"$set": {"status": "VIDEO_FAILED", "error_message": str(exc), "updated_at": datetime.now(timezone.utc)}},
            )

    @router.get("/story-intelligence/clusters/{cluster_id}/video")
    def get_video_job(cluster_id: str):
        return MongoJSONResponse(jobs.find_one({"cluster_id": cluster_id}))

    @router.post("/story-intelligence/clusters/{cluster_id}/video/preview")
    def preview_story_plan(cluster_id: str):
        """Step 7: build the StoryPlan (vimo-ai's actual input) and store it
        as a DRAFT for review -- does not submit anything yet. Mirrors
        news-collection's web/app.py create-llm-input route."""
        cluster = pipeline.clusters.get(cluster_id)
        if not cluster:
            raise HTTPException(404, "Cluster not found")
        fact_sheet = pipeline.facts.repository.get_latest(cluster_id)
        plan = story_plan_builder.build_story_plan(db, cluster, fact_sheet)
        now = datetime.now(timezone.utc)
        jobs.update_one(
            {"cluster_id": cluster_id},
            {
                "$set": {"status": "DRAFT", "story_plan_preview": plan, "updated_at": now},
                "$setOnInsert": {"cluster_id": cluster_id, "created_at": now},
            },
            upsert=True,
        )
        return MongoJSONResponse({"status": "DRAFT", "story_plan_preview": plan})

    @router.post("/story-intelligence/clusters/{cluster_id}/video/create")
    def create_video(cluster_id: str):
        """Step 8: submit the StoryPlan built in step 7 to vimo-ai. Falls
        back to building it fresh if step 7 was skipped."""
        cluster = pipeline.clusters.get(cluster_id)
        if not cluster:
            raise HTTPException(404, "Cluster not found")
        existing_job = jobs.find_one({"cluster_id": cluster_id})
        plan = (existing_job or {}).get("story_plan_preview")
        if not plan:
            fact_sheet = pipeline.facts.repository.get_latest(cluster_id)
            plan = story_plan_builder.build_story_plan(db, cluster, fact_sheet)
        try:
            project_id = vimo_client.create_video_project(plan, cluster_id)
        except Exception as exc:
            raise HTTPException(502, f"Không tạo được video: {exc}")

        now = datetime.now(timezone.utc)
        jobs.update_one(
            {"cluster_id": cluster_id},
            {
                "$set": {
                    "status": "GENERATING",
                    "vimo_project_id": project_id,
                    "story_plan_preview": plan,
                    "error_message": None,
                    "youtube_url": None,
                    "upload_status": None,
                    "updated_at": now,
                },
                "$setOnInsert": {"cluster_id": cluster_id, "created_at": now},
            },
            upsert=True,
        )
        threading.Thread(target=_run_poll, args=(cluster_id, project_id), daemon=True).start()
        return MongoJSONResponse({"status": "GENERATING", "vimo_project_id": project_id})

    @router.post("/story-intelligence/clusters/{cluster_id}/video/retry")
    def retry_video(cluster_id: str):
        """Actually re-runs the failed stage (unlike resubmitting create,
        which just replays vimo-ai's cached response for the same
        Idempotency-Key and does nothing new)."""
        job = jobs.find_one({"cluster_id": cluster_id})
        if not job or job.get("status") != "VIDEO_FAILED":
            raise HTTPException(409, "No failed video job to retry")
        project_id = job.get("vimo_project_id")
        stage = job.get("current_stage")
        if not project_id or not stage:
            raise HTTPException(409, "Missing project/stage -- create the video again from scratch")
        try:
            vimo_client.retry_video_project(project_id, stage)
        except Exception as exc:
            raise HTTPException(502, f"Không thử lại được: {exc}")
        jobs.update_one(
            {"cluster_id": cluster_id},
            {"$set": {"status": "GENERATING", "error_message": None, "updated_at": datetime.now(timezone.utc)}},
        )
        threading.Thread(target=_run_poll, args=(cluster_id, project_id), daemon=True).start()
        return MongoJSONResponse({"status": "GENERATING"})

    @router.get("/story-intelligence/youtube-channels")
    def list_channels():
        try:
            return MongoJSONResponse(yb_client.list_active_channels())
        except Exception as exc:
            raise HTTPException(502, f"Không lấy được danh sách kênh YouTube: {exc}")

    @router.post("/story-intelligence/clusters/{cluster_id}/video/upload-youtube")
    def upload_youtube(cluster_id: str, body: UploadYoutubeRequest = UploadYoutubeRequest()):
        job = jobs.find_one({"cluster_id": cluster_id})
        if not job or job.get("status") not in ("VIDEO_READY", "UPLOAD_FAILED"):
            raise HTTPException(409, "Video not ready to upload")
        cluster = pipeline.clusters.get(cluster_id) or {}
        headline = (cluster.get("canonical_title") or "Untitled")[:100]
        absolute_file_path = job["video_uri"]  # vimo-ai's own output path, already absolute

        jobs.update_one(
            {"cluster_id": cluster_id},
            {"$set": {"status": "UPLOADING", "error_message": None, "updated_at": datetime.now(timezone.utc)}},
        )

        def run():
            def on_update(pub_job):
                jobs.update_one(
                    {"cluster_id": cluster_id},
                    {"$set": {"upload_status": pub_job["status"], "updated_at": datetime.now(timezone.utc)}},
                )

            try:
                job_id = yb_client.publish(
                    cluster_id,
                    job["vimo_project_id"],
                    headline,
                    absolute_file_path,
                    job.get("video_checksum"),
                    job.get("video_file_size"),
                    job.get("duration_seconds"),
                    channel_id=body.channel_id,
                )
                jobs.update_one({"cluster_id": cluster_id}, {"$set": {"yb_job_id": job_id, "updated_at": datetime.now(timezone.utc)}})
                result = yb_client.poll_publication_job(job_id, on_update)
                if result["status"] == "PUBLISHED":
                    youtube_url = (result.get("published_video") or {}).get("youtube_url")
                    jobs.update_one(
                        {"cluster_id": cluster_id},
                        {"$set": {"status": "PUBLISHED", "youtube_url": youtube_url, "updated_at": datetime.now(timezone.utc)}},
                    )
                else:
                    jobs.update_one(
                        {"cluster_id": cluster_id},
                        {"$set": {"status": "UPLOAD_FAILED", "error_message": f"status={result['status']}", "updated_at": datetime.now(timezone.utc)}},
                    )
            except Exception as exc:
                jobs.update_one(
                    {"cluster_id": cluster_id},
                    {"$set": {"status": "UPLOAD_FAILED", "error_message": str(exc), "updated_at": datetime.now(timezone.utc)}},
                )

        threading.Thread(target=run, daemon=True).start()
        return MongoJSONResponse({"status": "UPLOADING"})

    return router
