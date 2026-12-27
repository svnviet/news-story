"""Facebook Reels through yb-integration, which owns the Page connection.

Flow: register video project -> lock -> publication job -> validate ->
approve -> run. Every id is derived from the video generation, so a repeated
call gets the same job back instead of posting a second Reel.
"""

import requests

from .http_service_client import HttpServiceClient

PUBLISHED = "PUBLISHED"
FAILED_STATUSES = {"VALIDATION_FAILED", "UPLOAD_FAILED", "PROCESSING_FAILED", "CANCELLED"}
VALIDATED_STATUSES = {"READY", "SCHEDULED", "UPLOADING", "PROCESSING", PUBLISHED}


class FacebookReelClient:
    def __init__(self, base_url: str, *, http: HttpServiceClient | None = None):
        self.http = http or HttpServiceClient(base_url, timeout_seconds=100)

    def create_job(self, *, cluster_id, video_key, title, description, file_url, channel_id) -> int:
        project_id = f"fb-{video_key}"
        try:
            self.http.request_optional_json(
                "POST", "/video-projects",
                json={"project_id": project_id, "title": title, "file_url": file_url},
            )
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code != 409:
                raise
        self.http.request_optional_json("POST", f"/video-projects/{project_id}/lock")
        job = self.http.request_json(
            "POST", "/publication-jobs",
            json={
                "video_project_id": project_id,
                "channel_id": channel_id,
                "idempotency_key": f"story-intelligence:{cluster_id}:upload-facebook:{project_id}",
                "metadata": {
                    "title": title,
                    "description": description,
                    "context": {"source_system": "news-story", "source_ref": cluster_id},
                },
                "publish": {"mode": "IMMEDIATE"},
            },
        )
        return job["id"]

    def get_job(self, job_id) -> dict:
        return self.http.request_json("GET", f"/publication-jobs/{job_id}")

    def submit(self, job_id) -> None:
        """Validate, approve and start a job. A job that is already past
        validation (same idempotency key) is left as it is."""
        job = self.get_job(job_id)
        if job["status"] in FAILED_STATUSES:
            raise RuntimeError(
                f"yb-integration job {job_id} is {job['status']}; retry it there"
            )
        if job["status"] not in VALIDATED_STATUSES:
            validated = self.http.request_json("POST", f"/publication-jobs/{job_id}/validate")
            result = validated.get("validation_result") or {}
            if not result.get("passed"):
                errors = "; ".join(result.get("errors") or []) or "unknown reason"
                raise RuntimeError(f"yb-integration validation failed for job {job_id}: {errors}")
        try:
            self.http.request_optional_json(
                "POST", f"/publication-jobs/{job_id}/approve",
                json={"approved_by": "story-intelligence"},
            )
        except requests.HTTPError:
            pass  # already approved, or Facebook jobs need no approval
        self.nudge(job_id)

    def nudge(self, job_id) -> None:
        """Runs the next due job in yb-integration's queue (not necessarily this one)."""
        try:
            self.http.request_optional_json("POST", f"/ops/jobs/{job_id}/run")
        except requests.RequestException:
            pass  # the poller nudges again

    def check_status(self, job_id) -> None:
        try:
            self.http.request_optional_json("POST", f"/ops/jobs/{job_id}/check-status")
        except requests.RequestException:
            pass
