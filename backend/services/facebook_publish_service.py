"""Publishes a finished video as a Facebook Reel.

State lives only in cluster_publications (platform "facebook"): the video
job's status and youtube_url belong to the YouTube flow and are not touched.
"""

import logging
import threading
import time

from clients.facebook_reel_client import FAILED_STATUSES, PUBLISHED, FacebookReelClient
from pipeline.video.facebook_readiness import check_facebook_reel, probe_url
from pipeline.video.youtube_metadata import (
    apply_seo_overrides,
    build_facebook_caption,
    thumbnail_url_for,
    video_title_for,
)
from settings import Config

from .video_errors import PublicationAlreadyExists, VideoNotReady

logger = logging.getLogger(__name__)
PLATFORM = "facebook"


class FacebookPublishService:
    poll_interval_seconds = 30
    poll_timeout_seconds = 30 * 60

    def __init__(self, pipeline, publications, client=None, probe=probe_url):
        self.pipeline = pipeline
        self.jobs = pipeline.video_jobs
        self.publications = publications
        self.client = client or FacebookReelClient(Config.YB_INTEGRATION_URL)
        self.probe = probe

    def prepare(self, cluster_id, video_generation_id=None) -> dict:
        """What would be posted, with the QA result. Writes nothing."""
        job = self.jobs.get(cluster_id)
        older = None
        if video_generation_id and video_generation_id != (job or {}).get("video_generation_id"):
            older = video_generation_id
            job = self.jobs.get_video_generation(cluster_id, older)
        if not job or (
            job.get("video_status") != "READY"
            and job.get("status") not in ("VIDEO_READY", "UPLOAD_FAILED", "PUBLISHED")
        ):
            raise VideoNotReady("Video not ready to upload")

        cluster = self.pipeline.clusters.get(cluster_id) or {}
        title = (job.get("seo_overrides") or {}).get("title") or video_title_for(cluster, job)
        description = build_facebook_caption(
            job,
            cta_link=self.pipeline.build_youtube_cta_link(cluster_id, source="facebook", medium="reel"),
            entities=cluster.get("entities"),
        )
        video_path = f"videos/{older}" if older else "video"
        file_url = (
            f"{Config.STORY_API_PUBLIC_URL.rstrip('/')}"
            f"/story-intelligence/clusters/{cluster_id}/{video_path}/file"
        )
        try:
            video, size = self.probe(file_url)
        except Exception as exc:
            logger.warning("facebook QA cannot read %s: %s", file_url, exc)
            video, size = None, None
        return {
            "title": title,
            "description": description,
            "file_url": file_url,
            "video_generation_id": job.get("video_generation_id"),
            "video_key": job.get("video_generation_id") or job.get("vimo_project_id"),
            "video": video,
            "qa": check_facebook_reel(
                job, title=title, description=description,
                thumbnail_url=thumbnail_url_for(job), video=video, actual_size=size,
            ),
        }

    def upload(self, cluster_id, *, channel_id=None, video_generation_id=None) -> dict:
        prepared, publication = self.reserve(
            cluster_id, channel_id=channel_id, video_generation_id=video_generation_id
        )

        def run():
            job_id = self.send(cluster_id, prepared, publication)
            if job_id:
                self.poll(publication["publication_id"], job_id)

        self._start(run)
        return publication

    def reserve(self, cluster_id, *, channel_id=None, video_generation_id=None, **schedule):
        """QA gate, then claim the one Facebook publication of this video."""
        prepared = self.prepare(cluster_id, video_generation_id)
        if not prepared["qa"]["passed"]:
            raise VideoNotReady(
                "Video chưa đạt điều kiện đăng Reel: " + "; ".join(prepared["qa"]["errors"])
            )
        publication = self.publications.reserve(
            cluster_id, PLATFORM,
            video_generation_id=prepared["video_generation_id"],
            destination_id=channel_id or Config.FACEBOOK_CHANNEL_ID,
            **schedule,
        )
        if not publication:
            raise PublicationAlreadyExists("This video is already being published to facebook")
        return prepared, publication

    def send(self, cluster_id, prepared, publication):
        """Creates and starts the yb-integration job; None if that failed
        (the publication is then marked failed)."""
        publication_id = publication["publication_id"]
        try:
            job_id = self.client.create_job(
                cluster_id=cluster_id,
                video_key=prepared["video_key"],
                title=prepared["title"],
                description=prepared["description"],
                file_url=prepared["file_url"],
                channel_id=publication["destination_id"],
            )
            self.publications.mark_uploading(publication_id, job_id)
            self.client.submit(job_id)
        except Exception as exc:
            logger.warning("facebook publish of %s failed: %s", cluster_id, exc)
            self.publications.mark_failed(publication_id, exc)
            return None
        return job_id

    def check(self, publication_id, job_id) -> tuple[str, str | None]:
        """One status check: ("published", url), ("failed", reason) or
        ("uploading", None). Records the outcome on the publication."""
        self.client.check_status(job_id)
        job = self.client.get_job(job_id)
        if job["status"] == PUBLISHED:
            video = job.get("published_video") or {}
            self.publications.mark_published(
                publication_id,
                external_post_id=video.get("external_post_id"),
                public_url=video.get("public_url"),
            )
            return "published", video.get("public_url")
        if job["status"] in FAILED_STATUSES:
            error = f"yb-integration job {job_id}: status={job['status']}"
            self.publications.mark_failed(publication_id, error)
            return "failed", error
        if job["status"] == "READY":
            self.client.nudge(job_id)
        return "uploading", None

    def poll(self, publication_id, job_id) -> None:
        """A timeout or an unreachable yb-integration leaves the row
        "uploading" (the Reel may be live), so it is picked up at next start."""
        deadline = time.monotonic() + self.poll_timeout_seconds
        while time.monotonic() < deadline:
            try:
                if self.check(publication_id, job_id)[0] != "uploading":
                    return
            except Exception as exc:
                logger.warning("facebook job %s poll failed: %s", job_id, exc)
            time.sleep(self.poll_interval_seconds)

    def resume_pending(self) -> None:
        for row in self.publications.collection.find(
            {"platform": PLATFORM, "status": {"$in": ["reserved", "uploading"]}}
        ):
            if row.get("upload_job_id") and row.get("schedule_id"):
                continue  # the auto-publish worker follows its slot
            if row.get("upload_job_id"):
                self._start(lambda r=row: self.poll(r["publication_id"], r["upload_job_id"]))
            else:
                self.publications.mark_failed(row["publication_id"], "interrupted before job creation")

    @staticmethod
    def _start(target) -> None:
        threading.Thread(target=target, daemon=True).start()
