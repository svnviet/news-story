"""HTTP client for news-vimo-ai (server/src/video/video.controller.ts),
called with a story_intelligence cluster's StoryPlan (see story_plan.py).

Deliberately independent of sync/vimo_client.py -- story_intelligence/
CLAUDE.md forbids importing sync/ except for VietnameseKeywordExtractor,
so this duplicates the small HTTP-calling surface rather than sharing it
across the package boundary.
"""

import time
import uuid

import requests

from story_intelligence.settings import Config

config = Config()

TERMINAL_STATUSES = {"COMPLETED", "FAILED", "CANCELLED", "SCRIPT_REVIEW_REQUIRED"}
POLL_INTERVAL_SECONDS = 3
POLL_TIMEOUT_SECONDS = 20 * 60


def _vimo_api(method, path, **kwargs):
    response = requests.request(method, f"{config.VIMO_AI_URL}/api{path}", timeout=30, **kwargs)
    response.raise_for_status()
    return response.json()


def create_video_project(story_plan, cluster_id):
    """POST /v1/video-projects. Idempotency-Key is deterministic per cluster
    so re-submitting an already-submitted cluster replays the same project
    instead of starting a duplicate pipeline."""
    body = _vimo_api(
        "POST",
        "/v1/video-projects",
        json=story_plan,
        headers={"Idempotency-Key": f"story-intelligence:{cluster_id}:v1"},
    )
    return body["video_project_id"]


def retry_video_project(project_id, stage):
    """POST /v1/video-projects/{id}/stages/{stage}/retry -- actually
    re-runs a failed stage, unlike re-submitting create_video_project
    (which just replays vimo-ai's cached response for the same
    Idempotency-Key)."""
    _vimo_api(
        "POST",
        f"/v1/video-projects/{project_id}/stages/{stage}/retry",
        headers={"Idempotency-Key": f"story-intelligence:retry:{project_id}:{stage}:{uuid.uuid4()}"},
    )


def get_project(project_id):
    return _vimo_api("GET", f"/v1/video-projects/{project_id}")


def get_output(project_id):
    return _vimo_api("GET", f"/v1/video-projects/{project_id}/output")


def poll_video_project(project_id, on_update):
    """Blocks (call from a background thread) until the project reaches a
    terminal status, calling on_update(project) after every poll tick."""
    deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
    while True:
        project = get_project(project_id)
        on_update(project)
        if project["status"] in TERMINAL_STATUSES:
            return project
        if time.monotonic() > deadline:
            raise TimeoutError(f"video-project {project_id} did not finish within {POLL_TIMEOUT_SECONDS}s")
        time.sleep(POLL_INTERVAL_SECONDS)
