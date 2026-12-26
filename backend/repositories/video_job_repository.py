import functools
import inspect
import logging
import uuid
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Stages vimo-ai reports before script approval (see clients/dto/vimo.py's
# PipelineStage literal) -- only SCRIPT_GENERATION belongs to the script
# phase; everything from IMAGE_MAPPING onward is video-phase. Duplicated
# here rather than imported so this stays a pure data-layer module with no
# dependency on the HTTP client layer.
SCRIPT_PHASE_STAGES = {"SCRIPT_GENERATION"}


def _emits(event_name, stage_from=None):
    """After a state transition, tell the registered listeners (see
    VideoJobRepository.add_listener). stage_from: "failed" resolves the stage
    like mark_video_failed does (argument, else the job's last current_stage);
    "retry" like mark_retrying does (argument, else the video phase)."""

    def wrap(method):
        signature = inspect.signature(method)

        @functools.wraps(method)
        def inner(self, *args, **kwargs):
            result = method(self, *args, **kwargs)
            if self._listeners:
                bound = signature.bind(self, *args, **kwargs)
                bound.apply_defaults()
                self._notify(event_name, bound.arguments, stage_from)
            return result

        return inner

    return wrap


class VideoJobRepository:
    """Current cluster state plus append-only story/video generation history.

    story/script/video are tracked as independent dimensions (script_status,
    video_status) rather than one overloaded `status` string -- a script-
    generation failure and a render failure are different problems with
    different recovery paths, and conflating them as "VIDEO_FAILED" either
    way was actively misleading (a cluster that never got past
    SCRIPT_GENERATION showed the same status as one whose render crashed).
    `status`/`error_message`/`failed_at` are kept as a legacy alias --
    always mirroring the current script/video state -- since upload/publish
    code paths (mark_uploading, resume_pending, dashboard joins, etc.) still
    read them and splitting those out is a separate, lower-value change
    (published already has its own clean per-platform model, see
    ClusterPublicationRepository)."""

    # Observers of state transitions (e.g. the OBS workflow tracer). Class
    # level: every instance of this repository reports to the same listeners.
    _listeners = []

    @classmethod
    def add_listener(cls, listener):
        if listener not in cls._listeners:
            cls._listeners.append(listener)

    @classmethod
    def clear_listeners(cls):
        cls._listeners.clear()

    def _notify(self, event_name, arguments, stage_from):
        try:
            cluster_id = arguments["cluster_id"]
            current = self.collection.find_one({"cluster_id": cluster_id}) or {}
            generation_id = arguments.get("video_generation_id") or current.get(
                "video_generation_id"
            )
            stage = arguments.get("stage")
            if stage_from == "failed":
                stage = stage or current.get("current_stage")
            elif stage_from == "retry":
                stage = stage or "VIDEO_RENDERING"
            event = {
                "event": event_name,
                "cluster_id": cluster_id,
                "video_generation_id": generation_id,
                "stage": stage,
                "error": arguments.get("error_message"),
                "youtube_url": arguments.get("youtube_url"),
                "bump_attempt": lambda step: self.bump_trace_attempt(generation_id, step),
                "current_attempt": lambda step: self.trace_attempt(generation_id, step),
            }
            for listener in list(self._listeners):
                try:
                    listener(event)
                except Exception:
                    logger.debug("video job listener failed", exc_info=True)
        except Exception:
            logger.debug("video job notify failed", exc_info=True)

    def bump_trace_attempt(self, video_generation_id, step):
        """Attempt number for the next run of `step` in this generation,
        persisted so a restart or another thread continues the count."""
        doc = self.videos.find_one_and_update(
            {"video_generation_id": video_generation_id},
            {"$inc": {f"trace_attempts.{step}": 1}},
            return_document=True,
        )
        return ((doc or {}).get("trace_attempts") or {}).get(step, 1)

    def trace_attempt(self, video_generation_id, step):
        doc = self.videos.find_one(
            {"video_generation_id": video_generation_id}, {"trace_attempts": 1}
        )
        return ((doc or {}).get("trace_attempts") or {}).get(step, 1)

    def __init__(self, db):
        # Compatibility projection consumed by the existing dashboard/UI.
        self.collection = db.cluster_video_jobs
        self.stories = db.cluster_story_generations
        self.videos = db.cluster_video_generations

    @staticmethod
    def _now():
        return datetime.now(timezone.utc)

    def get(self, cluster_id):
        job = self.collection.find_one({"cluster_id": cluster_id})
        if job:
            job["story_generation_count"] = self.stories.count_documents(
                {"cluster_id": cluster_id}
            )
            job["script_generation_count"] = self.videos.count_documents(
                {"cluster_id": cluster_id, "script_snapshot": {"$exists": True}}
            )
            job["video_generation_count"] = self.videos.count_documents(
                {"cluster_id": cluster_id}
            )
            job["phase"] = self._derive_phase(job)
        return job

    @staticmethod
    def _derive_phase(job):
        """One human-facing label collapsing script_status/video_status (and
        the still-legacy upload/publish status) into a single value for
        simple UI badges -- computed fresh every read, never stored, so it
        can't drift from the fields it's derived from.

        Falls back to the legacy `status` wherever the new field is missing
        (a doc from before script_status/video_status existed, sitting idle
        with no new write yet to backfill them) -- imprecise for a legacy
        VIDEO_FAILED doc (can't tell script- from video-phase failure after
        the fact without the stage that was recorded at the time), but
        strictly better than mislabeling every such doc as "draft"."""
        legacy_status = job.get("status")
        if legacy_status == "PUBLISHED":
            return "published"
        if legacy_status == "UPLOAD_FAILED":
            return "upload_failed"
        if legacy_status == "UPLOADING":
            return "uploading"
        video_status = job.get("video_status")
        if video_status == "FAILED" or (video_status is None and legacy_status == "VIDEO_FAILED"):
            return "video_failed"
        if video_status == "READY" or (video_status is None and legacy_status == "VIDEO_READY"):
            return "video_ready"
        if video_status == "RENDERING":
            return "video_rendering"
        script_status = job.get("script_status")
        if script_status == "FAILED":
            return "script_failed"
        if script_status == "APPROVED":
            return "video_rendering"
        if script_status == "READY_FOR_REVIEW" or (script_status is None and legacy_status == "SCRIPT_READY"):
            return "script_review"
        if script_status == "GENERATING" or (script_status is None and legacy_status == "GENERATING"):
            return "script_generating"
        return "draft"

    def history(self, cluster_id):
        return {
            "stories": list(
                self.stories.find({"cluster_id": cluster_id}).sort("created_at", -1)
            ),
            "videos": list(
                self.videos.find({"cluster_id": cluster_id}).sort("created_at", -1)
            ),
        }

    def get_video_generation(self, cluster_id, video_generation_id):
        return self.videos.find_one(
            {"cluster_id": cluster_id, "video_generation_id": video_generation_id}
        )

    def record_script(self, cluster_id, script, video_generation_id=None):
        return self._set_video(
            cluster_id, {"script_snapshot": script}, video_generation_id
        )

    def set_seo_overrides(self, cluster_id, overrides):
        """Editor's manual title/description/tags; an empty dict clears them
        so upload falls back to the auto-generated metadata."""
        return self._set_video(cluster_id, {"seo_overrides": overrides or None})

    def set_thumbnail_override(self, cluster_id, override):
        """A regenerated thumbnail (url, text, style, ...); None clears it so
        upload falls back to the thumbnail vimo-ai produced."""
        return self._set_video(cluster_id, {"thumbnail_override": override})

    def _set(self, cluster_id, changes):
        now = self._now()
        self.collection.update_one(
            {"cluster_id": cluster_id},
            {
                "$set": {**changes, "updated_at": now},
                "$setOnInsert": {"cluster_id": cluster_id, "created_at": now},
            },
            upsert=True,
        )
        return self.get(cluster_id)

    def set_draft(self, cluster_id, story_plan_preview, editorial_plan=None):
        now = self._now()
        story_generation_id = f"story_{uuid.uuid4().hex}"
        story = {
            "story_generation_id": story_generation_id,
            "cluster_id": cluster_id,
            "status": "READY_FOR_REVIEW",
            "editorial_plan_id": (editorial_plan or {}).get("script_plan_id"),
            "fact_sheet_id": (editorial_plan or {}).get("fact_sheet_id"),
            "fact_sheet_revision": (editorial_plan or {}).get("fact_sheet_revision"),
            "editorial_plan_snapshot": editorial_plan,
            "story_plan_snapshot": story_plan_preview,
            "created_at": now,
            "updated_at": now,
        }
        self.stories.insert_one(story)
        return self._set(
            cluster_id,
            {
                "status": "DRAFT",
                "story_generation_id": story_generation_id,
                "story_generated_at": now,
                "story_plan_preview": story_plan_preview,
                # Surfaced at the top level (not just inside editorial_plan_
                # snapshot, which this response never includes) so the
                # editor's template dropdown can default to whichever
                # template this cluster's existing draft already used.
                "template_id": (editorial_plan or {}).get("template_id"),
            },
        )

    @staticmethod
    def new_video_generation_id():
        """Minted by the caller BEFORE creating the vimo-ai project and passed
        to set_generating, so the create call already carries this run's OBS
        workflow headers and vimo-ai's first stages land in the same run."""
        return f"video_{uuid.uuid4().hex}"

    @_emits("generating")
    def set_generating(
        self, cluster_id, project_id, story_plan_preview, video_generation_id=None
    ):
        now = self._now()
        current = self.collection.find_one({"cluster_id": cluster_id}) or {}
        story_generation_id = current.get("story_generation_id")
        if not story_generation_id:
            # Compatibility for callers that skipped preview.
            self.set_draft(cluster_id, story_plan_preview)
            current = self.collection.find_one({"cluster_id": cluster_id}) or {}
            story_generation_id = current.get("story_generation_id")
        video_generation_id = video_generation_id or self.new_video_generation_id()
        self.videos.insert_one(
            {
                "video_generation_id": video_generation_id,
                "cluster_id": cluster_id,
                "story_generation_id": story_generation_id,
                "vimo_project_id": project_id,
                "status": "GENERATING",
                "script_status": "GENERATING",
                "video_status": "NOT_STARTED",
                "story_plan_snapshot": story_plan_preview,
                "status_history": [{"status": "GENERATING", "at": now}],
                "created_at": now,
                "submitted_at": now,
                "updated_at": now,
            }
        )
        self.stories.update_one(
            {"story_generation_id": story_generation_id},
            {
                "$set": {"status": "SUBMITTED", "updated_at": now},
                "$addToSet": {"video_generation_ids": video_generation_id},
            },
        )
        job = self._set(
            cluster_id,
            {
                "status": "GENERATING",
                "video_generation_id": video_generation_id,
                "video_started_at": now,
                "vimo_project_id": project_id,
                "story_plan_preview": story_plan_preview,
                "error_message": None,
                "youtube_url": None,
                "upload_status": None,
                # A genuinely new submission -- the one point where video_status
                # (and any output from a prior generation) actually resets.
                # Retries/re-renders within a generation must NOT hit this path,
                # or a video-only retry would wipe a still-valid video_uri from
                # earlier in the same generation (see mark_retrying).
                "script_status": "GENERATING",
                "video_status": "NOT_STARTED",
                "script_ready_at": None,
                "script_approved_at": None,
                "script_failed_at": None,
                "script_error_message": None,
                "video_uri": None,
                "video_checksum": None,
                "video_file_size": None,
                "duration_seconds": None,
                "completed_at": None,
                "video_failed_at": None,
                "video_error_message": None,
            },
        )
        return job

    def _set_video(self, cluster_id, changes, video_generation_id=None, status=None):
        now = self._now()
        current = self.collection.find_one({"cluster_id": cluster_id}) or {}
        generation_id = video_generation_id or current.get("video_generation_id")
        if generation_id:
            update = {"$set": {**changes, "updated_at": now}}
            if status:
                update["$set"]["status"] = status
                update["$push"] = {"status_history": {"status": status, "at": now}}
            self.videos.update_one({"video_generation_id": generation_id}, update)
        # A late poll from an older attempt must not overwrite the current UI.
        if video_generation_id and current.get("video_generation_id") not in (
            None,
            video_generation_id,
        ):
            return self.get(cluster_id)
        return self._set(
            cluster_id, {**changes, **({"status": status} if status else {})}
        )

    def record_poll_progress(self, cluster_id, project, video_generation_id=None):
        return self._set_video(
            cluster_id,
            {
                "pipeline_status": project["status"],
                "current_stage": project.get("current_stage"),
                "stage_runs": project.get("stage_runs", []),
            },
            video_generation_id,
        )

    @_emits("video_ready")
    def mark_video_ready(self, cluster_id, output, video_generation_id=None):
        now = self._now()
        return self._set_video(
            cluster_id,
            {
                "video_uri": output["videoUri"],
                "video_checksum": output["contentHash"],
                "video_file_size": output["fileSize"],
                "duration_seconds": output["durationMs"] / 1000,
                "completed_at": now,
                "video_status": "READY",
                "video_failed_at": None,
                "video_error_message": None,
            },
            video_generation_id,
            "VIDEO_READY",
        )

    @_emits("script_ready")
    def mark_script_ready(self, cluster_id, video_generation_id=None):
        return self._set_video(
            cluster_id,
            {
                "error_message": None,
                "script_ready_at": self._now(),
                "script_status": "READY_FOR_REVIEW",
                "script_error_message": None,
            },
            video_generation_id,
            "SCRIPT_READY",
        )

    @_emits("script_approved")
    def mark_script_approved(self, cluster_id, video_generation_id=None):
        """Script approved (human or auto_publish's auto-approve) -- video
        rendering is about to start. Distinct from mark_retrying (re-render
        of an already-approved script, e.g. render-assemble after swapping
        images) so script_status correctly stays APPROVED across a later
        video-only retry instead of bouncing back through GENERATING."""
        return self._set_video(
            cluster_id,
            {
                "error_message": None,
                "script_approved_at": self._now(),
                "script_status": "APPROVED",
                "video_status": "RENDERING",
            },
            video_generation_id,
            "GENERATING",
        )

    def record_rendered_image_mapping(self, cluster_id, mapping_signature, mappings, video_generation_id=None):
        """Remembers which scene->image mapping the last successful
        render-assemble call actually submitted -- the signature (to
        recognize a later unchanged-selection call as a no-op instead of
        paying for another render) and the mapping itself (scene_id ->
        image_url pairs). The mapping is what get_image_candidates now shows
        as "current_image": vimo-ai's own media-plan reports the image under
        `asset.storageUri`, which is a local vimo-ai filesystem path, never
        browser-servable -- our own saved URLs are the only usable source.
        Only set once render-assemble actually runs; an editor's saved-but-
        not-yet-rendered draft (ScriptImageMappingRepository) intentionally
        doesn't show here until they submit it."""
        return self._set_video(
            cluster_id,
            {
                "rendered_image_mapping_signature": mapping_signature,
                "rendered_image_mapping": mappings,
            },
            video_generation_id,
        )

    @_emits("failed", "failed")
    def mark_video_failed(self, cluster_id, error_message, video_generation_id=None, stage=None):
        """stage: the vimo-ai PipelineStage that failed (e.g. from the poll
        response's current_stage), used to route the failure onto
        script_status vs video_status instead of the old single VIDEO_FAILED
        catch-all -- a SCRIPT_GENERATION failure before any render work
        started is a different problem than a render crash. Falls back to
        this job's own last-known current_stage when not given (e.g. an
        exception during polling, with no fresh project response to read a
        stage from); a job that never even got that far defaults to the
        script phase, since nothing beyond submission ever happened."""
        now = self._now()
        if stage is None:
            current = self.collection.find_one({"cluster_id": cluster_id}) or {}
            stage = current.get("current_stage")
        changes = {"error_message": error_message, "failed_at": now}
        if stage is None or stage in SCRIPT_PHASE_STAGES:
            changes.update(
                {
                    "script_status": "FAILED",
                    "script_failed_at": now,
                    "script_error_message": error_message,
                }
            )
        else:
            changes.update(
                {
                    "video_status": "FAILED",
                    "video_failed_at": now,
                    "video_error_message": error_message,
                }
            )
        return self._set_video(cluster_id, changes, video_generation_id, "VIDEO_FAILED")

    @_emits("retrying", "retry")
    def mark_retrying(self, cluster_id, stage=None, vimo_project_id=None):
        """Resumes generation for the given stage attempt. render-assemble
        and /video/rebuild always retry a video-phase stage (VIDEO_RENDERING
        specifically), so they can omit `stage` and get the video-phase
        default -- but /video/retry re-submits whatever `current_stage`
        actually failed, which can be SCRIPT_GENERATION itself. Without
        checking that, this used to always reset video_status to RENDERING
        and never touch script_status/script_error_message -- so retrying a
        script-phase failure left the stale script error on screen forever
        while falsely claiming the video was now rendering. video_uri from a
        still-valid prior render in this same generation is left alone
        either way until a new render succeeds (mark_video_ready) or fails
        (mark_video_failed) -- only a genuinely new submission
        (set_generating) clears it.

        vimo_project_id: render-assemble's response reports a DIFFERENT
        video_project_id than the one it was called with (confirmed
        empirically) -- vimo-ai creates a new tracking id per render-assemble
        call, distinct from the parent project used for script generation/
        approval. Passing it here updates the job so subsequent polling,
        retry/rebuild, and video streaming all target the project actually
        doing the rendering, instead of silently re-confirming a stale,
        already-completed older project's last output forever."""
        changes = {"error_message": None}
        if vimo_project_id:
            changes["vimo_project_id"] = vimo_project_id
        if stage is not None and stage in SCRIPT_PHASE_STAGES:
            changes.update(
                {
                    "script_status": "GENERATING",
                    "script_error_message": None,
                    "script_failed_at": None,
                    # Video-phase work is strictly downstream of the script --
                    # retrying SCRIPT_GENERATION means nothing past it has
                    # started yet in this attempt, regardless of what
                    # video_status happened to be left at before.
                    "video_status": "NOT_STARTED",
                }
            )
        else:
            changes.update(
                {
                    "video_status": "RENDERING",
                    "video_error_message": None,
                    "video_failed_at": None,
                }
            )
        return self._set_video(
            cluster_id,
            changes,
            status="GENERATING",
        )

    # video_generation_id names an older video from the history; left out, the
    # cluster's current one is meant.
    @_emits("uploading")
    def mark_uploading(self, cluster_id, video_generation_id=None):
        return self._set_video(
            cluster_id, {"error_message": None}, video_generation_id, "UPLOADING"
        )

    def record_upload_progress(self, cluster_id, status, video_generation_id=None):
        return self._set_video(
            cluster_id, {"upload_status": status}, video_generation_id
        )

    def link_upload_job(self, cluster_id, yb_job_id, video_generation_id=None):
        return self._set_video(
            cluster_id, {"yb_job_id": yb_job_id}, video_generation_id
        )

    @_emits("published")
    def mark_published(self, cluster_id, youtube_url, video_generation_id=None):
        return self._set_video(
            cluster_id,
            {"youtube_url": youtube_url, "published_at": self._now()},
            video_generation_id,
            "PUBLISHED",
        )

    @_emits("upload_failed")
    def mark_upload_failed(self, cluster_id, error_message, video_generation_id=None):
        return self._set_video(
            cluster_id,
            {"error_message": error_message},
            video_generation_id,
            "UPLOAD_FAILED",
        )

    def list_uploading_generations(self):
        return list(self.videos.find({"status": "UPLOADING"}))

    def list_published_between(self, start, end):
        """Videos uploaded to YouTube in [start, end) (naive UTC datetimes, as
        stored) that still have a Vimo project to build on -- the raw material
        of a weekly recap."""
        return list(
            self.collection.find(
                {
                    "upload_status": "PUBLISHED",
                    "video_status": "READY",
                    "vimo_project_id": {"$nin": [None, ""]},
                    "published_at": {"$gte": start, "$lt": end},
                }
            ).sort("published_at", 1)
        )

    def ensure_indexes(self):
        self.collection.create_index("cluster_id", unique=True)
        self.stories.create_index("story_generation_id", unique=True)
        self.stories.create_index([("cluster_id", 1), ("created_at", -1)])
        self.videos.create_index("video_generation_id", unique=True)
        self.videos.create_index("vimo_project_id", unique=True)
        self.videos.create_index([("cluster_id", 1), ("created_at", -1)])
        self.videos.create_index([("story_generation_id", 1), ("created_at", -1)])
