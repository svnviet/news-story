"""HTTP client for yb-integration (app/routers/videos.py, channels.py,
ops.py), the FastAPI service that publishes a local video file to YouTube.

Deliberately independent of sync/yb_client.py -- same story_intelligence/
CLAUDE.md sync/ import boundary as vimo_client.py in this package.
"""

import time

import requests

from story_intelligence.settings import Config

config = Config()

TERMINAL_STATUSES = {"PUBLISHED"}
FAILED_STATUSES = {"VALIDATION_FAILED", "UPLOAD_FAILED", "PROCESSING_FAILED"}
POLL_INTERVAL_SECONDS = 5
POLL_TIMEOUT_SECONDS = 20 * 60


def _yb_api(method, path, **kwargs):
    """/ops/jobs/{id}/run and /ops/jobs/{id}/check-status are yb-integration's
    HTML ops-UI routes, not JSON -- treat any non-JSON response as
    success-with-no-data instead of crashing trying to parse HTML as JSON."""
    response = requests.request(method, f"{config.YB_INTEGRATION_URL}{path}", timeout=30, **kwargs)
    response.raise_for_status()
    if not response.content or "application/json" not in response.headers.get("Content-Type", ""):
        return None
    return response.json()


def list_active_channels():
    """All active channels across all active accounts, for a channel-picker
    UI. Each item: {channel_id, title, account_id}."""
    accounts = _yb_api("GET", "/accounts")
    channels = []
    for account in accounts:
        if not account.get("is_active"):
            continue
        for channel in _yb_api("GET", f"/accounts/{account['account_id']}/channels"):
            if channel.get("is_active"):
                channels.append(
                    {"channel_id": channel["channel_id"], "title": channel.get("title") or channel["channel_id"], "account_id": account["account_id"]}
                )
    return channels


def publish(cluster_id, video_project_id, headline, absolute_file_path, checksum, file_size, duration_seconds, channel_id=None):
    """Registers the video, locks it, creates + validates + approves the
    publication job, and triggers the upload. channel_id: explicit choice
    from the UI's channel picker; falls back to the first active channel
    if not given. Returns the publication job id; use poll_publication_job
    to wait for PUBLISHED."""
    yb_project_id = f"vimo-{video_project_id}"

    _yb_api(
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
    _yb_api("POST", f"/video-projects/{yb_project_id}/lock")

    if not channel_id:
        channels = list_active_channels()
        if not channels:
            raise RuntimeError("yb-integration has no active YouTube account/channel connected yet")
        channel_id = channels[0]["channel_id"]

    job = _yb_api(
        "POST",
        "/publication-jobs",
        json={
            "video_project_id": yb_project_id,
            "channel_id": channel_id,
            "metadata": {"title": headline, "description": "", "tags": [], "category_id": "22"},
            "publish": {"mode": "IMMEDIATE", "privacy_status": "private"},
            "idempotency_key": f"story-intelligence:{cluster_id}:upload",
        },
    )
    job_id = job["id"]

    _yb_api("POST", f"/publication-jobs/{job_id}/validate")
    _yb_api("POST", f"/publication-jobs/{job_id}/approve", json={"approved_by": "story-intelligence-auto"})
    _yb_api("POST", f"/ops/jobs/{job_id}/run")

    return job_id


def get_publication_job(job_id):
    return _yb_api("GET", f"/publication-jobs/{job_id}")


def poll_publication_job(job_id, on_update):
    """Blocks (call from a background thread) until the job reaches
    PUBLISHED or a failure status, re-triggering the status-check worker
    each tick since nothing else advances UPLOADING/PROCESSING on its own."""
    deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
    while True:
        try:
            _yb_api("POST", f"/ops/jobs/{job_id}/check-status")
        except requests.HTTPError:
            pass  # not every status is eligible for a status check; ignore and re-poll
        job = get_publication_job(job_id)
        on_update(job)
        if job["status"] in TERMINAL_STATUSES or job["status"] in FAILED_STATUSES:
            return job
        if time.monotonic() > deadline:
            raise TimeoutError(f"publication-job {job_id} did not finish within {POLL_TIMEOUT_SECONDS}s")
        time.sleep(POLL_INTERVAL_SECONDS)
