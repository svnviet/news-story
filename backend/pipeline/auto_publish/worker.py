"""Autonomous video publisher.

Any number of independent schedules (auto_publish_schedules, created/edited
from the settings UI) drive auto-publish uploads concurrently -- each
schedule owns one destination channel and has its own items (clock time +
script template + article/image eligibility bar + an optional category_id
that pins the slot to one topical category, e.g. so a high-volume category
like thoi-su doesn't win every slot on trend score alone -- see
selector.py's find_eligible_cluster). run()
expands every enabled schedule's enabled items into today's slots and
advances each by at most one step: start generation, check generation
progress, start upload, check upload progress. Invoked on an interval by
story-api's own process (see services/auto_publish_worker_loop.py, wired
into api/app.py's lifespan) -- no separate process or scheduler to run.

Slots are advanced concurrently (bounded by Config.AUTO_PUBLISH_CONCURRENCY,
default 1) so that with more than one slot today -- multiple items across
one or more schedules -- one slow/stuck slot (a slow vimo-ai render check,
a hung request) doesn't delay another slot's own progress within the same
tick. The two transitions that would create a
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
from pipeline.video.youtube_metadata import (
    apply_seo_overrides,
    build_youtube_metadata,
    merge_scene_timing,
    refresh_thumbnail_from_script,
    thumbnail_url_for,
    video_title_for,
)
from repositories.script_outline_case_repository import ScriptOutlineCaseRepository
from repositories import (
    AutoPublishScheduleRepository,
    AutoPublishSlotRepository,
    ClusterPublicationRepository,
)
from services.facebook_publish_service import FacebookPublishService
from services.outline_feedback_service import OutlineFeedbackService
from services.observability import telemetry
from services.video_workflow_tracer import run_context
from settings import Config
from settings.db import get_db

from .selector import find_eligible_cluster

# An editorial cluster-category slot (e.g. policy explainers) is not tied to
# today's news: a policy stays worth a video for weeks, and clusters
# that already have a video are excluded anyway, so a wider window cannot
# cause a re-publish.
POLICY_LOOKBACK_DAYS = 30

VN_TZ = timezone(timedelta(hours=7))

# How far ahead of a slot's clock time generation is allowed to start.
# Generation (script -> images -> TTS -> render) isn't instant; slots
# further out than this are left alone so the same slot isn't claimed
# hours early on every tick.
LEAD_TIME = timedelta(hours=2)

# A brief in-process restart (deploy, crash-and-recover, or a developer
# restarting story-api) must not instantly doom a slot that was otherwise
# on track -- this worker runs in-process (services/auto_publish_worker_loop
# .py), so it has zero coverage while the process is down, with no catch-up
# once a slot is marked "missed" (terminal, by design -- see
# _select_and_start's own comment on why "catching up" late is unwanted).
# Confirmed 2026-10-20: 3 real slots were marked "missed" with zero
# selection attempts purely from repeated short restarts during testing,
# each probably well under this grace window on its own. This only
# protects against a brief gap landing right at a slot's deadline -- a
# sustained outage spanning the whole LEAD_TIME window still needs real
# infra investigation, this can't catch that case.
MISSED_GRACE_PERIOD = timedelta(minutes=10)


class AutoPublishWorker:
    def __init__(self, pipeline, db, *, max_concurrency=None):
        self.pipeline = pipeline
        self.db = db
        self.schedules = AutoPublishScheduleRepository(db)
        self.slots = AutoPublishSlotRepository(db)
        self.publications = ClusterPublicationRepository(db)
        self.jobs = pipeline.video_jobs
        self.vimo_client = pipeline.vimo_client
        self.youtube_client = pipeline.youtube_client
        self.facebook = FacebookPublishService(pipeline, self.publications)
        self.outline_feedback = OutlineFeedbackService(
            self.vimo_client, ScriptOutlineCaseRepository(get_db("ml"))
        )
        self.max_concurrency = max_concurrency or Config.AUTO_PUBLISH_CONCURRENCY

    def run(self, *, now_vn=None) -> dict:
        counters = {
            "slots_ensured": 0,
            "generation_started": 0,
            "uploads_started": 0,
            "published": 0,
            "errors": 0,
        }
        counters_lock = threading.Lock()
        now_vn = now_vn or datetime.now(VN_TZ)
        today = now_vn.strftime("%Y-%m-%d")

        slots = []
        for schedule in self.schedules.list():
            if not schedule.get("enabled"):
                continue
            if schedule.get("source") == "football":
                continue  # uploaded by pipeline/football_publish, at sports' times
            for item in schedule.get("items", []):
                if not item.get("enabled"):
                    continue
                slots.append(
                    self.slots.ensure_slot(
                        today,
                        item["schedule_item_id"],
                        item["time"],
                        schedule_id=schedule["schedule_id"],
                        platform=schedule.get("platform", "youtube"),
                        channel_id=schedule.get("channel_id"),
                        template_id=item.get("template_id") or "short-news",
                        min_articles=item.get("min_articles", 4),
                        min_images=item.get("min_images", 4),
                        category_id=item.get("category_id"),
                        cluster_category_id=item.get("cluster_category_id"),
                    )
                )
                counters["slots_ensured"] += 1

        def process(slot):
            try:
                self._advance_slot(slot, now_vn, counters, counters_lock)
            except Exception as exc:
                with counters_lock:
                    counters["errors"] += 1
                self.slots.update(
                    slot["_id"],
                    {"last_error": f"{type(exc).__name__}: {exc}"},
                )

        # A slow/stuck slot must not hold up another slot's own progress --
        # each work item is an independent slot, so they're safe to fan out
        # across threads (all Mongo/HTTP calls below are I/O-bound and
        # release the GIL while waiting).
        if slots:
            with ThreadPoolExecutor(
                max_workers=min(self.max_concurrency, len(slots))
            ) as pool:
                list(pool.map(process, slots))
        return counters

    @staticmethod
    def _bump(counters, key, lock):
        with lock:
            counters[key] += 1

    @staticmethod
    def _slot_datetime(date_str, slot_time):
        hour, minute = (int(part) for part in slot_time.split(":"))
        return datetime.strptime(date_str, "%Y-%m-%d").replace(
            hour=hour, minute=minute, tzinfo=VN_TZ
        )

    def _advance_slot(self, slot, now_vn, counters, counters_lock):
        status = slot["status"]
        slot_at = self._slot_datetime(slot["date"], slot["slot_time"])
        if status == "pending_selection":
            self._select_and_start(slot, now_vn, slot_at, counters, counters_lock)
        elif status == "generating":
            with self._run_context(slot):
                self._check_generation(slot)
        elif status == "ready":
            with self._run_context(slot):
                self._maybe_upload(slot, now_vn, slot_at, counters, counters_lock)
        elif status == "uploading":
            with self._run_context(slot):
                self._check_upload(slot, counters, counters_lock)
        # "selecting" is a transient claim held by whichever worker is
        # mid-selection; "published" / "failed" / "missed" are terminal.
        # None of them advance further here.

    def _run_context(self, slot):
        """This slot's video run, so calls to vimo-ai/yb-integration made on
        its behalf carry the run's trace (see video_workflow_tracer)."""
        if not telemetry.enabled or not slot.get("cluster_id"):
            return run_context(None)
        job = self.jobs.get(slot["cluster_id"]) or {}
        return run_context(job.get("video_generation_id"))

    def _select_and_start(self, slot, now_vn, slot_at, counters, counters_lock):
        # run_now (set by the "Chạy ngay" button, see
        # AutoPublishSlotRepository.request_run_now) bypasses every
        # clock-time gate so the flow can be exercised on demand.
        run_now = bool(slot.get("run_now"))
        if now_vn > slot_at + MISSED_GRACE_PERIOD and not run_now:
            # A schedule enabled (or a slot first created) after its own
            # clock time has already passed today must not "catch up" by
            # generating/publishing for it late -- e.g. enabling a schedule
            # at 18:00 with slots at 08:00/12:00/15:00 used to immediately
            # fire all three at once, since the only existing guard
            # (LEAD_TIME below) only ever blocked starting *too early*, never
            # too late. MISSED_GRACE_PERIOD (see its own comment) only
            # absorbs a brief in-process restart landing right at the
            # deadline -- still "too late" well before anyone would call
            # this catching up. Mark it missed instead of silently leaving
            # it in pending_selection, which would otherwise sit there being
            # re-checked (and re-skipped) every tick for the rest of the day
            # while showing a misleading "Đang chọn tin" status in the UI.
            self.slots.update(
                slot["_id"],
                {
                    "status": "missed",
                    "last_error": "Slot time already passed before generation could start",
                },
            )
            return
        if now_vn < slot_at - LEAD_TIME and not run_now:
            return  # too early to start generating for this slot yet
        claimed = self.slots.claim(
            slot["_id"], from_status="pending_selection", to_status="selecting"
        )
        if not claimed:
            return  # another worker (concurrent tick, or same tick's pool) already has this slot

        def revert():
            # Only revert if still "selecting" -- a successful path below
            # already moved it on to "generating" and must not be undone.
            self.slots.claim(
                slot["_id"], from_status="selecting", to_status="pending_selection"
            )

        excluded = self.slots.active_cluster_ids(slot["platform"]) | set(
            claimed.get("tried_cluster_ids") or []
        )
        cluster_id = find_eligible_cluster(
            self.db,
            min_articles=slot.get("min_articles", 4),
            min_images=slot.get("min_images", 4),
            excluded_cluster_ids=excluded,
            # Today's news plus yesterday's, in VN calendar time -- see
            # selector.py's docstring for why an unbounded search can go
            # stale on a slow news day. Yesterday alone isn't enough of a
            # bound: 00:00-08:00 VN regularly has zero clusters that have
            # cleared today's article/image bar yet (see the 2026-09-07
            # 07:00/08:00 missed slots), so early-morning slots need
            # yesterday's still-unpublished clusters as a fallback pool.
            # Already-published/already-attempted clusters are excluded
            # regardless (has_video_job/already_publishing below), so this
            # only ever surfaces yesterday's clusters nothing has touched
            # yet -- never a re-publish.
            since=(
                now_vn
                - timedelta(days=POLICY_LOOKBACK_DAYS if slot.get("cluster_category_id") else 1)
            ).replace(hour=0, minute=0, second=0, microsecond=0),
            platform=slot["platform"],
            category_id=slot.get("category_id"),
            cluster_category_id=slot.get("cluster_category_id"),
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
        script_plan = self.pipeline.script_planner.generate(
            fact_sheet, template_id=slot.get("template_id") or "short-news"
        )
        duration = script_plan.get("duration") or {}
        recommended_seconds = duration.get("recommended_seconds") or 0
        min_script_seconds = Config.AUTO_PUBLISH_MIN_SCRIPT_SECONDS
        if duration.get("enforce"):
            # A template with a fixed length window (e.g. short-news-45s)
            # must not publish something shorter than that window.
            min_script_seconds = max(min_script_seconds, duration.get("min_seconds") or 0)
        if recommended_seconds < min_script_seconds:
            # Enough articles/images to be structurally eligible, but too
            # little substantive content once facts are selected -- not a
            # fit, try a different cluster next tick instead of publishing
            # a video that's over almost as soon as it starts.
            self.slots.add_tried_cluster(slot["_id"], cluster_id)
            revert()
            return
        try:
            plan = story_plan_builder.build_story_plan(self.db, cluster, script_plan)
        except ValueError:
            self.slots.add_tried_cluster(slot["_id"], cluster_id)
            revert()
            return

        job = self.jobs.set_draft(cluster_id, plan, script_plan)
        plan_hash = hashlib.sha256(
            json.dumps(
                plan, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        ).hexdigest()[:16]
        # Run id first, so the create call carries this run's OBS workflow
        # headers and vimo-ai reports its first stages into the same run.
        video_generation_id = self.jobs.new_video_generation_id()
        try:
            # vimo-ai's create-video-project endpoint rejects an
            # unrecognized "resolution" key outright (400
            # UNRECOGNIZED_KEYS) -- resolution only applies at the
            # render step. `plan` itself (with resolution, when the
            # template set one) is still what gets stored as
            # story_plan_preview via set_generating below.
            with run_context(video_generation_id):
                created = self.vimo_client.create_video_project(
                    {"story_plan": plan["story_plan"]},
                    idempotency_key=f"story-intelligence:auto:{cluster_id}:{job['story_generation_id']}:{plan_hash}",
                )
        except Exception:
            revert()
            raise
        self.jobs.set_generating(
            cluster_id,
            created["video_project_id"],
            plan,
            video_generation_id=video_generation_id,
        )
        self.slots.update(
            slot["_id"], {"cluster_id": cluster_id, "status": "generating"}
        )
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
            # TIMELINE_ASSEMBLY (after TTS) is guaranteed to have run by now
            # -- the one script read at SCRIPT_READY/MEDIA_READY below is too
            # early to see a thumbnail vimo-ai fills in only after that
            # stage (see refresh_thumbnail_from_script's docstring).
            refresh_thumbnail_from_script(
                self.vimo_client, self.jobs, cluster_id, project_id, video_generation_id
            )
            output = self.vimo_client.get_video_project_output(project_id)
            # Re-fetch rather than reuse the `job` loaded at the top of this
            # method: refresh_thumbnail_from_script may have just written a
            # newer script_snapshot, and merge_scene_timing must start from
            # that, not a stale copy, or its own write would silently
            # undo the thumbnail refresh.
            latest_job = self.jobs.get(cluster_id)
            merge_scene_timing(
                self.jobs,
                cluster_id,
                video_generation_id,
                latest_job.get("script_snapshot"),
                output,
            )
            self.jobs.mark_video_ready(cluster_id, output, video_generation_id)
            self.slots.update(slot["_id"], {"status": "ready"})
        elif project[
            "status"
        ] in self.vimo_client.AWAITING_APPROVAL_STATUSES and not project.get(
            "script_approved"
        ):
            script = self.vimo_client.get_script(project_id)
            if script:
                self.jobs.record_script(cluster_id, script, video_generation_id)
            self.jobs.mark_script_ready(cluster_id, video_generation_id)
            preview = job.get("story_plan_preview") or {}
            self.outline_feedback.collect(cluster_id, project_id, preview.get("story_plan"))
            # Fully automatic: no human review pause -- approve immediately.
            # Idempotency-Key is deterministic (not per-call random) since
            # this may be called more than once for the same project across
            # overlapping ticks -- vimo-ai treats a repeat as a no-op.
            self.vimo_client.approve_script(
                project_id,
                idempotency_key=f"story-intelligence:auto:approve:{project_id}",
            )
            self.jobs.mark_script_approved(cluster_id, video_generation_id)
        elif project["status"] in self.vimo_client.TERMINAL_STATUSES:
            # FAILED / CANCELLED / SCRIPT_REVIEW_REQUIRED -- none of these
            # can be driven further automatically.
            self.jobs.mark_video_failed(
                cluster_id,
                project.get("failure_message") or f"status={project['status']}",
                video_generation_id,
                stage=project.get("current_stage"),
            )
            self.slots.update(
                slot["_id"],
                {"status": "failed", "last_error": project.get("failure_message")},
            )
        # else: still rendering -- checked again next tick.

    def _maybe_upload(self, slot, now_vn, slot_at, counters, counters_lock):
        if now_vn < slot_at and not slot.get("run_now"):
            return  # video's ready early -- hold until the configured clock time
        last_attempt_at = self.publications.last_attempt_at(
            slot["platform"], slot.get("channel_id")
        )
        if last_attempt_at and last_attempt_at.tzinfo is None:
            last_attempt_at = last_attempt_at.replace(tzinfo=timezone.utc)
        if (
            last_attempt_at
            and now_vn - last_attempt_at
            < timedelta(seconds=Config.AUTO_PUBLISH_MIN_UPLOAD_INTERVAL_SECONDS)
        ):
            return  # too soon after this channel's last upload attempt -- retried next tick
        claimed = self.slots.claim(
            slot["_id"], from_status="ready", to_status="uploading"
        )
        if not claimed:
            return  # another worker already started the upload for this slot
        cluster_id = claimed["cluster_id"]
        job = self.jobs.get(cluster_id)
        # OR'd against legacy status: a job already VIDEO_READY from before
        # video_status existed hasn't had a new write to backfill it yet.
        if not job or (
            job.get("video_status") != "READY" and job.get("status") != "VIDEO_READY"
        ):
            self.slots.claim(slot["_id"], from_status="uploading", to_status="ready")
            return
        if slot["platform"] == "facebook":
            self._upload_facebook(claimed, counters, counters_lock)
            return
        cluster = self.pipeline.clusters.get(cluster_id) or {}
        headline = video_title_for(cluster, job)
        # yb-integration fetches the render over HTTP from story-api's own
        # video/file route -- see routes_video.py's get_video_file.
        file_url = f"{Config.STORY_API_PUBLIC_URL.rstrip('/')}/story-intelligence/clusters/{cluster_id}/video/file"
        cta_link = self.pipeline.build_youtube_cta_link(cluster_id)
        description, tags = build_youtube_metadata(
            job,
            cta_link=cta_link,
            article_keywords=cluster.get("keywords") or [],
            trend_keywords=cluster.get("trend_keywords") or [],
            entities=cluster.get("entities"),
        )
        # Editor/service edits made via PUT .../video/seo before this slot ran.
        headline, description, tags = apply_seo_overrides(
            headline, description, tags, job.get("seo_overrides")
        )

        publication = self.publications.reserve(
            cluster_id,
            slot["platform"],
            video_generation_id=job.get("video_generation_id"),
            destination_id=slot.get("channel_id"),
            schedule_id=slot.get("schedule_id"),
            schedule_item_id=slot.get("schedule_item_id"),
        )
        if not publication:
            error = f"This video is already being published to {slot['platform']}"
            self.slots.update(slot["_id"], {"status": "failed", "last_error": error})
            return

        # self.youtube_client is the only publish path that exists today --
        # a schedule on any platform other than "youtube" would still route
        # here and hit yb-integration, which only understands YouTube. No
        # non-YouTube integration exists yet; scheduling is platform-aware
        # ahead of there being anywhere else to actually publish to.

        try:
            yb_job_id = self.youtube_client.publish(
                cluster_id,
                job["vimo_project_id"],
                headline,
                file_url,
                job.get("video_checksum"),
                job.get("video_file_size"),
                job.get("duration_seconds"),
                channel_id=slot.get("channel_id"),
                description=description,
                tags=tags,
                thumbnail_url=thumbnail_url_for(job),
            )
        except Exception:
            self.publications.mark_failed(
                publication["publication_id"], "YouTube publish request failed"
            )
            # Not back to "ready": a yb-integration outage would be retried
            # every tick and hold the channel's upload slot. The slot stays
            # failed (video job untouched) until someone presses "Đăng lại"
            # (routes_auto_publish.py's retry-upload).
            self.slots.claim(
                slot["_id"], from_status="uploading", to_status="failed"
            )
            raise
        self.jobs.mark_uploading(cluster_id)
        self.jobs.link_upload_job(cluster_id, yb_job_id)
        self.publications.mark_uploading(publication["publication_id"], yb_job_id)
        self._bump(counters, "uploads_started", counters_lock)

    def _upload_facebook(self, slot, counters, counters_lock):
        """Reel upload for a claimed slot. The video job's status stays
        VIDEO_READY: it tracks YouTube uploads only."""
        cluster_id = slot["cluster_id"]
        try:
            prepared, publication = self.facebook.reserve(
                cluster_id,
                channel_id=slot.get("channel_id"),
                schedule_id=slot.get("schedule_id"),
                schedule_item_id=slot.get("schedule_item_id"),
            )
        except Exception as exc:
            self.slots.update(
                slot["_id"], {"status": "failed", "last_error": str(exc), "upload_job_id": None}
            )
            raise
        self.slots.update(
            slot["_id"], {"publication_id": publication["publication_id"], "upload_job_id": None}
        )
        job_id = self.facebook.send(cluster_id, prepared, publication)
        if not job_id:
            row = self.publications.current(cluster_id, "facebook", prepared["video_generation_id"])
            self.slots.update(
                slot["_id"], {"status": "failed", "last_error": (row or {}).get("last_error")}
            )
            return
        self.slots.update(slot["_id"], {"upload_job_id": job_id})
        self._bump(counters, "uploads_started", counters_lock)

    def _check_facebook_upload(self, slot, counters, counters_lock):
        job_id = slot.get("upload_job_id")
        if not job_id:
            # Interrupted before the job existed (see resume_pending).
            row = self.publications.collection.find_one(
                {"publication_id": slot.get("publication_id")}
            )
            if not row or row.get("status") == "failed":
                self.slots.update(
                    slot["_id"],
                    {"status": "failed", "last_error": (row or {}).get("last_error") or "upload interrupted"},
                )
            elif row.get("upload_job_id"):
                self.slots.update(slot["_id"], {"upload_job_id": row["upload_job_id"]})
            return
        outcome, detail = self.facebook.check(slot["publication_id"], job_id)
        if outcome == "published":
            self.slots.update(slot["_id"], {"status": "published", "public_url": detail})
            self._bump(counters, "published", counters_lock)
        elif outcome == "failed":
            self.slots.update(slot["_id"], {"status": "failed", "last_error": detail})

    def _check_upload(self, slot, counters, counters_lock):
        if slot["platform"] == "facebook":
            self._check_facebook_upload(slot, counters, counters_lock)
            return
        cluster_id = slot["cluster_id"]
        job = self.jobs.get(cluster_id)
        if not job or not job.get("yb_job_id"):
            return
        job_id = job["yb_job_id"]
        self.youtube_client.nudge_status_check(job_id)
        pub_job = self.youtube_client.get_publication_job(job_id)
        self.jobs.record_upload_progress(cluster_id, pub_job["status"])

        if pub_job["status"] == "READY":
            # Upload never actually started -- publish()'s one-time
            # /ops/jobs/{id}/run call at creation can lose the FIFO claim
            # to an older due job (see nudge_upload_worker's docstring),
            # leaving this job stuck with zero attempts and no other path
            # to ever get one. Keep nudging every tick until it's this
            # job's turn -- cheap when there's nothing to claim, and the
            # only way this job moves forward if it lost that first race.
            self.youtube_client.nudge_upload_worker(job_id)

        if pub_job["status"] in self.youtube_client.TERMINAL_STATUSES:
            youtube_url = (pub_job.get("published_video") or {}).get("youtube_url")
            self.jobs.mark_published(cluster_id, youtube_url)
            publication = self.publications.current(
                cluster_id, "youtube", job.get("video_generation_id")
            )
            if publication:
                self.publications.mark_published(
                    publication["publication_id"],
                    external_post_id=(pub_job.get("published_video") or {}).get(
                        "youtube_video_id"
                    ),
                    public_url=youtube_url,
                )
            self.slots.update(
                slot["_id"], {"status": "published", "youtube_url": youtube_url}
            )
            self._bump(counters, "published", counters_lock)
        elif pub_job["status"] in self.youtube_client.FAILED_STATUSES:
            # Same regression as video_publish_service.py::_poll_upload (fixed
            # 2026-10-20) but in this worker's own separate upload-polling
            # path -- _check_upload never went through that fix, so every
            # auto-publish UPLOAD_FAILED slot kept storing the same
            # uninformative "status=UPLOAD_FAILED" with yb-integration's
            # actual failure detail discarded. Capture the whole response.
            detail = {k: v for k, v in pub_job.items() if k != "id"}
            error_message = (
                f"status={pub_job['status']}: "
                f"{json.dumps(detail, ensure_ascii=False, default=str)}"
            )
            self.jobs.mark_upload_failed(cluster_id, error_message)
            publication = self.publications.current(
                cluster_id, "youtube", job.get("video_generation_id")
            )
            if publication:
                self.publications.mark_failed(
                    publication["publication_id"], error_message
                )
            self.slots.update(
                slot["_id"],
                {"status": "failed", "last_error": error_message},
            )
        # else: still uploading/processing -- checked again next tick.
