"""Client for yb-integration's YouTube publication API."""

import time
import uuid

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
        # 100s: publication-job creation can take longer than the default 30s.
        self.http = http or HttpServiceClient(base_url, timeout_seconds=100)
        self.poll_interval_seconds = poll_interval_seconds
        self.poll_timeout_seconds = poll_timeout_seconds

    def list_active_channels(self, platform: str = "youtube") -> list[dict]:
        accounts = self.http.request_json("GET", "/accounts")
        channels = []
        for account in accounts:
            if not account.get("is_active"):
                continue
            for channel in self.http.request_json(
                "GET", f"/accounts/{account['account_id']}/channels"
            ):
                # Facebook Pages share this API but take different metadata
                # (see services/facebook_publish_service.py).
                if channel.get("is_active") and channel.get("platform", "youtube") == platform:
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
        file_url,
        checksum,
        file_size,
        duration_seconds,
        channel_id=None,
        description="",
        tags=None,
        thumbnail_url=None,
        category_id="22",
        language=None,
        made_for_kids=None,
    ) -> str:
        """file_url must be an http(s) URL yb-integration can fetch the
        render from -- since it moved off this host's shared artifact
        volume, it can no longer read a local vimo-ai path directly (see
        story-api's own /story-intelligence/clusters/{id}/video/file
        route, which is what callers should point this at)."""
        # yb-integration has no update/delete route for an existing
        # video-project, and a project id is permanent once created -- so a
        # deterministic id colliding with an earlier *failed* attempt (e.g.
        # one created before this client sent file_url) would 409 forever on
        # every retry. Reusing the deterministic id is still preferred (no
        # junk projects on a clean first attempt); only fall back to a fresh
        # suffixed id if creation actually conflicts.
        yb_project_id = f"vimo-{video_project_id}"
        payload = {
            "title": headline,
            "file_url": file_url,
            "file_checksum": checksum,
            "file_size": file_size,
            "duration_seconds": duration_seconds,
        }
        # yb-integration's VideoProjectIn schema declares thumbnail_url as
        # its own optional attribute (confirmed live at yt.vimob.sbs/api/docs-json,
        # 2026-09-19), separate from file_url -- omit entirely rather than
        # send null when no thumbnail was produced for this video.
        if thumbnail_url:
            payload["thumbnail_url"] = thumbnail_url
        try:
            self.http.request_optional_json(
                "POST", "/video-projects", json={"project_id": yb_project_id, **payload}
            )
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code != 409:
                raise
            yb_project_id = f"vimo-{video_project_id}-retry-{uuid.uuid4().hex[:8]}"
            self.http.request_optional_json(
                "POST", "/video-projects", json={"project_id": yb_project_id, **payload}
            )
        self.http.request_optional_json("POST", f"/video-projects/{yb_project_id}/lock")

        if not channel_id:
            channels = self.list_active_channels()
            if not channels:
                raise RuntimeError(
                    "yb-integration has no active YouTube account/channel connected yet"
                )
            channel_id = channels[0]["channel_id"]

        metadata = {
            "title": headline,
            "description": description,
            "tags": tags or [],
            "category_id": category_id,
        }
        # Omitted (not null) when unknown, so yb-integration keeps its default.
        if language:
            metadata["default_language"] = language
        if made_for_kids is not None:
            metadata["made_for_kids"] = made_for_kids
        job = self.http.request_json(
            "POST",
            "/publication-jobs",
            json={
                "video_project_id": yb_project_id,
                "channel_id": channel_id,
                "metadata": metadata,
                "publish": {"mode": "IMMEDIATE", "privacy_status": "public"},
                # Tied to yb_project_id, not just cluster_id: yb-integration
                # returns the *existing* job for a reused idempotency key
                # rather than erroring, so a stable cluster-only key would
                # silently hand back an old job still pointed at a stuck
                # video-project after the retry-with-a-fresh-id path above
                # kicks in, defeating the point of minting a new project.
                "idempotency_key": f"story-intelligence:{cluster_id}:upload:{yb_project_id}",
            },
        )
        job_id = job["id"]
        # /validate returns 200 with validation_result.passed=false on a
        # failed check (not an HTTP error status) -- must inspect the body,
        # not just call it and move on, or a failed job silently proceeds
        # to /approve and dies there with a confusing 422 instead of the
        # real reason.
        validated = self.http.request_json(
            "POST", f"/publication-jobs/{job_id}/validate"
        )
        validation_result = validated.get("validation_result") or {}
        if not validation_result.get("passed"):
            errors = (
                "; ".join(validation_result.get("errors") or []) or "unknown reason"
            )
            raise RuntimeError(
                f"yb-integration validation failed for job {job_id}: {errors}"
            )
        self.http.request_optional_json(
            "POST",
            f"/publication-jobs/{job_id}/approve",
            json={"approved_by": "story-intelligence-auto"},
        )
        # The job is fully created/validated/approved on yb-integration's
        # side by this point -- /ops/jobs/{id}/run is only a "poke the
        # upload worker" nudge (see nudge_upload_worker's docstring), not
        # the point of no return. A timeout/network error on just this call
        # used to propagate out of publish() and make the caller treat the
        # *whole* publish as failed -- which reverted the auto-publish slot
        # to "ready" and let the next tick retry from scratch, creating a
        # second, genuinely new video-project + job for the same video
        # (worker.py's 409-retry-with-a-fresh-id path exists for a stale
        # *failed* attempt, not one that's actually still alive). Observed
        # in production: at least 4 duplicate real YouTube uploads of the
        # same video between 2026-09-20 and 2026-10-03, always ~5 minutes
        # apart (one auto-publish tick).
        #
        # Don't just assume success and swallow it, though -- actively
        # re-check the job's real status so a *genuine* failure (yb-
        # integration itself cancelled/failed the job, not just this one
        # nudge call timing out) still raises and lets the caller revert the
        # slot for a legitimate retry. Only when the status check itself is
        # also unreachable do we fall back to assuming success: the whole
        # point of this fix is to stop minting a second real upload, and
        # "assume it's fine" is the only one of the two guesses that can't
        # cause that -- a wrongly-abandoned job still gets picked up by the
        # regular upload poller (worker.py::_check_upload ->
        # nudge_upload_worker), which re-nudges every tick as a safety net.
        try:
            self.http.request_optional_json("POST", f"/ops/jobs/{job_id}/run")
        except requests.exceptions.RequestException:
            try:
                job = self.get_publication_job(job_id)
            except requests.exceptions.RequestException:
                return job_id  # can't tell either way -- see reasoning above
            if job.get("status") in self.FAILED_STATUSES or job.get("status") == "CANCELLED":
                raise RuntimeError(
                    f"yb-integration job {job_id} failed (status={job.get('status')}) "
                    "after the upload-worker nudge itself failed to confirm"
                )
        return job_id

    def get_publication_job(self, job_id: str) -> dict:
        return self.http.request_json("GET", f"/publication-jobs/{job_id}")

    def update_metadata(
        self,
        job_id: str,
        *,
        title=None,
        description=None,
        tags=None,
        category_id=None,
        requested_by="story-intelligence",
    ) -> dict | None:
        """Edits an already-published video's metadata on YouTube. Only the
        fields passed are sent -- yb-integration leaves every omitted one as
        it currently is on YouTube (including manual Studio edits), so None
        must be omitted rather than sent as null."""
        changes = {
            key: value
            for key, value in (
                ("title", title),
                ("description", description),
                ("tags", tags),
                ("category_id", category_id),
            )
            if value is not None
        }
        return self.http.request_optional_json(
            "PATCH",
            f"/publication-jobs/{job_id}/metadata",
            json={**changes, "requested_by": requested_by},
        )

    def set_thumbnail(
        self, job_id: str, thumbnail_url=None, requested_by="story-intelligence"
    ) -> dict | None:
        """(Re)sets the thumbnail of an already-published video; idempotent,
        never re-uploads the video. yb-integration fetches thumbnail_url
        itself (JPEG/PNG/GIF/BMP, max 2 MB) and falls back to its video
        project's own thumbnail_url when omitted."""
        payload = {"requested_by": requested_by}
        if thumbnail_url:
            payload["thumbnail_url"] = thumbnail_url
        return self.http.request_optional_json(
            "POST", f"/publication-jobs/{job_id}/thumbnail", json=payload
        )

    def nudge_status_check(self, job_id: str) -> None:
        """Not every status is eligible for a status check -- yb-integration
        400s on those, which is fine to ignore and re-check next call."""
        try:
            self.http.request_optional_json("POST", f"/ops/jobs/{job_id}/check-status")
        except requests.HTTPError:
            pass

    def nudge_upload_worker(self, job_id: str) -> None:
        """yb-integration's upload worker only ever runs when something
        pokes it -- publish() does this once, right after creating a job,
        but that single POST /ops/jobs/{id}/run claims whichever
        READY/SCHEDULED/UPLOAD_FAILED job is *oldest and due* (strict FIFO,
        see yb-integration's queue.claim_due_job), not necessarily the job
        that was just created. If an older job happens to be due at that
        exact moment -- including one that will keep failing forever on
        the same bad payload -- it wins the claim instead, and the job we
        actually care about is left sitting at READY with zero attempts
        and nothing left to ever give it another turn (observed in
        production 2026-09-15/16: two separate mornings where new uploads
        sat untouched for hours behind one old permanently-failing job).
        Callers should invoke this every time they poll an upload that
        hasn't started yet (status == "READY") so it keeps getting nudged
        until the queue works its way to it, instead of only ever getting
        the one shot at creation time. job_id is only used to build the
        redirect target in yb-integration's response -- /run always
        processes whatever's due next, never a specific job -- but is
        still required and passed through so a call here reads the same
        as every other job-scoped call on this client."""
        try:
            self.http.request_optional_json("POST", f"/ops/jobs/{job_id}/run")
        except requests.HTTPError:
            pass

    def poll_publication_job(self, job_id: str, on_update) -> dict:
        deadline = time.monotonic() + self.poll_timeout_seconds
        while True:
            self.nudge_status_check(job_id)
            job = self.get_publication_job(job_id)
            on_update(job)
            if (
                job["status"] in self.TERMINAL_STATUSES
                or job["status"] in self.FAILED_STATUSES
            ):
                return job
            if job["status"] == "READY":
                # Same FIFO-starvation risk nudge_upload_worker's docstring
                # describes for worker.py::_check_upload -- this blocking
                # poller (used by VideoPublishService._poll_upload, for
                # manual/retry uploads outside the auto-publish schedule) had
                # no equivalent safety net: a job that lost the strict-FIFO
                # claim to an older due job would just sit at READY with
                # zero attempts until this method's own poll_timeout_seconds
                # gave up, with nothing left to ever give it another turn.
                # Found 2026-10-21 retrying a previously-failed auto-publish
                # upload manually. Re-nudge every tick, same as the other
                # poller.
                self.nudge_upload_worker(job_id)
            if time.monotonic() > deadline:
                raise TimeoutError(
                    f"publication-job {job_id} did not finish within {self.poll_timeout_seconds}s"
                )
            time.sleep(self.poll_interval_seconds)
