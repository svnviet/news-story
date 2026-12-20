"""Uploads the finished videos of news-nlp-sports to YouTube.

news-nlp-sports renders the videos itself and lists them at ``GET /videos``
(latest COMPLETED video per content item, with the YouTube title/description/
tags/category and a ``schedule``: the window ``publish_at`` .. ``publish_expires_at``
the video may go out in). ``football_video_publications`` has one row per video,
and its unique ``video_generation_id`` (same fields as ``cluster_publications``)
is what stops a second upload.

Each run() advances every video by at most one step and returns, like
pipeline/auto_publish/worker.py -- state lives in Mongo between ticks:

1. ``uploading`` rows: ask yb-integration how the upload is going and close
   them as ``published`` or ``failed``.
2. Notify: tell the sports service about each ``published`` row
   (``PUT /videos/{id}/publication``) until it accepts, so it stops listing
   the video as due.
3. Sync (only while an enabled schedule with source "football" names the
   channel -- the same auto-publish schedule model the news uploads use,
   except its times come from the sports service instead of items):
   ``GET /videos?due=true`` (only videos inside their upload window --
   that is what keeps the back catalogue off the channel), drop the ones
   already tracked, and start at most ``max_uploads`` of the earliest due.

The page's ``next_upload_at`` (earliest publish_at still to come) is when the
next scan is due: seconds_until_next_scan() turns it into the loop's sleep,
so the service is not polled around the clock.

yb-integration fetches the file over HTTP without a token, while the sports
service wants an API key, so ``file_url`` points at story-api's own proxy
route (api/routes_football.py) instead of at the sports service.

A failed upload is not retried by itself (see the repository docstring).
"""

import contextlib
import json
import logging
from datetime import datetime, timedelta, timezone

from pipeline.football_publish.metadata import build_description, build_tags
from repositories import (
    AutoPublishScheduleRepository,
    FootballVideoPublicationRepository,
)
from services.observability import telemetry
from settings import Config

logger = logging.getLogger(__name__)

PAGE_SIZE = 200  # the sports service caps /videos at 200 per page


def obs_context(obs):
    """Runs the calls to yb-integration inside the workflow run news-nlp-sports
    already traces for this video (its ``obs`` block: workflow_id,
    workflow_name, run_id, trace_id, correlation_id), so the upload shows up
    in that run. No-op when OBS is off or the service sent no ``obs``."""
    if not obs or not telemetry.enabled:
        return contextlib.nullcontext()
    from svn_obskit import use_context

    return use_context(
        trace_id=obs.get("trace_id"),
        correlation_id=obs.get("correlation_id"),
        workflow_id=obs.get("workflow_id"),
        workflow_name=obs.get("workflow_name"),
        workflow_run_id=obs.get("run_id"),
    )



