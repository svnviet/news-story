"""Client for the news-vimo-ai video API."""

import time

from .dto import (
    ApproveScriptResponse,
    CancelVideoProjectResponse,
    CompositionOutput,
    CompositionStatus,
    CreateCompositionRequest,
    CreateCompositionResponse,
    CreateVideoProjectRequest,
    CreateVideoProjectResponse,
    EditScriptRequest,
    EditScriptResponse,
    ImageSearchRequest,
    ImageSearchResponse,
    PipelineStage,
    RenderAssembleRequest,
    RenderAssembleResponse,
    RetryStageResponse,
    StoryPlan,
    StoryPlanEstimateResponse,
    StructuredScript,
    VideoProjectOutput,
    VideoProjectStatus,
)
from .http_service_client import HttpServiceClient


class VimoClient:
    TERMINAL_STATUSES = {"COMPLETED", "FAILED", "CANCELLED", "SCRIPT_REVIEW_REQUIRED"}
    # Since vimo-ai's 71e367a, IMAGE_ACQUISITION runs before the approval
    # gate too (previously only script generation did), so a project now
    # reaches MEDIA_READY -- not just SCRIPT_READY -- while still awaiting
    # approval (script_approved stays false either way). Image acquisition
    # finishes in seconds, so by the time anything here polls again the
    # status has almost always already moved past SCRIPT_READY -- callers
    # that only checked for SCRIPT_READY missed the window entirely and got
    # stuck forever (auto-publish) or timed out after poll_timeout_seconds
    # (manual upload, via poll_video_project below). Treat both the same.
    AWAITING_APPROVAL_STATUSES = {"SCRIPT_READY", "MEDIA_READY"}
    # ScriptPlanner.build() calls get_tts_settings() on every script plan
    # (see _effective_words_per_second), but the TTS provider/voice/speed
    # changes rarely -- cache in-process for about a day rather than hitting
    # the network on every plan.
    TTS_SETTINGS_CACHE_SECONDS = 24 * 60 * 60

    def __init__(
        self,
        base_url: str,
        *,
        http: HttpServiceClient | None = None,
        poll_interval_seconds: float = 3,
        poll_timeout_seconds: float = 20 * 60,
    ):
        import os

        api_key = os.environ.get("ORCHESTRATOR_SERVICE_API_KEY", "").strip()
        self.http = http or HttpServiceClient(
            f"{base_url.rstrip('/')}/api",
            headers={"X-API-Key": api_key} if api_key else None,
        )
        self.poll_interval_seconds = poll_interval_seconds
        self.poll_timeout_seconds = poll_timeout_seconds
        self._tts_settings_cache = None
        self._tts_settings_cached_at = 0.0

    def get_tts_settings(self) -> dict:
        """Provider/voice/speaking_rate vimo-ai's TTS is currently
        configured with (GET /v1/media/tts-settings) -- cached in-process,
        see TTS_SETTINGS_CACHE_SECONDS."""
        now = time.monotonic()
        if (
            self._tts_settings_cache is None
            or now - self._tts_settings_cached_at > self.TTS_SETTINGS_CACHE_SECONDS
        ):
            self._tts_settings_cache = self.http.request_json(
                "GET", "/v1/media/tts-settings"
            )
            self._tts_settings_cached_at = now
        return self._tts_settings_cache

    def estimate_narration_seconds(self, words: int) -> dict | None:
        """vimo-ai's own duration estimate for a given word count (GET
        /v1/media/tts-settings?words=N -- "150 wpm x speaking_rate", per
        vimo-ai's own docs). Not cached: varies per word count, and callers
        needing per-script accuracy should use this directly rather than
        ScriptPlanner's cached, locally-computed estimate."""
        return self.http.request_optional_json(
            "GET", "/v1/media/tts-settings", params={"words": words}
        )

    def estimate_story_plan(self, story_plan: dict) -> dict:
        """POST /v1/story-plans/estimate -- stateless feasibility check, no
        LLM/TTS call, no VideoProject created, no cost (see
        docs/vimo-ai-integration-notes.md). Body is the same StoryPlan
        shape sent to create_video_project; a feasible=False response
        previews the exact duration-match check vimo-ai's own
        SCRIPT_GENERATION/validateScript() would otherwise fail on later,
        so a caller can reject before paying for a real generation
        attempt. Does NOT look at narrative_template -- a template only
        reorganizes presentation, it can't manufacture missing evidence."""
        payload = StoryPlan.model_validate(story_plan).model_dump(
            mode="json", exclude_none=True
        )
        body = self.http.request_json(
            "POST", "/v1/story-plans/estimate", json=payload
        )
        return StoryPlanEstimateResponse.model_validate(body).model_dump(mode="json")

    def get_outline_feedback(self, project_id: str) -> dict | None:
        """What the script service did with our narrative_template. None when it has nothing."""
        return self.http.request_optional_json(
            "GET", f"/v1/video-projects/{project_id}/outline-feedback"
        )

    def create_video_project(self, request: dict, *, idempotency_key: str) -> dict:
        if not idempotency_key.strip():
            raise ValueError("idempotency_key is required")
        payload = CreateVideoProjectRequest.model_validate(request).model_dump(
            mode="json", exclude_none=True
        )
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

    def retry_video_project(
        self, project_id: str, stage: PipelineStage, *, idempotency_key: str
    ) -> dict:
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

    def stream_video(
        self,
        project_id: str,
        *,
        range_header: str | None = None,
        download: bool = False,
    ):
        headers = {"Range": range_header} if range_header else {}
        suffix = "?download=1" if download else ""
        return self.http.request(
            "GET",
            f"/v1/video-projects/{project_id}/video{suffix}",
            headers=headers,
            stream=True,
            timeout=60,
        )

    def get_script(self, project_id: str) -> dict | None:
        body = self.http.request_optional_json(
            "GET", f"/v1/video-projects/{project_id}/script"
        )
        return (
            StructuredScript.model_validate(body).model_dump(mode="json")
            if body is not None
            else None
        )

    def edit_script(
        self, project_id: str, request: dict, *, idempotency_key: str
    ) -> dict:
        """PATCH /v1/video-projects/:id/script -- change the title, scene text
        or animation blocks by hand; no LLM call, scene images are kept.
        ``request["script_version"]`` is the one get_script returned. Only
        works before approval, at SCRIPT_READY or MEDIA_READY."""
        # exclude_unset, not exclude_none: an animation block must carry
        # cue_phrases even when it is null.
        payload = EditScriptRequest.model_validate(request).model_dump(
            mode="json", exclude_unset=True
        )
        body = self.http.request_json(
            "PATCH",
            f"/v1/video-projects/{project_id}/script",
            json=payload,
            headers=self._idempotency_headers(idempotency_key),
        )
        return EditScriptResponse.model_validate(body).model_dump(mode="json")

    def search_scene_images(self, scenes: list[dict]) -> dict:
        """POST /v1/media/image-search -- every candidate image the
        provider found per scene (IMAGE_ACQUISITION only ever keeps the
        first automatically) for a human to pick from in the "Tạo video
        chi tiết" manual review page. Search-only: doesn't acquire/store
        anything, safe to call repeatedly. Not scoped to a project_id --
        vimo-ai's endpoint takes scene queries directly, independent of
        any video project."""
        payload = ImageSearchRequest.model_validate({"scenes": scenes}).model_dump(
            mode="json"
        )
        body = self.http.request_json(
            "POST", "/v1/media/image-search", json=payload
        )
        return ImageSearchResponse.model_validate(body).model_dump(mode="json")

    def get_media_plan(self, project_id: str) -> dict | None:
        return self.http.request_optional_json(
            "GET", f"/v1/video-projects/{project_id}/media-plan"
        )

    def get_audio(self, project_id: str) -> dict | None:
        return self.http.request_optional_json(
            "GET", f"/v1/video-projects/{project_id}/audio"
        )

    def get_timeline(self, project_id: str) -> dict | None:
        return self.http.request_optional_json(
            "GET", f"/v1/video-projects/{project_id}/timeline"
        )

    def approve_script(self, project_id: str, *, idempotency_key: str) -> dict:
        body = self.http.request_json(
            "POST",
            f"/v1/video-projects/{project_id}/approve-script",
            headers=self._idempotency_headers(idempotency_key),
        )
        return ApproveScriptResponse.model_validate(body).model_dump(mode="json")

    def render_assemble(
        self, project_id: str, request: dict, *, idempotency_key: str
    ) -> dict:
        """Start Vimo's media/render pipeline from editor-approved scene images.

        This is a DTO-validated integration boundary for the planned Vimo AI
        endpoint. Its request is intentionally project-scoped: script scene
        IDs and their chosen URLs come from ``video_script_image_mappings``,
        never from an unrelated regenerated script.
        """
        payload = RenderAssembleRequest.model_validate(request).model_dump(
            mode="json", exclude_none=True
        )
        body = self.http.request_json(
            "POST",
            f"/v1/video-projects/{project_id}/render-assemble",
            json=payload,
            headers=self._idempotency_headers(idempotency_key),
        )
        return RenderAssembleResponse.model_validate(body).model_dump(mode="json")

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
            if (
                project["status"] in self.AWAITING_APPROVAL_STATUSES
                and not project["script_approved"]
            ):
                return project
            if time.monotonic() > deadline:
                raise TimeoutError(
                    f"video-project {project_id} did not finish within {self.poll_timeout_seconds}s"
                )
            time.sleep(self.poll_interval_seconds)

    # --- compositions: a new video built by vimo-ai from the scripts and TTS
    # audio of existing video projects (docs/vimo-recap-composition-api-spec.md).

    def create_composition(self, request: dict, *, idempotency_key: str) -> dict:
        payload = CreateCompositionRequest.model_validate(request).model_dump(
            mode="json", exclude_none=True
        )
        body = self.http.request_json(
            "POST",
            "/v1/compositions",
            json=payload,
            headers=self._idempotency_headers(idempotency_key),
        )
        return CreateCompositionResponse.model_validate(body).model_dump(mode="json")

    def get_composition(self, composition_id: str) -> dict:
        body = self.http.request_json("GET", f"/v1/compositions/{composition_id}")
        return CompositionStatus.model_validate(body).model_dump(mode="json")

    def get_composition_output(self, composition_id: str) -> dict | None:
        body = self.http.request_optional_json(
            "GET", f"/v1/compositions/{composition_id}/output"
        )
        return (
            CompositionOutput.model_validate(body).model_dump(mode="json")
            if body is not None
            else None
        )

    def cancel_composition(self, composition_id: str, *, idempotency_key: str) -> dict:
        body = self.http.request_json(
            "POST",
            f"/v1/compositions/{composition_id}/cancel",
            headers=self._idempotency_headers(idempotency_key),
        )
        return CompositionStatus.model_validate(body).model_dump(mode="json")

    def stream_composition_video(
        self,
        composition_id: str,
        *,
        range_header: str | None = None,
        download: bool = False,
    ):
        headers = {"Range": range_header} if range_header else {}
        suffix = "?download=1" if download else ""
        return self.http.request(
            "GET",
            f"/v1/compositions/{composition_id}/video{suffix}",
            headers=headers,
            stream=True,
            timeout=60,
        )
