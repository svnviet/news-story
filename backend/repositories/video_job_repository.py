import uuid
from datetime import datetime, timezone


class VideoJobRepository:
    """Current cluster state plus append-only story/video generation history."""

    def __init__(self, db):
        # Compatibility projection consumed by the existing dashboard/UI.
        self.collection = db.cluster_video_jobs
        self.stories = db.cluster_story_generations
        self.videos = db.cluster_video_generations

    @staticmethod
    def _now():
        return datetime.now(timezone.utc)

    def get(self, cluster_id):
        job = self.collection.find_one({"cluster_id": cluster_id})
        if job:
            job["story_generation_count"] = self.stories.count_documents(
                {"cluster_id": cluster_id}
            )
            job["script_generation_count"] = self.videos.count_documents(
                {"cluster_id": cluster_id, "script_snapshot": {"$exists": True}}
            )
            job["video_generation_count"] = self.videos.count_documents(
                {"cluster_id": cluster_id}
            )
        return job

    def history(self, cluster_id):
        return {
            "stories": list(
                self.stories.find({"cluster_id": cluster_id}).sort("created_at", -1)
            ),
            "videos": list(
                self.videos.find({"cluster_id": cluster_id}).sort("created_at", -1)
            ),
        }

    def get_video_generation(self, cluster_id, video_generation_id):
        return self.videos.find_one(
            {"cluster_id": cluster_id, "video_generation_id": video_generation_id}
        )

    def record_script(self, cluster_id, script, video_generation_id=None):
        return self._set_video(
            cluster_id, {"script_snapshot": script}, video_generation_id
        )

    def _set(self, cluster_id, changes):
        now = self._now()
        self.collection.update_one(
            {"cluster_id": cluster_id},
            {
                "$set": {**changes, "updated_at": now},
                "$setOnInsert": {"cluster_id": cluster_id, "created_at": now},
            },
            upsert=True,
        )
        return self.get(cluster_id)

    def set_draft(self, cluster_id, story_plan_preview, editorial_plan=None):
        now = self._now()
        story_generation_id = f"story_{uuid.uuid4().hex}"
        story = {
            "story_generation_id": story_generation_id,
            "cluster_id": cluster_id,
            "status": "READY_FOR_REVIEW",
            "editorial_plan_id": (editorial_plan or {}).get("script_plan_id"),
            "fact_sheet_id": (editorial_plan or {}).get("fact_sheet_id"),
            "fact_sheet_revision": (editorial_plan or {}).get("fact_sheet_revision"),
            "editorial_plan_snapshot": editorial_plan,
            "story_plan_snapshot": story_plan_preview,
            "created_at": now,
            "updated_at": now,
        }
        self.stories.insert_one(story)
        return self._set(
            cluster_id,
            {
                "status": "DRAFT",
                "story_generation_id": story_generation_id,
                "story_generated_at": now,
                "story_plan_preview": story_plan_preview,
                # Surfaced at the top level (not just inside editorial_plan_
                # snapshot, which this response never includes) so the
                # editor's template dropdown can default to whichever
                # template this cluster's existing draft already used.
                "template_id": (editorial_plan or {}).get("template_id"),
            },
        )

    def set_generating(self, cluster_id, project_id, story_plan_preview):
        now = self._now()
        current = self.collection.find_one({"cluster_id": cluster_id}) or {}
        story_generation_id = current.get("story_generation_id")
        if not story_generation_id:
            # Compatibility for callers that skipped preview.
            self.set_draft(cluster_id, story_plan_preview)
            current = self.collection.find_one({"cluster_id": cluster_id}) or {}
            story_generation_id = current.get("story_generation_id")
        video_generation_id = f"video_{uuid.uuid4().hex}"
        self.videos.insert_one(
            {
                "video_generation_id": video_generation_id,
                "cluster_id": cluster_id,
                "story_generation_id": story_generation_id,
                "vimo_project_id": project_id,
                "status": "GENERATING",
                "story_plan_snapshot": story_plan_preview,
                "status_history": [{"status": "GENERATING", "at": now}],
                "created_at": now,
                "submitted_at": now,
                "updated_at": now,
            }
        )
        self.stories.update_one(
            {"story_generation_id": story_generation_id},
            {
                "$set": {"status": "SUBMITTED", "updated_at": now},
                "$addToSet": {"video_generation_ids": video_generation_id},
            },
        )
        job = self._set(
            cluster_id,
            {
                "status": "GENERATING",
                "video_generation_id": video_generation_id,
                "video_started_at": now,
                "vimo_project_id": project_id,
                "story_plan_preview": story_plan_preview,
                "error_message": None,
                "youtube_url": None,
                "upload_status": None,
            },
        )
        return job

    def _set_video(self, cluster_id, changes, video_generation_id=None, status=None):
        now = self._now()
        current = self.collection.find_one({"cluster_id": cluster_id}) or {}
        generation_id = video_generation_id or current.get("video_generation_id")
        if generation_id:
            update = {"$set": {**changes, "updated_at": now}}
            if status:
                update["$set"]["status"] = status
                update["$push"] = {"status_history": {"status": status, "at": now}}
            self.videos.update_one({"video_generation_id": generation_id}, update)
        # A late poll from an older attempt must not overwrite the current UI.
        if video_generation_id and current.get("video_generation_id") not in (
            None,
            video_generation_id,
        ):
            return self.get(cluster_id)
        return self._set(
            cluster_id, {**changes, **({"status": status} if status else {})}
        )

    def record_poll_progress(self, cluster_id, project, video_generation_id=None):
        return self._set_video(
            cluster_id,
            {
                "pipeline_status": project["status"],
                "current_stage": project.get("current_stage"),
                "stage_runs": project.get("stage_runs", []),
            },
            video_generation_id,
        )

    def mark_video_ready(self, cluster_id, output, video_generation_id=None):
        now = self._now()
        return self._set_video(
            cluster_id,
            {
                "video_uri": output["videoUri"],
                "video_checksum": output["contentHash"],
                "video_file_size": output["fileSize"],
                "duration_seconds": output["durationMs"] / 1000,
                "completed_at": now,
            },
            video_generation_id,
            "VIDEO_READY",
        )

    def mark_script_ready(self, cluster_id, video_generation_id=None):
        return self._set_video(
            cluster_id,
            {"error_message": None, "script_ready_at": self._now()},
            video_generation_id,
            "SCRIPT_READY",
        )

    def record_rendered_image_mapping(self, cluster_id, mapping_signature, video_generation_id=None):
        """Remembers which scene->image mapping the last successful
        render-assemble call actually submitted, so a later call with an
        unchanged mapping can be recognized as a no-op instead of paying for
        another render (see VideoPublishService.render_assemble_from_saved_image_selections)."""
        return self._set_video(
            cluster_id,
            {"rendered_image_mapping_signature": mapping_signature},
            video_generation_id,
        )

    def mark_video_failed(self, cluster_id, error_message, video_generation_id=None):
        return self._set_video(
            cluster_id,
            {"error_message": error_message, "failed_at": self._now()},
            video_generation_id,
            "VIDEO_FAILED",
        )

    def mark_retrying(self, cluster_id):
        return self._set_video(cluster_id, {"error_message": None}, status="GENERATING")

    def mark_uploading(self, cluster_id):
        return self._set_video(cluster_id, {"error_message": None}, status="UPLOADING")

    def record_upload_progress(self, cluster_id, status):
        return self._set_video(cluster_id, {"upload_status": status})

    def link_upload_job(self, cluster_id, yb_job_id):
        return self._set_video(cluster_id, {"yb_job_id": yb_job_id})

    def mark_published(self, cluster_id, youtube_url):
        return self._set_video(
            cluster_id,
            {"youtube_url": youtube_url, "published_at": self._now()},
            status="PUBLISHED",
        )

    def mark_upload_failed(self, cluster_id, error_message):
        return self._set_video(
            cluster_id, {"error_message": error_message}, status="UPLOAD_FAILED"
        )

    def ensure_indexes(self):
        self.collection.create_index("cluster_id", unique=True)
        self.stories.create_index("story_generation_id", unique=True)
        self.stories.create_index([("cluster_id", 1), ("created_at", -1)])
        self.videos.create_index("video_generation_id", unique=True)
        self.videos.create_index("vimo_project_id", unique=True)
        self.videos.create_index([("cluster_id", 1), ("created_at", -1)])
        self.videos.create_index([("story_generation_id", 1), ("created_at", -1)])
