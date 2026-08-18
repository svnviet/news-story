"""Client for yb-integration's YouTube publication API."""

import time

import requests

from .http_service_client import HttpServiceClient


class YouTubeIntegrationClient:
    TERMINAL_STATUSES = {"PUBLISHED"}
    FAILED_STATUSES = {"VALIDATION_FAILED", "UPLOAD_FAILED", "PROCESSING_FAILED"}

    def __init__(
        self,
        base_url: str,
        *,
        http: HttpServiceClient | None = None,
        poll_interval_seconds: float = 5,
        poll_timeout_seconds: float = 20 * 60,
    ):
        self.http = http or HttpServiceClient(base_url)
        self.poll_interval_seconds = poll_interval_seconds
        self.poll_timeout_seconds = poll_timeout_seconds

    def list_active_channels(self) -> list[dict]:
        accounts = self.http.request_json("GET", "/accounts")
        channels = []
        for account in accounts:
            if not account.get("is_active"):
                continue
            for channel in self.http.request_json("GET", f"/accounts/{account['account_id']}/channels"):
                if channel.get("is_active"):
                    channels.append(
                        {
                            "channel_id": channel["channel_id"],
                            "title": channel.get("title") or channel["channel_id"],
                            "account_id": account["account_id"],
                        }
                    )
        return channels

    def publish(
        self,
        cluster_id,
        video_project_id,
        headline,
        absolute_file_path,
        checksum,
        file_size,
        duration_seconds,
        channel_id=None,
        description="",
        tags=None,
    ) -> str:
        yb_project_id = f"vimo-{video_project_id}"
        self.http.request_optional_json(
            "POST",
            "/video-projects",
            json={
                "project_id": yb_project_id,
                "title": headline,
                "file_path": absolute_file_path,
                "file_checksum": checksum,
                "file_size": file_size,
                "duration_seconds": duration_seconds,
            },
        )
        self.http.request_optional_json("POST", f"/video-projects/{yb_project_id}/lock")

        if not channel_id:
            channels = self.list_active_channels()
            if not channels:
                raise RuntimeError("yb-integration has no active YouTube account/channel connected yet")
            channel_id = channels[0]["channel_id"]

        job = self.http.request_json(
            "POST",
            "/publication-jobs",
            json={
                "video_project_id": yb_project_id,
                "channel_id": channel_id,
                "metadata": {"title": headline, "description": description, "tags": tags or [], "category_id": "22"},
                "publish": {"mode": "IMMEDIATE", "privacy_status": "public"},
                "idempotency_key": f"story-intelligence:{cluster_id}:upload",
            },
        )
        job_id = job["id"]
        self.http.request_optional_json("POST", f"/publication-jobs/{job_id}/validate")
        self.http.request_optional_json(
            "POST", f"/publication-jobs/{job_id}/approve", json={"approved_by": "story-intelligence-auto"}
        )
        self.http.request_optional_json("POST", f"/ops/jobs/{job_id}/run")
        return job_id

    def get_publication_job(self, job_id: str) -> dict:
        return self.http.request_json("GET", f"/publication-jobs/{job_id}")

    def poll_publication_job(self, job_id: str, on_update) -> dict:
        deadline = time.monotonic() + self.poll_timeout_seconds
        while True:
            try:
                self.http.request_optional_json("POST", f"/ops/jobs/{job_id}/check-status")
            except requests.HTTPError:
                pass
            job = self.get_publication_job(job_id)
            on_update(job)
            if job["status"] in self.TERMINAL_STATUSES or job["status"] in self.FAILED_STATUSES:
                return job
            if time.monotonic() > deadline:
                raise TimeoutError(f"publication-job {job_id} did not finish within {self.poll_timeout_seconds}s")
            time.sleep(self.poll_interval_seconds)
