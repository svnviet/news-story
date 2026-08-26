"""Client for the news-vimo-ai video API."""

import time

from .http_service_client import HttpServiceClient
from .dto import (
    ApproveScriptResponse,
    CancelVideoProjectResponse,
    CreateVideoProjectRequest,
    CreateVideoProjectResponse,
    PipelineStage,
    RetryStageResponse,
    StructuredScript,
    VideoProjectOutput,
    VideoProjectStatus,
)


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
        payload = CreateVideoProjectRequest.model_validate(request).model_dump(mode="json", exclude_none=True)
        body = self.http.request_json(
            "POST",
            "/v1/video-projects",
            json=payload,
            headers={"Idempotency-Key": idempotency_key},
        )
        return CreateVideoProjectResponse.model_validate(body).model_dump(mode="json")

    @staticmethod
    def _idempotency_headers(idempotency_key: str) -> dict[str, str]:
        if not idempotency_key.strip():
            raise ValueError("idempotency_key is required")
        return {"Idempotency-Key": idempotency_key}

    def retry_video_project(self, project_id: str, stage: PipelineStage, *, idempotency_key: str) -> dict:
        body = self.http.request_json(
            "POST",
            f"/v1/video-projects/{project_id}/stages/{stage}/retry",
            headers=self._idempotency_headers(idempotency_key),
        )
        return RetryStageResponse.model_validate(body).model_dump(mode="json")

    def get_video_project(self, project_id: str) -> dict:
        body = self.http.request_json("GET", f"/v1/video-projects/{project_id}")
        return VideoProjectStatus.model_validate(body).model_dump(mode="json")

    def get_video_project_output(self, project_id: str) -> dict:
        body = self.http.request_json("GET", f"/v1/video-projects/{project_id}/output")
        return VideoProjectOutput.model_validate(body).model_dump(mode="json")

    def stream_video(self, project_id: str, *, range_header: str | None = None, download: bool = False):
        headers = {"Range": range_header} if range_header else {}
        suffix = "?download=1" if download else ""
        return self.http.request(
            "GET", f"/v1/video-projects/{project_id}/video{suffix}", headers=headers, stream=True, timeout=60
        )

    def get_script(self, project_id: str) -> dict | None:
        body = self.http.request_optional_json("GET", f"/v1/video-projects/{project_id}/script")
        return StructuredScript.model_validate(body).model_dump(mode="json") if body is not None else None

    def get_media_plan(self, project_id: str) -> dict | None:
        return self.http.request_optional_json("GET", f"/v1/video-projects/{project_id}/media-plan")

    def get_audio(self, project_id: str) -> dict | None:
        return self.http.request_optional_json("GET", f"/v1/video-projects/{project_id}/audio")

    def get_timeline(self, project_id: str) -> dict | None:
        return self.http.request_optional_json("GET", f"/v1/video-projects/{project_id}/timeline")

    def approve_script(self, project_id: str, *, idempotency_key: str) -> dict:
        body = self.http.request_json(
            "POST",
            f"/v1/video-projects/{project_id}/approve-script",
            headers=self._idempotency_headers(idempotency_key),
        )
        return ApproveScriptResponse.model_validate(body).model_dump(mode="json")

    def cancel_video_project(self, project_id: str, *, idempotency_key: str) -> dict:
        body = self.http.request_json(
            "POST",
            f"/v1/video-projects/{project_id}/cancel",
            headers=self._idempotency_headers(idempotency_key),
        )
        return CancelVideoProjectResponse.model_validate(body).model_dump(mode="json")

    def poll_video_project(self, project_id: str, on_update) -> dict:
        deadline = time.monotonic() + self.poll_timeout_seconds
        while True:
            project = self.get_video_project(project_id)
            on_update(project)
            if project["status"] in self.TERMINAL_STATUSES:
                return project
            if project["status"] == "SCRIPT_READY" and not project["script_approved"]:
                return project
            if time.monotonic() > deadline:
                raise TimeoutError(f"video-project {project_id} did not finish within {self.poll_timeout_seconds}s")
            time.sleep(self.poll_interval_seconds)
