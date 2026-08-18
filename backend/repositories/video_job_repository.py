from datetime import datetime, timezone


class VideoJobRepository:
    """cluster -> vimo-ai video generation -> YouTube upload state machine
    (DRAFT -> GENERATING -> VIDEO_READY/VIDEO_FAILED -> UPLOADING ->
    PUBLISHED/UPLOAD_FAILED), one document per cluster_id."""

    def __init__(self, db):
        self.collection = db.cluster_video_jobs

    def get(self, cluster_id):
        return self.collection.find_one({"cluster_id": cluster_id})

    def _set(self, cluster_id, changes):
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"cluster_id": cluster_id},
            {"$set": {**changes, "updated_at": now}, "$setOnInsert": {"cluster_id": cluster_id, "created_at": now}},
            upsert=True,
        )
        return self.get(cluster_id)

    def set_draft(self, cluster_id, story_plan_preview):
        return self._set(cluster_id, {"status": "DRAFT", "story_plan_preview": story_plan_preview})

    def set_generating(self, cluster_id, project_id, story_plan_preview):
        return self._set(
            cluster_id,
            {
                "status": "GENERATING",
                "vimo_project_id": project_id,
                "story_plan_preview": story_plan_preview,
                "error_message": None,
                "youtube_url": None,
                "upload_status": None,
            },
        )

    def record_poll_progress(self, cluster_id, project):
        return self._set(
            cluster_id,
            {
                "pipeline_status": project["status"],
                "current_stage": project.get("current_stage"),
                "stage_runs": project.get("stage_runs", []),
            },
        )

    def mark_video_ready(self, cluster_id, output):
        return self._set(
            cluster_id,
            {
                "status": "VIDEO_READY",
                "video_uri": output["videoUri"],
                "video_checksum": output["contentHash"],
                "video_file_size": output["fileSize"],
                "duration_seconds": output["durationMs"] / 1000,
            },
        )

    def mark_script_ready(self, cluster_id):
        return self._set(cluster_id, {"status": "SCRIPT_READY", "error_message": None})

    def mark_video_failed(self, cluster_id, error_message):
        return self._set(cluster_id, {"status": "VIDEO_FAILED", "error_message": error_message})

    def mark_retrying(self, cluster_id):
        return self._set(cluster_id, {"status": "GENERATING", "error_message": None})

    def mark_uploading(self, cluster_id):
        return self._set(cluster_id, {"status": "UPLOADING", "error_message": None})

    def record_upload_progress(self, cluster_id, status):
        return self._set(cluster_id, {"upload_status": status})

    def link_upload_job(self, cluster_id, yb_job_id):
        return self._set(cluster_id, {"yb_job_id": yb_job_id})

    def mark_published(self, cluster_id, youtube_url):
        return self._set(cluster_id, {"status": "PUBLISHED", "youtube_url": youtube_url})

    def mark_upload_failed(self, cluster_id, error_message):
        return self._set(cluster_id, {"status": "UPLOAD_FAILED", "error_message": error_message})

    def ensure_indexes(self):
        self.collection.create_index("cluster_id", unique=True)
