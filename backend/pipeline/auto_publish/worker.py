"""Autonomous video publisher.

A list of schedules (auto_publish_schedules + auto_publish_schedule_times,
created/edited from the settings UI) drives every auto-publish upload --
not scoped per category, since YouTube doesn't need topical consistency
within a channel. Each schedule is self-contained: one or more VN local
clock times, a script template, an eligibility bar (min_articles/
min_images), a YouTube channel, and its own enabled flag -- there is no
separate master switch or "videos/day" cap, "videos/day" is simply how many
(schedule, time) pairs are enabled. run() advances each of today's slots
by at most one step: start generation, check generation progress, start
upload, check upload progress. Invoked on an interval by story-api's own
process (see services/auto_publish_worker_loop.py, wired into
api/app.py's lifespan) -- no separate process or scheduler to run.

Slots are advanced concurrently (bounded by Config.AUTO_PUBLISH_CONCURRENCY,
default 1) so that with several enabled schedules, one slow/stuck slot (a
slow vimo-ai render check, a hung request) doesn't delay another slot's own
progress within the same tick. The two transitions that would create a
duplicate resource if two workers raced on the same slot (picking a
cluster + submitting to vimo-ai; starting a YouTube upload) go through
AutoPublishSlotRepository.claim()'s atomic status swap first -- same
idempotent-claim idiom as job_worker.py's MongoJobWorker, applied here
because a slot is claimed by *state*, not by a queue.find_one_and_update
pop. Everything else here is a single non-blocking upstream request, not
a long poll loop -- each tick does a bounded amount of work and returns,
so state persists in auto_publish_slots between ticks instead of relying
on anything staying in memory across them.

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
from repositories import AutoPublishScheduleRepository, AutoPublishSlotRepository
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
        self.schedules_repo = AutoPublishScheduleRepository(db)
        self.slots = AutoPublishSlotRepository(db)
        self.jobs = pipeline.video_jobs
        self.vimo_client = pipeline.vimo_client
        self.youtube_client = pipeline.youtube_client
        self.max_concurrency = max_concurrency or Config.AUTO_PUBLISH_CONCURRENCY

    def run(self) -> dict:
        counters = {"slots_ensured": 0, "generation_started": 0, "uploads_started": 0, "published": 0, "errors": 0}
        schedules = [s for s in self.schedules_repo.list() if s.get("enabled", True)]
        if not schedules:
            return counters
        counters_lock = threading.Lock()
        now_vn = datetime.now(VN_TZ)
        today = now_vn.strftime("%Y-%m-%d")

        items = []
        for schedule in schedules:
            for slot_time in schedule.get("times") or []:
                slot = self.slots.ensure_slot(today, slot_time)
                items.append((schedule, slot))
                counters["slots_ensured"] += 1

        def process(item):
            schedule, slot = item
            try:
                self._advance_slot(schedule, slot, now_vn, counters, counters_lock)
            except Exception as exc:
                with counters_lock:
                    counters["errors"] += 1
                self.slots.update(slot["_id"], {"last_error": f"{type(exc).__name__}: {exc}"})

        # A slow/stuck slot must not hold up another slot's own progress --
        # each work item is an independent slot, so they're safe to fan out
        # across threads (all Mongo/HTTP calls below are I/O-bound and
        # release the GIL while waiting).
        if items:
            with ThreadPoolExecutor(max_workers=min(self.max_concurrency, len(items))) as pool:
                list(pool.map(process, items))
        return counters

    @staticmethod
    def _bump(counters, key, lock):
        with lock:
            counters[key] += 1

    @staticmethod
    def _slot_datetime(date_str, slot_time):
        hour, minute = (int(part) for part in slot_time.split(":"))
        return datetime.strptime(date_str, "%Y-%m-%d").replace(hour=hour, minute=minute, tzinfo=VN_TZ)

    def _advance_slot(self, schedule, slot, now_vn, counters, counters_lock):
        status = slot["status"]
        slot_at = self._slot_datetime(slot["date"], slot["slot_time"])
        if status == "pending_selection":
            self._select_and_start(schedule, slot, now_vn, slot_at, counters, counters_lock)
        elif status == "generating":
            self._check_generation(slot)
        elif status == "ready":
            self._maybe_upload(schedule, slot, now_vn, slot_at, counters, counters_lock)
        elif status == "uploading":
            self._check_upload(slot, counters, counters_lock)
        # "selecting" is a transient claim held by whichever worker is
        # mid-selection; "published" / "failed" are terminal. Neither
        # advances further here.

    def _select_and_start(self, schedule, slot, now_vn, slot_at, counters, counters_lock):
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
            min_articles=schedule.get("min_articles", 4),
            min_images=schedule.get("min_images", 4),
            excluded_cluster_ids=excluded,
            # Only today's news, in VN calendar time -- see selector.py's
            # docstring for why an unbounded search can go stale on a slow
            # news day.
            since=now_vn.replace(hour=0, minute=0, second=0, microsecond=0),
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
        template_id = schedule.get("template_id") or "short-news"
        try:
            script_plan = self.pipeline.script_planner.generate(fact_sheet, template_id=template_id)
        except Exception:
            # A stale/typo'd template_id (or a template file deleted after
            # being referenced) must not strand the slot in "selecting"
            # forever -- PUT-time validation (routes_auto_publish.py)
            # catches this at save time, this is defense-in-depth against
            # drift afterward.
            revert()
            raise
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
        self.slots.update(slot["_id"], {"cluster_id": cluster_id, "status": "generating", "template_id": template_id})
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

    def _maybe_upload(self, schedule, slot, now_vn, slot_at, counters, counters_lock):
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
        cta_link = self.pipeline.build_youtube_cta_link(cluster_id)
        description, tags = build_youtube_metadata(job, cta_link=cta_link)

        try:
            yb_job_id = self.youtube_client.publish(
                cluster_id,
                job["vimo_project_id"],
                headline,
                file_url,
                job.get("video_checksum"),
                job.get("video_file_size"),
                job.get("duration_seconds"),
                channel_id=schedule.get("channel_id"),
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
