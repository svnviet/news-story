"""Autonomous per-category video publisher.

Each enabled category in auto_publish_configs is its own independent
pipeline (created/edited from the settings UI, not a single shared cron
definition) -- run() advances every category's today-slots by at most one
step each: start generation, check generation progress, start upload,
check upload progress. Meant to be invoked repeatedly by a cron/systemd
timer (see auto_publish_worker.py at the repo root).

Pipelines are advanced concurrently (bounded by
Config.AUTO_PUBLISH_CONCURRENCY) so that with dozens of categories enabled,
one slow/stuck category (a slow vimo-ai render check, a hung request)
doesn't delay the other 29 within the same tick. The two transitions that
would create a duplicate resource if two workers raced on the same slot
(picking a cluster + submitting to vimo-ai; starting a YouTube upload) go
through AutoPublishSlotRepository.claim()'s atomic status swap first --
same idempotent-claim idiom as job_worker.py's MongoJobWorker, applied here
because a slot is claimed by *state*, not by a queue.find_one_and_update
pop. Everything else here is a single non-blocking upstream request --
no thread, no long poll loop, since a cron process exits between ticks
and would silently kill any daemon thread still in flight; state persists
in auto_publish_slots between ticks instead.

Fully automatic per user decision: no human script-review pause --
SCRIPT_READY is approved immediately once vimo-ai reports it.
"""

import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from pipeline.video import story_plan as story_plan_builder
from pipeline.video.youtube_metadata import build_youtube_metadata
from repositories import AutoPublishConfigRepository, AutoPublishSlotRepository
from settings import Config

from .selector import find_eligible_cluster

VN_TZ = timezone(timedelta(hours=7))

# How far ahead of a slot's clock time generation is allowed to start.
# Generation (script -> images -> TTS -> render) isn't instant; slots
# further out than this are left alone so the same slot isn't claimed
# hours early on every tick.
LEAD_TIME = timedelta(hours=2)


