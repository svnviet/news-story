"""Client for the news-vimo-ai video API."""

import time
import uuid

from .http_service_client import HttpServiceClient
from .dto import CreateVideoProjectRequest, CreateVideoProjectResponse, VideoProjectOutput, VideoProjectStatus


class VimoClient:
    TERMINAL_STATUSES = {"COMPLETED", "FAILED", "CANCELLED", "SCRIPT_REVIEW_REQUIRED"}

    def __init__(
        self,
        base_url: str,
        *,
        http: HttpServiceClient | None = None,
        poll_interval_seconds: float = 3,
        poll_timeout_seconds: float = 20 * 60,
    ):
        self.http = http or HttpServiceClient(f"{base_url.rstrip('/')}/api")
        self.poll_interval_seconds = poll_interval_seconds
        self.poll_timeout_seconds = poll_timeout_seconds

    def create_video_project(self, request: dict, *, idempotency_key: str) -> dict:
        if not idempotency_key.strip():
            raise ValueError("idempotency_key is required")
        payload = CreateVideoProjectRequest.model_validate(request).model_dump(mode="json")
        body = self.http.request_json(
            "POST",
            "/v1/video-projects",
            json=payload,
            headers={"Idempotency-Key": idempotency_key},
        )
        return CreateVideoProjectResponse.model_validate(body).model_dump(mode="json")

    def retry_video_project(self, project_id: str, stage: str) -> None:
        self.http.request_json(
            "POST",
            f"/v1/video-projects/{project_id}/stages/{stage}/retry",
            headers={"Idempotency-Key": f"story-intelligence:retry:{project_id}:{stage}:{uuid.uuid4()}"},
        )

    def get_video_project(self, project_id: str) -> dict:
        body = self.http.request_json("GET", f"/v1/video-projects/{project_id}")
        return VideoProjectStatus.model_validate(body).model_dump(mode="json")

    def get_video_project_output(self, project_id: str) -> dict:
        body = self.http.request_json("GET", f"/v1/video-projects/{project_id}/output")
        return VideoProjectOutput.model_validate(body).model_dump(mode="json")

    def poll_video_project(self, project_id: str, on_update) -> dict:
        deadline = time.monotonic() + self.poll_timeout_seconds
        while True:
            project = self.get_video_project(project_id)
            on_update(project)
            if project["status"] in self.TERMINAL_STATUSES:
                return project
            if time.monotonic() > deadline:
                raise TimeoutError(f"video-project {project_id} did not finish within {self.poll_timeout_seconds}s")
            time.sleep(self.poll_interval_seconds)