def _as_utc(value):
    """Mongo returns naive datetimes that are really UTC; astimezone() would
    read them as local time (UTC+7 here) and send a time 7h too early, which
    the sports service rejects (published_at before the video completed)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)

class PublishNowRefused(Exception):
    pass


def _parse_time(value):
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class FootballPublishWorker:
    def __init__(
        self,
        sports_client,
        youtube_client,
        db,
        *,
        public_url,
        max_uploads=1,
    ):
        self.sports = sports_client
        self.youtube = youtube_client
        self.publications = FootballVideoPublicationRepository(db)
        self.schedules = AutoPublishScheduleRepository(db)
        self.public_url = public_url.rstrip("/")
        self.max_uploads = max_uploads
        self.next_upload_at = None  # of the last scan; see seconds_until_next_scan
        self._busy = False

    def run(self, *, now=None) -> dict:
        now = now or datetime.now(timezone.utc)
        counters = {"listed": 0, "uploads_started": 0, "published": 0, "failed": 0, "errors": 0}
        self._busy = True  # until a scan succeeds and finds nothing in flight
        self._check_uploads(counters)
        self._notify_sports(counters)
        schedule = self.schedules.football_schedule()
        if not schedule:
            # No enabled football schedule: nothing new is started (uploads
            # already in flight were still closed above).
            self.next_upload_at = None
            self._busy = bool(
                counters["errors"]
                or self.publications.list_uploading()
                or self.publications.list_unnotified()
            )
            return counters
        try:
            candidates = self._due_videos()
        except Exception:
            logger.exception("[football-publish] listing videos failed")
            counters["errors"] += 1
            return counters
        counters["listed"] = len(candidates)
        # The sports service's due=true is loose (it also lists videos whose
        # publish_at is still ahead), so the clock check is done here, to the
        # minute: a video goes out at its publish_at and never before. One
        # already past publish_expires_at still goes out (it exists, so it is
        # published), just in order. The channel keeps the same gap between
        # uploads as the news auto-publish.
        now_minute = now.replace(second=0, microsecond=0)
        ready, waiting_until = [], []
        for video in candidates:
            publish_at = _parse_time((video.get("schedule") or {}).get("publish_at"))
            if publish_at and publish_at.replace(second=0, microsecond=0) > now_minute:
                waiting_until.append(publish_at)
            else:
                ready.append(video)
        last = self.publications.last_attempt_at(schedule["channel_id"])
        gap_ends = (
            last + timedelta(seconds=Config.AUTO_PUBLISH_MIN_UPLOAD_INTERVAL_SECONDS)
            if last
            else None
        )
        too_soon = bool(gap_ends and gap_ends > now)
        started = [] if too_soon else ready[: self.max_uploads]
        for video in started:
            self._start_upload(video, schedule, counters)
        # Next scan: the earliest publish_at still ahead, or the end of the
        # gap when a ready video is waiting for it -- not a fixed interval.
        wake = list(waiting_until)
        if too_soon and ready:
            wake.append(gap_ends)
        if self.next_upload_at:
            wake.append(self.next_upload_at)
        self.next_upload_at = min((w for w in wake if w > now), default=None)
        self._busy = bool(
            (not too_soon and len(ready) > len(started))
            or counters["errors"]
            or self.publications.list_uploading()
            or self.publications.list_unnotified()
        )
        return counters

    def seconds_until_next_scan(self, *, now=None, busy_seconds, idle_max_seconds):
        """``busy_seconds`` while an upload is in flight, more videos are due
        or something failed; otherwise until the service's ``next_upload_at``,
        never more than ``idle_max_seconds`` (a video may be rescheduled
        earlier) and never less than a second."""
        if self._busy:
            return busy_seconds
        if not self.next_upload_at:
            return idle_max_seconds
        now = now or datetime.now(timezone.utc)
        wait = (self.next_upload_at - now).total_seconds() + 1
        return max(1, min(wait, idle_max_seconds))

    # -- step 1: uploads already handed to yb-integration -------------------

    def _check_uploads(self, counters):
        for row in self.publications.list_uploading():
            video_id = row["video_generation_id"]
            try:
                job_id = row["upload_job_id"]
                with obs_context(row.get("obs")):
                    self.youtube.nudge_status_check(job_id)
                    job = self.youtube.get_publication_job(job_id)
                    status = job["status"]
                    if status == "READY":
                        # Lost the FIFO claim on yb-integration's upload
                        # worker; same re-nudge as auto_publish's _check_upload.
                        self.youtube.nudge_upload_worker(job_id)
                if status in self.youtube.TERMINAL_STATUSES:
                    published = job.get("published_video") or {}
                    self.publications.mark_published(
                        video_id,
                        external_post_id=published.get("youtube_video_id"),
                        public_url=published.get("youtube_url"),
                    )
                    counters["published"] += 1
                elif status in self.youtube.FAILED_STATUSES:
                    detail = {k: v for k, v in job.items() if k != "id"}
                    self.publications.mark_failed(
                        video_id,
                        f"status={status}: {json.dumps(detail, ensure_ascii=False, default=str)}",
                    )
                    counters["failed"] += 1
            except Exception:
                # Transient (yb-integration unreachable): the row stays
                # "uploading" and is checked again next tick.
                logger.exception("[football-publish] checking upload of %s failed", video_id)
                counters["errors"] += 1

    # -- step 2: tell the sports service ------------------------------------

    def _notify_sports(self, counters):
        for row in self.publications.list_unnotified():
            video_id = row["video_generation_id"]
            if not row.get("external_post_id"):
                continue  # nothing to report; the sports service needs the id
            published_at = row.get("published_at")
            try:
                with obs_context(row.get("obs")):
                    self.sports.record_publication(
                        video_id,
                        row["external_post_id"],
                        _as_utc(published_at).isoformat() if published_at else None,
                    )
                self.publications.mark_sports_notified(video_id)
            except Exception:
                # Retried next tick; the row already blocks a second upload.
                logger.exception("[football-publish] notifying sports about %s failed", video_id)
                counters["errors"] += 1

    # -- step 3: sync --------------------------------------------------------

    def _due_videos(self):
        """Untracked videos inside their upload window, earliest first."""
        items, total = [], None
        while total is None or len(items) < total:
            page = self.sports.list_videos(due=True, limit=PAGE_SIZE, offset=len(items))
            if total is None:
                self.next_upload_at = _parse_time(page.get("next_upload_at"))
            total = page.get("total", 0)
            batch = page.get("items", [])
            items += batch
            if not batch:
                break
        known = self.publications.known_ids([v["video_project_id"] for v in items])
        # due=true already means completed, unpublished and inside its window;
        # the checks below only guard against a service that answers loosely.
        fresh = [
            v
            for v in items
            if v["video_project_id"] not in known
            and (v.get("schedule") or {}).get("publish_status") != "PUBLISHED"
        ]
        fresh.sort(key=lambda v: (v.get("schedule") or {}).get("publish_at") or "")
        return fresh

    def publish_now(self, video_project_id):
        """Uploads one finished video ahead of its ``publish_at``. Goes through
        the same row/upload path as a scheduled one, so the next runs close it
        and report it to the sports service. Returns the publication row's
        status/error; raises PublishNowRefused when it must not go out."""
        schedule = self.schedules.football_schedule()
        if not schedule:
            raise PublishNowRefused("No enabled football schedule names a channel")
        video = self.sports.get_video(video_project_id)
        video.setdefault("video_project_id", video_project_id)
        if (video.get("schedule") or {}).get("publish_status") == "PUBLISHED":
            raise PublishNowRefused("The sports service already lists this video as published")
        if self.publications.get(video_project_id):
            raise PublishNowRefused("This video was already handed to YouTube (or failed): see its row")
        counters = {"uploads_started": 0, "errors": 0}
        self._start_upload(video, schedule, counters)
        row = self.publications.get(video_project_id) or {}
        return {"status": row.get("status"), "last_error": row.get("last_error")}

    def _start_upload(self, video, schedule, counters):
        channel_id = schedule["channel_id"]
        video_id = video["video_project_id"]
        obs = video.get("obs")
        row = self.publications.reserve(
            video_id,
            item_id=str(video.get("item_id")),
            cluster_id=video.get("cluster_id"),
            channel_id=channel_id,
            schedule_id=schedule["schedule_id"],
            obs=obs,
        )
        if not row:
            return  # another tick or process already has it
        try:
            detail = self.sports.get_video(video_id)
            publish = detail["publish"]
            file = detail["file"]
            with obs_context(obs):
                job_id = self.youtube.publish(
                    video.get("cluster_id") or video_id,
                    video_id,
                    publish["title"],
                    f"{self.public_url}/story-intelligence/football/videos/{video_id}/file",
                    file.get("sha256"),
                    file.get("size_bytes"),
                    file.get("duration_seconds"),
                    channel_id=channel_id,
                    description=build_description(
                        publish.get("description") or "", channel_id
                    ),
                    tags=build_tags(publish.get("tags")),
                    thumbnail_url=publish.get("thumbnail_url"),
                    category_id=publish.get("category_id") or "17",
                    language=publish.get("language"),
                    made_for_kids=publish.get("made_for_kids"),
                )
        except Exception as exc:
            self.publications.mark_failed(video_id, f"{type(exc).__name__}: {exc}")
            counters["errors"] += 1
            logger.exception("[football-publish] starting upload of %s failed", video_id)
            return
        self.publications.mark_uploading(video_id, job_id)
        counters["uploads_started"] += 1