class AutoPublishWorker:
    def __init__(self, pipeline, db, *, max_concurrency=None):
        self.pipeline = pipeline
        self.db = db
        self.configs = AutoPublishConfigRepository(db)
        self.slots = AutoPublishSlotRepository(db)
        self.jobs = pipeline.video_jobs
        self.vimo_client = pipeline.vimo_client
        self.youtube_client = pipeline.youtube_client
        self.max_concurrency = max_concurrency or Config.AUTO_PUBLISH_CONCURRENCY

    def run(self) -> dict:
        counters = {"slots_ensured": 0, "generation_started": 0, "uploads_started": 0, "published": 0, "errors": 0}
        counters_lock = threading.Lock()
        now_vn = datetime.now(VN_TZ)
        today = now_vn.strftime("%Y-%m-%d")

        work_items = []
        for config in self.configs.list_enabled():
            category_id = config["category_id"]
            upload_times = (config.get("upload_times") or [])[: config.get("videos_per_day", 0)]
            for slot_time in upload_times:
                slot = self.slots.ensure_slot(category_id, today, slot_time)
                counters["slots_ensured"] += 1
                work_items.append((config, slot))

        def process(item):
            config, slot = item
            try:
                self._advance_slot(config, slot, now_vn, counters, counters_lock)
            except Exception as exc:
                with counters_lock:
                    counters["errors"] += 1
                self.slots.update(slot["_id"], {"last_error": f"{type(exc).__name__}: {exc}"})

        # One category's pipeline being slow/stuck must not hold up the
        # other 29 -- each work item is an independent category+slot, so
        # they're safe to fan out across threads (all Mongo/HTTP calls
        # below are I/O-bound and release the GIL while waiting).
        if work_items:
            with ThreadPoolExecutor(max_workers=min(self.max_concurrency, len(work_items))) as pool:
                list(pool.map(process, work_items))
        return counters

    @staticmethod
    def _bump(counters, key, lock):
        with lock:
            counters[key] += 1

    @staticmethod
    def _slot_datetime(date_str, slot_time):
        hour, minute = (int(part) for part in slot_time.split(":"))
        return datetime.strptime(date_str, "%Y-%m-%d").replace(hour=hour, minute=minute, tzinfo=VN_TZ)

    def _advance_slot(self, config, slot, now_vn, counters, counters_lock):
        status = slot["status"]
        slot_at = self._slot_datetime(slot["date"], slot["slot_time"])
        if status == "pending_selection":
            self._select_and_start(config, slot, now_vn, slot_at, counters, counters_lock)
        elif status == "generating":
            self._check_generation(slot)
        elif status == "ready":
            self._maybe_upload(slot, now_vn, slot_at, counters, counters_lock)
        elif status == "uploading":
            self._check_upload(slot, counters, counters_lock)
        # "selecting" is a transient claim held by whichever worker is
        # mid-selection; "published" / "failed" are terminal. Neither
        # advances further here.

    def _select_and_start(self, config, slot, now_vn, slot_at, counters, counters_lock):
        if now_vn < slot_at - LEAD_TIME:
            return  # too early to start generating for this slot yet
        claimed = self.slots.claim(slot["_id"], from_status="pending_selection", to_status="selecting")
        if not claimed:
            return  # another worker (concurrent tick, or same tick's pool) already has this slot

        def revert():
            # Only revert if still "selecting" -- a successful path below
            # already moved it on to "generating" and must not be undone.
            self.slots.claim(slot["_id"], from_status="selecting", to_status="pending_selection")

        excluded = self.slots.active_cluster_ids() | set(claimed.get("tried_cluster_ids") or [])
        cluster_id = find_eligible_cluster(
            self.db,
            category_id=config["category_id"],
            min_articles=config.get("min_articles", 4),
            min_images=config.get("min_images", 4),
            excluded_cluster_ids=excluded,
        )
        if not cluster_id:
            revert()
            return  # no eligible cluster yet -- retried next tick

        cluster = self.pipeline.clusters.get(cluster_id)
        fact_sheet = self.pipeline.facts.repository.get_latest(cluster_id)
        if not fact_sheet or fact_sheet.get("status") == "insufficient_data":
            # Structurally eligible (article/image counts) but Layer 5
            # couldn't build a usable fact sheet -- not a fit, try a
            # different cluster next tick instead of getting stuck here.
            self.slots.add_tried_cluster(slot["_id"], cluster_id)
            revert()
            return
        script_plan = self.pipeline.script_planner.generate(fact_sheet)
        try:
            plan = story_plan_builder.build_story_plan(self.db, cluster, script_plan)
        except ValueError:
            self.slots.add_tried_cluster(slot["_id"], cluster_id)
            revert()
            return

        job = self.jobs.set_draft(cluster_id, plan, script_plan)
        plan_hash = hashlib.sha256(
            json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:16]
        try:
            created = self.vimo_client.create_video_project(
                plan,
                idempotency_key=f"story-intelligence:auto:{cluster_id}:{job['story_generation_id']}:{plan_hash}",
            )
        except Exception:
            revert()
            raise
        self.jobs.set_generating(cluster_id, created["video_project_id"], plan)
        self.slots.update(slot["_id"], {"cluster_id": cluster_id, "status": "generating"})
        self._bump(counters, "generation_started", counters_lock)

    def _check_generation(self, slot):
        cluster_id = slot["cluster_id"]
        job = self.jobs.get(cluster_id)
        if not job or not job.get("vimo_project_id"):
            return
        project_id = job["vimo_project_id"]
        video_generation_id = job.get("video_generation_id")
        project = self.vimo_client.get_video_project(project_id)
        self.jobs.record_poll_progress(cluster_id, project, video_generation_id)

        if project["status"] == "COMPLETED":
            self.jobs.mark_video_ready(cluster_id, self.vimo_client.get_video_project_output(project_id), video_generation_id)
            self.slots.update(slot["_id"], {"status": "ready"})
        elif project["status"] == "SCRIPT_READY" and not project.get("script_approved"):
            script = self.vimo_client.get_script(project_id)
            if script:
                self.jobs.record_script(cluster_id, script, video_generation_id)
            self.jobs.mark_script_ready(cluster_id, video_generation_id)
            # Fully automatic: no human review pause -- approve immediately.
            # Idempotency-Key is deterministic (not per-call random) since
            # this may be called more than once for the same project across
            # overlapping ticks -- vimo-ai treats a repeat as a no-op.
            self.vimo_client.approve_script(
                project_id, idempotency_key=f"story-intelligence:auto:approve:{project_id}"
            )
            self.jobs.mark_retrying(cluster_id)
        elif project["status"] in self.vimo_client.TERMINAL_STATUSES:
            # FAILED / CANCELLED / SCRIPT_REVIEW_REQUIRED -- none of these
            # can be driven further automatically.
            self.jobs.mark_video_failed(
                cluster_id, project.get("failure_message") or f"status={project['status']}", video_generation_id
            )
            self.slots.update(slot["_id"], {"status": "failed", "last_error": project.get("failure_message")})
        # else: still rendering -- checked again next tick.

    def _maybe_upload(self, slot, now_vn, slot_at, counters, counters_lock):
        if now_vn < slot_at:
            return  # video's ready early -- hold until the configured clock time
        claimed = self.slots.claim(slot["_id"], from_status="ready", to_status="uploading")
        if not claimed:
            return  # another worker already started the upload for this slot
        cluster_id = claimed["cluster_id"]
        job = self.jobs.get(cluster_id)
        if not job or job.get("status") != "VIDEO_READY":
            self.slots.claim(slot["_id"], from_status="uploading", to_status="ready")
            return
        cluster = self.pipeline.clusters.get(cluster_id) or {}
        headline = (cluster.get("canonical_title") or "Untitled")[:100]
        # yb-integration fetches the render over HTTP from story-api's own
        # video/file route -- see routes_video.py's get_video_file.
        file_url = f"{Config.STORY_API_PUBLIC_URL.rstrip('/')}/story-intelligence/clusters/{cluster_id}/video/file"
        description, tags = build_youtube_metadata(job)

        try:
            yb_job_id = self.youtube_client.publish(
                cluster_id,
                job["vimo_project_id"],
                headline,
                file_url,
                job.get("video_checksum"),
                job.get("video_file_size"),
                job.get("duration_seconds"),
                description=description,
                tags=tags,
            )
        except Exception:
            self.slots.claim(slot["_id"], from_status="uploading", to_status="ready")
            raise
        self.jobs.mark_uploading(cluster_id)
        self.jobs.link_upload_job(cluster_id, yb_job_id)
        self._bump(counters, "uploads_started", counters_lock)

    def _check_upload(self, slot, counters, counters_lock):
        cluster_id = slot["cluster_id"]
        job = self.jobs.get(cluster_id)
        if not job or not job.get("yb_job_id"):
            return
        job_id = job["yb_job_id"]
        self.youtube_client.nudge_status_check(job_id)
        pub_job = self.youtube_client.get_publication_job(job_id)
        self.jobs.record_upload_progress(cluster_id, pub_job["status"])

        if pub_job["status"] in self.youtube_client.TERMINAL_STATUSES:
            youtube_url = (pub_job.get("published_video") or {}).get("youtube_url")
            self.jobs.mark_published(cluster_id, youtube_url)
            self.slots.update(slot["_id"], {"status": "published", "youtube_url": youtube_url})
            self._bump(counters, "published", counters_lock)
        elif pub_job["status"] in self.youtube_client.FAILED_STATUSES:
            self.jobs.mark_upload_failed(cluster_id, f"status={pub_job['status']}")
            self.slots.update(slot["_id"], {"status": "failed", "last_error": f"status={pub_job['status']}"})
        # else: still uploading/processing -- checked again next tick.
