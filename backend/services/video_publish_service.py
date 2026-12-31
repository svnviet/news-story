"""Cluster -> vimo-ai video generation -> yb-integration YouTube upload,
as a callable service instead of HTTP route handlers.

Extracted from api/routes_video.py so the same create/poll/approve/upload
sequence can be driven either by a human (the dashboard's manual buttons,
still via routes_video.py) or autonomously (pipeline/auto_publish/worker.py,
which passes auto_approve=True to skip the human script-review pause)."""

import hashlib
import json
import logging
import threading
import uuid
from datetime import datetime, timezone

from pipeline.video import story_plan as story_plan_builder
from pipeline.video.fact_condenser import deterministic_metric_groups
from pipeline.video.youtube_metadata import (
    apply_seo_overrides,
    build_youtube_metadata,
    normalize_seo_overrides,
    merge_scene_timing,
    refresh_thumbnail_from_script,
    thumbnail_url_for,
    video_title_for,
)
from repositories.script_outline_case_repository import ScriptOutlineCaseRepository
from repositories import (
    ClusterImageCandidatesRepository,
    ClusterImageRepository,
    ClusterImageSelectionRepository,
    ClusterPublicationRepository,
    ScriptImageMappingRepository,
)
from services.facebook_publish_service import FacebookPublishService
from services.outline_feedback_service import OutlineFeedbackService
from services.video_errors import PublicationAlreadyExists, VideoNotReady
from services.video_workflow_tracer import run_context
from settings import Config
from settings.db import get_db
from settings.exceptions import ClusterNotFound


# Only templates promising more than a Shorts-length minimum (matches
# vimo-ai's "youtube_shorts_60s" naming) get the content-sufficiency gate
# in build_preview() below -- short-news's own min_seconds=15 is already
# so low that a single thin fact can legitimately fall under it (e.g. one
# 7-word confirmed fact ~= 3s at 2.2 wps), and that has always been allowed
# to render as a short video. Gating on this instead of a bare
# `recommended < min_seconds` for every template keeps that existing,
# already-thin-content behavior untouched while still blocking a
# long-form template (e.g. "long-news", min_seconds=180) from silently
# generating a far-too-short video.
LONG_FORM_MIN_SECONDS_THRESHOLD = 60

log = logging.getLogger("story_api.video_publish")


class VideoPublishService:
    def __init__(self, pipeline, db):
        self.pipeline = pipeline
        self.db = db
        self.jobs = pipeline.video_jobs
        self.vimo_client = pipeline.vimo_client
        self.youtube_client = pipeline.youtube_client
        self.publications = ClusterPublicationRepository(db)
        self.publications.ensure_indexes()
        self.facebook = FacebookPublishService(pipeline, self.publications)
        self.image_selections = ClusterImageSelectionRepository(db)
        self.image_selections.ensure_indexes()
        self.script_image_mappings = ScriptImageMappingRepository(db)
        self.script_image_mappings.ensure_indexes()
        self.image_candidates = ClusterImageCandidatesRepository(db)
        self.image_candidates.ensure_indexes()
        self.cluster_images = ClusterImageRepository(db)
        self.cluster_images.ensure_indexes()
        self.outline_feedback = OutlineFeedbackService(
            self.vimo_client, ScriptOutlineCaseRepository(get_db("ml"))
        )

    def _generate_script_plan(self, cluster_id, *, selected_fact_ids=None, template_id=None):
        fact_sheet = self.pipeline.facts.repository.get_latest(cluster_id)
        if not fact_sheet:
            return None
        template_id = template_id or "short-news"
        # force=True unconditionally: ScriptPlanRepository.find_existing()
        # caches by (fact_sheet_id, revision) alone, with no template_id in
        # the key -- without force, switching the dropdown from short-news
        # to long-news (or back) on the same cluster/fact-sheet-revision
        # would silently return whichever template was cached first,
        # ignoring the editor's actual choice. Safe to force here always:
        # this method is only ever reached from the human-driven manual
        # review flow -- pipeline/auto_publish/worker.py calls
        # self.pipeline.script_planner.generate() directly, never through
        # here, so this can't affect the autonomous schedule's own caching.
        if selected_fact_ids is None:
            return self.pipeline.script_planner.generate(
                fact_sheet, template_id=template_id, force=True
            )
        # Editor picked which facts to include (include/exclude only -- a
        # fact's sentence must stay a verbatim citation for
        # llm_fact_grounder.py's anti-hallucination guarantee to hold, so
        # this filters the pool ScriptPlanner scores from rather than
        # editing any fact's text).
        selected = set(selected_fact_ids)
        filtered_fact_sheet = {
            **fact_sheet,
            "confirmed_facts": [f for f in fact_sheet.get("confirmed_facts", []) if f["fact_id"] in selected],
            "single_source_facts": [f for f in fact_sheet.get("single_source_facts", []) if f["fact_id"] in selected],
        }
        return self.pipeline.script_planner.generate(
            filtered_fact_sheet, template_id=template_id, force=True
        )

    def build_preview(self, cluster_id, *, selected_fact_ids=None, template_id=None):
        """Step 7: build the StoryPlan and store it as a DRAFT. Mirrors
        routes_video.py::preview_story_plan.

        template_id is the editor's manual pick (e.g. "long-news") -- this
        method is only ever reached from the human-driven per-cluster
        review flow, never from pipeline/auto_publish/worker.py, so picking
        a longer template here can't affect the autonomous schedule."""
        cluster = self.pipeline.clusters.get(cluster_id)
        if not cluster:
            raise ClusterNotFound(cluster_id)
        script_plan = self._generate_script_plan(
            cluster_id, selected_fact_ids=selected_fact_ids, template_id=template_id
        )
        duration = (script_plan or {}).get("duration") or {}
        recommended_seconds = duration.get("recommended_seconds") or 0
        min_seconds = duration.get("min_seconds") or 0
        if min_seconds > LONG_FORM_MIN_SECONDS_THRESHOLD and recommended_seconds < min_seconds:
            # ScriptPlanner already computed recommended_seconds from the
            # facts actually selected (after max_items/duration-budget
            # trimming) -- comparing it against the template's own
            # min_seconds catches "not enough real content for this
            # template" without a separate fact-count heuristic. Blocks
            # before ever building a StoryPlan or calling vimo-ai.
            raise ValueError(
                f"Cluster chỉ đủ nội dung dựng khoảng {recommended_seconds}s, "
                f"chưa đạt tối thiểu {min_seconds}s của template "
                f'"{script_plan.get("template_id", template_id)}". Cần thêm '
                "bài nguồn/fact hoặc chọn template ngắn hơn."
            )
        # Deeper than the recommended_seconds check above: that's a raw
        # word-count estimate, which a thin fact pool rephrased across many
        # short sentences can clear on paper without the video having
        # enough distinct, substantive content per question (see
        # ScriptPlanner._evaluate_content_sufficiency). Only set for a
        # qa_blocks template with content_sufficiency.required: true
        # (e.g. qna-news.yaml) -- every other template leaves this None and
        # is unaffected.
        content_sufficiency = (script_plan or {}).get("content_sufficiency")
        if content_sufficiency and not content_sufficiency["sufficient"]:
            # Two independent reasons this can fail -- report whichever one
            # actually applies instead of always blaming per-question depth,
            # since a cluster can clear min_answerable_questions and still
            # fail require_multiple_related_events (a single standalone
            # cluster has no source_cluster_ids at all -- see
            # ScriptPlanner._evaluate_content_sufficiency).
            if (
                content_sufficiency.get("require_multiple_related_events")
                and content_sufficiency.get("related_event_count", 0) < 2
            ):
                raise ValueError(
                    f"Cluster chỉ gồm {content_sufficiency['related_event_count']} sự kiện gốc, "
                    f"chưa đủ để dựng template \"{script_plan.get('template_id', template_id)}\" "
                    "(cần một cluster group đã merge từ ít nhất 2 cluster liên quan). "
                    "Hãy duyệt một cluster group thay vì một cluster đơn lẻ."
                )
            deep_count = len(content_sufficiency["deep_answerable_questions"])
            raise ValueError(
                f"Cluster chỉ trả lời đủ sâu {deep_count}/"
                f'{content_sufficiency["min_answerable_questions"]} câu hỏi '
                f"cần thiết cho template \"{script_plan.get('template_id', template_id)}\" "
                f'(mỗi câu hỏi cần tối thiểu {content_sufficiency["min_words_per_answerable_question"]} '
                "từ nội dung thực, không tính câu hỏi chưa có lời giải). Cần thêm "
                "bài nguồn/fact hoặc chọn template ngắn hơn."
            )
        saved_selection = self.image_selections.get(cluster_id)
        manual_image_urls = (
            [item["image_url"] for item in saved_selection["selections"]]
            if saved_selection
            else None
        )
        plan = story_plan_builder.build_story_plan(
            self.db,
            cluster,
            script_plan,
            manual_image_urls,
            metric_grouper=(
                deterministic_metric_groups if Config.CONDENSE_STORY_PLAN_METRICS else None
            ),
        )
        estimate = self._vimo_feasibility_estimate(plan["story_plan"])
        if estimate and not estimate["feasible"]:
            shortfall = estimate.get("shortfall_seconds")
            raise ValueError(
                "vimo-ai ước tính kịch bản chỉ đủ nội dung thực cho khoảng "
                f'{estimate["achievable_duration_seconds"]:.0f}s'
                + (f", thiếu khoảng {shortfall:.0f}s" if shortfall is not None else "")
                + f' so với target_duration_seconds của template "'
                f'{script_plan.get("template_id", template_id)}". Cần thêm '
                "bài nguồn/fact hoặc chọn template ngắn hơn."
            )
        return self.jobs.set_draft(cluster_id, plan, script_plan)

    def _vimo_feasibility_estimate(self, story_plan):
        """Best-effort pre-check against vimo-ai's POST
        /v1/story-plans/estimate (stateless, no LLM/TTS call, no cost --
        see docs/vimo-ai-integration-notes.md). feasible=False previews
        the exact duration-match check vimo-ai's own SCRIPT_GENERATION/
        validateScript() would otherwise fail on later, so this rejects
        before wasting a real generation attempt. Never raises on its
        own: an unreachable vimo-ai, or one that hasn't shipped this
        endpoint yet, must not block the existing local checks above --
        same fail-open precedent as
        ScriptPlanner._effective_words_per_second. The local min_seconds/
        content_sufficiency checks above stay the primary, always-on
        gate; this is a secondary check layered on top of them."""
        if not self.vimo_client:
            return None
        try:
            return self.vimo_client.estimate_story_plan(story_plan)
        except Exception:
            log.warning(
                "build_preview: vimo-ai story-plan estimate failed", exc_info=True
            )
            return None

    def submit(self, cluster_id, *, auto_approve=False):
        """Step 8: submit the StoryPlan to vimo-ai and start polling it in
        the background. auto_approve=True keeps driving the job through
        script approval on its own once vimo-ai reports SCRIPT_READY,
        instead of stopping there for a human to approve -- see
        pipeline/auto_publish/worker.py."""
        if not self.pipeline.clusters.get(cluster_id):
            raise ClusterNotFound(cluster_id)
        existing_job = self.jobs.get(cluster_id)
        plan = (existing_job or {}).get("story_plan_preview")
        if not plan:
            job = self.build_preview(cluster_id)
            plan = job["story_plan_preview"]
        # Bind idempotency to the reviewed StoryPlan snapshot, not just the
        # cluster -- a new Editorial Plan must not collide with a stale
        # cached response for the old one.
        plan_hash = hashlib.sha256(
            json.dumps(
                plan, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        ).hexdigest()[:16]
        story_generation_id = (self.jobs.get(cluster_id) or {}).get(
            "story_generation_id"
        ) or "legacy"
        # vimo-ai's create-video-project endpoint rejects an unrecognized
        # "resolution" key outright (confirmed live: 400 UNRECOGNIZED_KEYS)
        # -- resolution only applies at the render step (render_assemble
        # below). `plan` itself (with resolution, when the template set
        # one) is still what gets stored as story_plan_preview via
        # set_generating, so render-assemble can read it back later.
        # Run id first, so the create call carries this run's OBS workflow
        # headers and vimo-ai reports its first stages into the same run.
        video_generation_id = self.jobs.new_video_generation_id()
        with run_context(video_generation_id):
            created = self.vimo_client.create_video_project(
                {"story_plan": plan["story_plan"]},
                idempotency_key=f"story-intelligence:{cluster_id}:{story_generation_id}:{plan_hash}",
            )
        project_id = created["video_project_id"]
        job = self.jobs.set_generating(
            cluster_id, project_id, plan, video_generation_id=video_generation_id
        )
        threading.Thread(
            target=self._run_poll,
            args=(cluster_id, project_id, job["video_generation_id"], auto_approve),
            daemon=True,
        ).start()
        return job

    # cluster_ids with a live poll thread in this process. Class-level so the
    # route-facing publisher and the worker loop's one see the same set.
    _polling = set()
    _polling_lock = threading.Lock()

    def _run_poll(
        self, cluster_id, project_id, video_generation_id, auto_approve=False
    ):
        with self._polling_lock:
            if cluster_id in self._polling:
                return
            self._polling.add(cluster_id)
        try:
            with run_context(video_generation_id):
                self._poll_and_finalize(
                    cluster_id, project_id, video_generation_id, auto_approve
                )
        finally:
            with self._polling_lock:
                self._polling.discard(cluster_id)

    def _poll_and_finalize(
        self, cluster_id, project_id, video_generation_id, auto_approve
    ):
        try:
            project = self.vimo_client.poll_video_project(
                project_id,
                lambda p: self.jobs.record_poll_progress(
                    cluster_id, p, video_generation_id
                ),
            )
            if project["status"] == "COMPLETED":
                # See refresh_thumbnail_from_script's docstring -- the one
                # script read below (AWAITING_APPROVAL_STATUSES branch) is
                # too early to see a thumbnail vimo-ai only fills in after
                # TIMELINE_ASSEMBLY, which is guaranteed to have run by now.
                refresh_thumbnail_from_script(
                    self.vimo_client, self.jobs, cluster_id, project_id, video_generation_id
                )
                output = self.vimo_client.get_video_project_output(project_id)
                # Re-fetch: refresh_thumbnail_from_script may have just
                # written a newer script_snapshot, and merge_scene_timing
                # must build on that, not a stale copy, or its own write
                # would silently undo the thumbnail refresh.
                latest_job = self.jobs.get(cluster_id)
                merge_scene_timing(
                    self.jobs,
                    cluster_id,
                    video_generation_id,
                    latest_job.get("script_snapshot"),
                    output,
                )
                self.jobs.mark_video_ready(cluster_id, output, video_generation_id)
            elif project[
                "status"
            ] in self.vimo_client.AWAITING_APPROVAL_STATUSES and not project.get(
                "script_approved"
            ):
                script = self.vimo_client.get_script(project_id)
                if script:
                    self.jobs.record_script(cluster_id, script, video_generation_id)
                self.jobs.mark_script_ready(cluster_id, video_generation_id)
                preview = (self.jobs.get(cluster_id) or {}).get("story_plan_preview") or {}
                self.outline_feedback.collect(cluster_id, project_id, preview.get("story_plan"))
                if auto_approve:
                    self._approve(cluster_id, continue_inline=True)
            else:
                self.jobs.mark_video_failed(
                    cluster_id,
                    project.get("failure_message") or f"status={project['status']}",
                    video_generation_id,
                    stage=project.get("current_stage"),
                )
        except TimeoutError:
            # Poll window elapsed but vimo-ai is still working (a long render
            # outlives it): leave the job GENERATING; reconcile_generating
            # re-attaches a poller, and fails it only past the hard ceiling.
            pass
        except Exception as exc:
            self.jobs.mark_video_failed(cluster_id, str(exc), video_generation_id)

    def reconcile_generating(self, max_age_seconds, now=None):
        """Periodic safety net (auto-publish worker tick): any GENERATING job
        with a vimo-ai project but no live poller here gets one re-attached,
        so a render longer than one poll window is still collected. A job
        older than ``max_age_seconds`` is failed instead of polled forever.
        Returns {"reattached": n, "failed": n}."""
        now = now or datetime.now(timezone.utc)
        counts = {"reattached": 0, "failed": 0}
        for job in self.jobs.collection.find({"status": "GENERATING"}):
            cluster_id = job["cluster_id"]
            project_id = job.get("vimo_project_id")
            if not project_id:
                continue
            with self._polling_lock:
                if cluster_id in self._polling:
                    continue
            started = job.get("video_started_at") or job.get("created_at")
            if started is not None and started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            if started is not None and (now - started).total_seconds() > max_age_seconds:
                self.jobs.mark_video_failed(
                    cluster_id,
                    f"video-project {project_id} still not finished after {max_age_seconds}s",
                    job.get("video_generation_id"),
                )
                counts["failed"] += 1
                continue
            self.continue_polling(cluster_id, project_id, job.get("video_generation_id"))
            counts["reattached"] += 1
        return counts

    def with_publications(self, cluster_id, generations: list[dict]) -> list[dict]:
        """Adds to each history video the channel it was (being) uploaded to."""
        by_generation = {
            row.get("video_generation_id"): row
            for row in self.publications.list_for_cluster(cluster_id)
            if row.get("platform") == "youtube"
        }
        for generation in generations:
            row = by_generation.get(generation.get("video_generation_id"))
            generation["publication"] = row and {
                "channel_id": row.get("destination_id"),
                "status": row.get("status"),
                "url": row.get("public_url"),
                "error": row.get("last_error"),
            }
        return generations

    def sync_generation(self, generation: dict) -> dict:
        """Brings an unfinished generation in the history up to date from
        vimo-ai, when it is read. Only the cluster's current job has a poller
        (and reconcile_generating behind it), so any other GENERATING record --
        one attached by hand, or superseded mid-render -- would never change.
        Best-effort: on any error the stored record is returned as it was."""
        cluster_id = generation["cluster_id"]
        generation_id = generation["video_generation_id"]
        project_id = generation.get("vimo_project_id")
        if generation.get("status") != "GENERATING" or not project_id:
            return generation
        job = self.jobs.get(cluster_id)
        if not job or job.get("video_generation_id") == generation_id:
            return generation
        try:
            project = self.vimo_client.get_video_project(project_id)
            self.jobs.record_poll_progress(cluster_id, project, generation_id)
            if project["status"] == "COMPLETED":
                output = self.vimo_client.get_video_project_output(project_id)
                script = self.vimo_client.get_script(project_id)
                if script:
                    self.jobs.record_script(cluster_id, script, generation_id)
                    merge_scene_timing(
                        self.jobs, cluster_id, generation_id, script, output
                    )
                self.jobs.mark_video_ready(cluster_id, output, generation_id)
            elif project["status"] in ("FAILED", "CANCELLED"):
                self.jobs.mark_video_failed(
                    cluster_id,
                    project.get("failure_message") or f"status={project['status']}",
                    generation_id,
                    stage=project.get("current_stage"),
                )
        except Exception:
            log.warning(
                "sync_generation failed for cluster=%s generation=%s",
                cluster_id, generation_id, exc_info=True,
            )
        return self.jobs.get_video_generation(cluster_id, generation_id)

    def continue_polling(
        self, cluster_id, project_id, video_generation_id, *, auto_approve=False
    ):
        """Resumes background polling after an out-of-band state change on
        vimo-ai's side (e.g. routes_video.py::retry_video's
        retry_video_project call) that this service didn't itself trigger,
        so there's no existing poll thread already covering it."""
        threading.Thread(
            target=self._run_poll,
            args=(cluster_id, project_id, video_generation_id, auto_approve),
            daemon=True,
        ).start()

    def approve_script(self, cluster_id):
        """Human-triggered approval -- mirrors routes_video.py::approve_script.
        Continues polling in a new background thread."""
        return self._approve(cluster_id, continue_inline=False)

    @staticmethod
    def _default_scene_keywords(scene):
        """The image-search query vimo-ai's own script generation already
        computed for this scene (subject + LLM visual_intent keywords) --
        the starting point shown to the editor in get_image_candidates,
        before they optionally override it via search_images."""
        return " ".join(
            [scene["visual_intent"]["subject"], *scene["visual_intent"]["keywords"]]
        )

    @staticmethod
    def _serialize_candidate(image):
        # author/license_url/width/height are only present when vimo-ai's
        # IMAGE_PROVIDER_MODE=free (Pexels/Pixabay/Wikimedia Commons) --
        # None for google/fake candidates. Surfaced so the reviewer can see
        # who to credit before picking a real stock photo.
        return {
            "url": image["url"],
            "provider": image.get("provider"),
            "source_article_url": image.get("sourceArticleUrl"),
            "license_status": image.get("licenseStatus"),
            "license_url": image.get("licenseUrl"),
            "author": image.get("author"),
            "width": image.get("width"),
            "height": image.get("height"),
        }

    def _require_vimo_project(self, cluster_id):
        job = self.jobs.get(cluster_id)
        if not job or not job.get("vimo_project_id"):
            raise VideoNotReady("Video project not found")
        return job["vimo_project_id"]

    def _media_plan_image_by_scene(self, project_id):
        """scene_id -> {"url": ...} for whatever image vimo-ai's own
        IMAGE_ACQUISITION stage actually assigned to that scene (GET
        /video-projects/:id/media-plan), read from asset.originalUrl --
        the asset's public source-article/stock URL. NOT asset.storageUri,
        which is a path on vimo-ai's own render machine (e.g.
        "C:\\Users\\viet\\Vimo-ai\\artifacts\\images\\...") and is never
        browser-servable. Confirmed live 2026-10-16 that originalUrl is
        populated for every asset vimo-ai hands back, regardless of
        provider. Empty before IMAGE_ACQUISITION has run for this project
        (get_media_plan returns None) -- not an error, just nothing to
        show yet."""
        media_plan = self.vimo_client.get_media_plan(project_id)
        if not media_plan:
            return {}
        by_scene = {}
        for assignment in media_plan.get("assignments") or []:
            scene_id = (assignment.get("scene") or {}).get("sceneId")
            url = (assignment.get("asset") or {}).get("originalUrl")
            if scene_id and url:
                by_scene[scene_id] = {"url": url}
        return by_scene

    def _cluster_image_pool(self, cluster_id):
        """Images already collected for this cluster from its own member
        articles (ClusterImageCollector, run at clustering time) -- offered
        as a third pick alongside the current image and vimo-ai's web
        search, since a photo from the cluster's own source articles is
        often more on-topic than a fresh generic search result. Excludes
        only images an editor has explicitly rejected; unlike candidates/
        current_image this never calls vimo-ai, so it's always fetched
        fresh (not part of the image_candidates cache below).

        Group-aware: resolve_image_cluster_ids falls back to a
        materialized group's member clusters, since GroupMaterializer
        never re-keys their cluster_images rows onto the group's own
        synthetic cluster_id."""
        cluster = self.pipeline.clusters.get(cluster_id)
        image_cluster_ids = self.cluster_images.resolve_image_cluster_ids(
            cluster, cluster_id
        )
        return [
            {"url": image["image_url"], "description": image.get("description")}
            for image in self.cluster_images.list_for_cluster_many(image_cluster_ids)
            if image.get("usage_status") != "rejected"
        ]

    @staticmethod
    def _thumbnail_info(job):
        """What vimo-ai picked for this video's thumbnail, for the image
        review page: thumbnail_text / thumbnail_image_id come from the
        script snapshot (vimo-ai's GET :id/script), image_url resolves
        thumbnail_image_id -- "<source_id>:<index into that source's
        image_urls>" -- to the actual source image in the job's own story
        plan, and thumbnail_url is the finished thumbnail vimo-ai returned
        (thumbnail_image_url, see youtube_metadata.thumbnail_url_for) --
        the same URL that's sent to YouTube. Every field is None when it doesn't
        exist yet or can't be resolved, never an error: the page just shows
        an empty state."""
        script = job.get("script_snapshot") or {}
        image_id = script.get("thumbnail_image_id")
        image_url = None
        if image_id and ":" in image_id:
            source_id, _, index = image_id.rpartition(":")
            plan = (job.get("story_plan_preview") or {}).get("story_plan") or {}
            for source in plan.get("image_sources") or plan.get("sources") or []:
                if source.get("source_id") == source_id and index.isdigit():
                    urls = source.get("image_urls") or []
                    if int(index) < len(urls):
                        image_url = urls[int(index)]
                    break
        return {
            "text": script.get("thumbnail_text"),
            "image_id": image_id,
            "image_url": image_url,
            "thumbnail_url": thumbnail_url_for(job),
        }

    def lookup_by_youtube_video_id(self, youtube_video_id):
        """Which cluster/video generation published this YouTube video.
        `editable` is True only for the cluster's *current* generation: the
        SEO/thumbnail routes act on the cluster's current job (its
        yb_job_id), so a video from an older, since-regenerated generation
        can't be edited through them."""
        results = []
        for publication in self.publications.find_by_external_post_id(youtube_video_id):
            job = self.jobs.get(publication["cluster_id"]) or {}
            results.append(
                {
                    "cluster_id": publication["cluster_id"],
                    "platform": publication.get("platform"),
                    "video_generation_id": publication.get("video_generation_id"),
                    "yb_job_id": publication.get("upload_job_id"),
                    "vimo_project_id": job.get("vimo_project_id"),
                    "channel_id": publication.get("destination_id"),
                    "public_url": publication.get("public_url"),
                    "published_at": publication.get("published_at"),
                    "editable": bool(
                        job.get("status") == "PUBLISHED"
                        and job.get("video_generation_id")
                        == publication.get("video_generation_id")
                    ),
                }
            )
        return results

    def get_thumbnail(self, cluster_id):
        job = self.jobs.get(cluster_id)
        if not job:
            raise VideoNotReady("Cluster chưa có video job")
        return {
            **self._thumbnail_info(job),
            "override": job.get("thumbnail_override"),
        }

    def regenerate_thumbnail(
        self,
        cluster_id,
        *,
        text=None,
        background_image_url=None,
        style=None,
        width=None,
        height=None,
        badge_text=None,
        footer_text=None,
    ):
        """Re-renders the thumbnail through the thumbnail service and makes
        upload() use it instead of vimo-ai's. text/background default to
        what vimo-ai picked (thumbnail_text and its source image), so a
        caller can change only the headline, only the photo, or both. Normally
        applies to the upload -- and, for an already-published video, is also
        pushed to YouTube through yb-integration (see below)."""
        job = self.jobs.get(cluster_id)
        if not job:
            raise VideoNotReady("Cluster chưa có video job")
        published = job.get("status") == "PUBLISHED"
        if job.get("status") == "UPLOADING" or (published and not job.get("yb_job_id")):
            raise VideoNotReady("Video đang được đăng, chưa đổi thumbnail được")
        default = self._thumbnail_info(job)
        text = (text if text is not None else default["text"] or "").strip()
        background_image_url = background_image_url or default["image_url"]
        if not text:
            raise ValueError("Thiếu text cho thumbnail")
        if len(text) > 500:
            raise ValueError("Text thumbnail tối đa 500 ký tự")
        if not background_image_url:
            raise ValueError("Thiếu ảnh nền (background_image_url)")
        if style not in (None, "banner", "caption"):
            raise ValueError("style phải là banner hoặc caption")
        if (width is None) != (height is None):
            raise ValueError("width và height phải đi cùng nhau")
        image, content_type = self.pipeline.thumbnail_client.download_background(
            background_image_url
        )
        rendered = self.pipeline.thumbnail_client.create(
            image,
            text,
            content_type=content_type,
            style=style,
            width=width,
            height=height,
            badge_text=badge_text,
            footer_text=footer_text,
        )
        youtube_result = None
        if published:
            # Raises (yb-integration's 403 CHANNEL_NOT_VERIFIED, 422, 502...)
            # before anything is saved, so a failed push leaves no override
            # claiming a thumbnail YouTube never got.
            youtube_result = self.youtube_client.set_thumbnail(
                job["yb_job_id"], rendered["image_url"]
            )
        self.jobs.set_thumbnail_override(
            cluster_id,
            {
                "thumbnail_url": rendered["image_url"],
                "image_id": rendered["image_id"],
                "text": text,
                "background_image_url": background_image_url,
                "style": style or "banner",
                "lines": rendered.get("lines"),
                "created_at": datetime.now(timezone.utc),
            },
        )
        return {**self.get_thumbnail(cluster_id), "youtube": youtube_result}

    def reset_thumbnail(self, cluster_id):
        job = self.jobs.get(cluster_id)
        if not job:
            raise VideoNotReady("Cluster chưa có video job")
        self.jobs.set_thumbnail_override(cluster_id, None)
        return self.get_thumbnail(cluster_id)

    def get_image_candidates(self, cluster_id):
        """Old vs. new candidate images per scene, for the "Tạo video chi
        tiết" manual review page. current_image is, in priority order:
        (1) rendered_image_mapping -- the scene->image_url pairs an editor
        actually submitted via the *last successful render-assemble call*,
        recorded by record_rendered_image_mapping; (2) vimo-ai's own media
        plan (see _media_plan_image_by_scene) -- whatever image
        IMAGE_ACQUISITION actually assigned to that scene, read from
        asset.originalUrl (a public source-article/stock URL), never
        asset.storageUri (a local path on vimo-ai's render machine, never
        browser-servable). (2) is what shows for the vast majority of
        clusters -- the auto-publish pipeline never calls render-assemble at
        all, so only a cluster that went through manual image review and was
        explicitly re-rendered ever has (1). current_image is None only when
        neither exists yet (video hasn't reached IMAGE_ACQUISITION). Computed
        fresh on every call, never part of the cache below -- cheap, and a
        page loaded before IMAGE_ACQUISITION assigned anything must pick up
        the real assignment on a later reload of the same vimo_project_id
        rather than keep serving the None it saw the first time. candidates
        come from vimo-ai's search-only image-search endpoint,
        independent of whatever IMAGE_ACQUISITION already picked -- cached
        in image_candidates after the first call per vimo_project_id so
        reopening/reloading this page doesn't re-run (and re-cost) the same
        search every time; only search_images ("Tìm ảnh", an explicit
        re-search) hits vimo-ai again after that. keywords is the editable
        starting query the editor can tweak and resend via search_images.
        cluster_images (see _cluster_image_pool) is a third, cluster-wide
        pool -- not part of this cache, always current."""
        job = self.jobs.get(cluster_id)
        if not job or not job.get("vimo_project_id"):
            raise VideoNotReady("Video project not found")
        project_id = job["vimo_project_id"]
        current_by_scene = {
            mapping["scene_id"]: {"url": mapping["image_url"]}
            for mapping in (job.get("rendered_image_mapping") or [])
        }
        assigned_by_scene = self._media_plan_image_by_scene(project_id)
        cluster_images = self._cluster_image_pool(cluster_id)
        cached = self.image_candidates.get(cluster_id, project_id)
        if cached:
            log.info(
                "image_candidates[cluster=%s project=%s]: served from cache "
                "(cached_at=%s), no vimo-ai call",
                cluster_id, project_id, cached.get("updated_at"),
            )
            scenes = cached["scenes"]
        else:
            log.info(
                "image_candidates[cluster=%s project=%s]: no cache -- calling "
                "vimo-ai search_scene_images",
                cluster_id, project_id,
            )
            # Local-first, same reasoning/pattern as routes_video.py's
            # get_generated_script: script_snapshot is already durably saved
            # (record_script, called the moment SCRIPT_GENERATION first
            # succeeds) -- calling vimo-ai live here is also actively wrong
            # once a render-assemble has swapped vimo_project_id to its own
            # returned id (see mark_retrying's vimo_project_id param): that
            # id was never the one SCRIPT_GENERATION ran on, so
            # get_script(project_id) 404s on it even though the script
            # itself hasn't changed.
            script = job.get("script_snapshot") or self.vimo_client.get_script(project_id)
            if not script:
                raise VideoNotReady("Generated script not ready")
            search_result = self.vimo_client.search_scene_images(
                [
                    {
                        "sceneId": scene["scene_id"],
                        "imageDescription": self._default_scene_keywords(scene),
                    }
                    for scene in script["scenes"]
                ]
            )
            candidates_by_scene = {
                entry["sceneId"]: entry["images"] for entry in search_result["scenes"]
            }
            scenes = [
                {
                    "scene_id": scene["scene_id"],
                    "headline": scene["headline"],
                    "narration": scene["narration"],
                    "keywords": self._default_scene_keywords(scene),
                    "candidates": [
                        self._serialize_candidate(image)
                        for image in candidates_by_scene.get(scene["scene_id"], [])
                    ],
                }
                for scene in script["scenes"]
            ]
            self.image_candidates.save(cluster_id, project_id, scenes)
            log.info(
                "image_candidates[cluster=%s project=%s]: fetched %d scene(s) from "
                "vimo-ai and cached",
                cluster_id, project_id, len(scenes),
            )
        return {
            "cluster_id": cluster_id,
            "cluster_images": cluster_images,
            "thumbnail": self._thumbnail_info(job),
            # current_image is deliberately computed here, outside the cache
            # above (and never stored in it) -- unlike the search candidates,
            # it's cheap to recompute and must never go stale: a page loaded
            # before IMAGE_ACQUISITION assigned anything, then reloaded after,
            # needs to pick up the now-available assignment on this same
            # cached vimo_project_id, not keep serving the None it saw the
            # first time.
            "scenes": [
                {
                    **scene,
                    "current_image": current_by_scene.get(scene["scene_id"])
                    or assigned_by_scene.get(scene["scene_id"]),
                }
                for scene in scenes
            ],
        }

    def search_images(self, cluster_id, keywords_by_scene: dict[str, str]):
        """Re-runs vimo-ai's search-only image-search endpoint with the
        editor's own edited keywords instead of the script's default
        visual_intent query (see get_image_candidates/_default_scene_keywords)
        -- the "Tìm ảnh" button on the "Tạo video chi tiết" manual review
        page. Doesn't touch current_image/media plan/script -- callers
        already have those from get_image_candidates and only need fresh
        candidates for the scenes they edited. Also updates image_candidates'
        cache for just these scenes, so the next get_image_candidates reload
        reflects the re-search instead of serving the original stale ones."""
        project_id = self._require_vimo_project(cluster_id)
        scenes = [
            {"sceneId": scene_id, "imageDescription": keywords.strip()}
            for scene_id, keywords in keywords_by_scene.items()
            if keywords.strip()
        ]
        if not scenes:
            raise ValueError("No scenes with non-empty keywords to search")
        log.info(
            "search_images[cluster=%s project=%s]: forced vimo-ai call for "
            "scene(s) %s (editor-provided keywords, bypasses cache)",
            cluster_id, project_id, [s["sceneId"] for s in scenes],
        )
        search_result = self.vimo_client.search_scene_images(scenes)
        candidates_by_scene = {
            entry["sceneId"]: [
                self._serialize_candidate(image) for image in entry["images"]
            ]
            for entry in search_result["scenes"]
        }
        self.image_candidates.update_scenes(cluster_id, project_id, candidates_by_scene)
        return {
            "cluster_id": cluster_id,
            "scenes": [
                {"scene_id": scene_id, "candidates": candidates}
                for scene_id, candidates in candidates_by_scene.items()
            ],
        }

    def save_image_selection(self, cluster_id, selections: list[dict]):
        """Persists the editor's per-scene image picks from the "Tạo video
        chi tiết" review page (ImageMapping.tsx's "Lưu lựa chọn" button).

        The cluster-level record remains a reusable input hint for a future
        StoryPlan. This action additionally writes a project-scoped mapping
        row for every selected script scene, so the exact manual review can
        be recovered without confusing it with a later regenerated script.
        It deliberately does not yet mutate Vimo's media plan."""
        if not self.pipeline.clusters.get(cluster_id):
            raise ClusterNotFound(cluster_id)
        job = self.jobs.get(cluster_id)
        if not job or not job.get("vimo_project_id"):
            raise VideoNotReady("Video project not found")
        script = job.get("script_snapshot")
        if not script:
            raise VideoNotReady("Generated script not ready")

        scene_ids = [selection["scene_id"] for selection in selections]
        if len(scene_ids) != len(set(scene_ids)):
            raise ValueError("Only one image can be selected for each script scene")
        valid_scene_ids = {scene["scene_id"] for scene in script.get("scenes", [])}
        unknown_scene_ids = set(scene_ids) - valid_scene_ids
        if unknown_scene_ids:
            raise ValueError(
                f"Unknown scene_id for the current script: {', '.join(sorted(unknown_scene_ids))}"
            )

        mappings = self.script_image_mappings.replace_for_script(
            cluster_id=cluster_id,
            vimo_project_id=job["vimo_project_id"],
            video_generation_id=job.get("video_generation_id"),
            script=script,
            selections=selections,
        )
        saved = self.image_selections.save(cluster_id, selections)
        return {**saved, "script_image_mapping_count": len(mappings)}

    def get_image_selection(self, cluster_id):
        return self.image_selections.get(cluster_id)

    @staticmethod
    def _image_mapping_signature(mappings):
        """Stable fingerprint of the current scene_id -> image_url mapping,
        so a later render-assemble call can tell whether the editor actually
        changed anything since the last one that was submitted to Vimo."""
        payload = sorted((mapping["scene_id"], mapping["image_url"]) for mapping in mappings)
        return hashlib.sha256(
            json.dumps(payload, ensure_ascii=False).encode("utf-8")
        ).hexdigest()

    def render_assemble_from_saved_image_selections(self, cluster_id):
        """Ask Vimo to render the current reviewed script with its saved,
        project-scoped image mappings.

        Safe to call again even after a video already exists for this
        cluster (status VIDEO_READY/PUBLISHED/etc.) -- editors come back to
        this page to swap out images on an already-completed video, not
        just once right after script generation. If the saved mapping is
        byte-for-byte the same one already submitted for the last render,
        this is a no-op (nothing changed, no reason to pay for another
        render). Only an actual image change triggers a fresh render, which
        reuses the same vimo_project_id/video_generation_id, so once it
        completes it becomes the cluster's current video and its existing
        entry in the generation history (see get_generation_history) is what
        gets updated -- not a separate new entry.
        """
        job = self.jobs.get(cluster_id)
        if not job or not job.get("vimo_project_id"):
            raise VideoNotReady("Video project not found")
        if not job.get("script_snapshot"):
            raise VideoNotReady("Generated script not ready")
        if (
            job.get("script_status") == "GENERATING"
            or job.get("video_status") == "RENDERING"
            # Legacy fallback for a job predating script_status/video_status
            # (still just "GENERATING" either way) that hasn't had a new
            # write to backfill them yet.
            or job.get("status") in ("GENERATING", "UPLOADING")
        ):
            raise VideoNotReady("A generation or upload is already in progress")
        mappings = self.script_image_mappings.list_for_project(job["vimo_project_id"])
        if not mappings:
            raise VideoNotReady("No saved image selections for the current script")

        # vimo-ai's render-assemble contract requires 100% scene coverage --
        # no partial mapping, no automatic fallback to IMAGE_ACQUISITION's
        # candidate for a scene the editor left unmapped. Catch this here
        # instead of letting it round-trip to vimo-ai and come back as a 409:
        # missing scenes are a client-visible mistake (editor didn't select
        # an image for every scene yet), not something worth a network call.
        required_scene_ids = {
            scene["scene_id"] for scene in job["script_snapshot"].get("scenes", [])
        }
        mapped_scene_ids = {mapping["scene_id"] for mapping in mappings}
        missing_scene_ids = required_scene_ids - mapped_scene_ids
        if missing_scene_ids:
            raise ValueError(
                "Missing image selection for scene(s): "
                f"{', '.join(sorted(missing_scene_ids))}"
            )

        mapping_signature = self._image_mapping_signature(mappings)
        if job.get("rendered_image_mapping_signature") == mapping_signature:
            return {"job": job, "rendered": False}

        # Same template-sourced resolution as create_video_project (see
        # story_plan.py::build_story_plan) -- carried on story_plan_preview
        # rather than re-derived here, so a re-render matches whatever
        # resolution the project was actually created with.
        resolution = (job.get("story_plan_preview") or {}).get("resolution")
        render_request = {
            "script_version": job["script_snapshot"]["version"],
            "scene_images": [
                {"scene_id": mapping["scene_id"], "image_url": mapping["image_url"]}
                for mapping in mappings
            ],
        }
        if resolution:
            render_request["resolution"] = resolution

        with run_context(job.get("video_generation_id")):
            response = self.vimo_client.render_assemble(
                job["vimo_project_id"],
                render_request,
                idempotency_key=(
                    "story-intelligence:render-assemble:"
                    f"{job['vimo_project_id']}:{uuid.uuid4()}"
                ),
            )
        # Confirmed empirically: vimo-ai's render-assemble response reports a
        # DIFFERENT video_project_id than the one it was called with -- it
        # creates a new tracking id per render-assemble call, distinct from
        # the parent project used for script generation/approval. Polling
        # the old id afterward silently re-confirms that project's stale,
        # already-COMPLETED state forever, never observing the new render
        # (this was the actual root cause of a "vimo-ai has a newer video
        # but it's never reflected" report). Track the returned id going
        # forward -- for polling here, and for every later retry/rebuild/
        # streaming call that reads job.vimo_project_id.
        new_project_id = response.get("video_project_id") or job["vimo_project_id"]
        self.jobs.mark_retrying(
            cluster_id, stage="VIDEO_RENDERING", vimo_project_id=new_project_id
        )
        self.jobs.record_rendered_image_mapping(
            cluster_id,
            mapping_signature,
            [
                {"scene_id": mapping["scene_id"], "image_url": mapping["image_url"]}
                for mapping in mappings
            ],
            job.get("video_generation_id"),
        )
        threading.Thread(
            target=self._run_poll,
            args=(cluster_id, new_project_id, job.get("video_generation_id"), False),
            daemon=True,
        ).start()
        return {"job": self.jobs.get(cluster_id), "vimo": response, "rendered": True}

    def _approve(self, cluster_id, *, continue_inline):
        job = self.jobs.get(cluster_id)
        # OR'd against the legacy status too: a job already sitting at
        # SCRIPT_READY from before script_status existed hasn't been
        # touched by any new write yet, so script_status would be missing
        # on it until this deploy's dual-write naturally backfills it.
        if (
            not job
            or (job.get("script_status") != "READY_FOR_REVIEW" and job.get("status") != "SCRIPT_READY")
            or not job.get("vimo_project_id")
        ):
            raise VideoNotReady("Script is not ready for approval")
        project_id = job["vimo_project_id"]
        with run_context(job.get("video_generation_id")):
            self.vimo_client.approve_script(
                project_id,
                idempotency_key=f"story-intelligence:approve-script:{project_id}:{uuid.uuid4()}",
            )
        self.jobs.mark_script_approved(cluster_id)
        video_generation_id = job.get("video_generation_id")
        if continue_inline:
            # Already running inside the poll thread's own call stack --
            # keep polling on this same thread instead of spawning another.
            self._run_poll(
                cluster_id, project_id, video_generation_id, auto_approve=True
            )
        else:
            threading.Thread(
                target=self._run_poll,
                args=(cluster_id, project_id, video_generation_id, False),
                daemon=True,
            ).start()
        return job

    # Both go through yb-integration; facebook is Reels only.
    SUPPORTED_UPLOAD_PLATFORMS = {"youtube", "facebook"}

    def _auto_seo(self, cluster, job, cluster_id):
        description, tags = build_youtube_metadata(
            job,
            cta_link=self.pipeline.build_youtube_cta_link(cluster_id),
            article_keywords=cluster.get("keywords") or [],
            trend_keywords=cluster.get("trend_keywords") or [],
            entities=cluster.get("entities"),
        )
        return {
            "title": video_title_for(cluster, job),
            "description": description,
            "tags": tags,
        }

    def _seo_view(self, cluster_id, job):
        cluster = self.pipeline.clusters.get(cluster_id)
        if not cluster:
            raise ClusterNotFound(cluster_id)
        auto = self._auto_seo(cluster, job, cluster_id)
        overrides = job.get("seo_overrides") or {}
        title, description, tags = apply_seo_overrides(
            auto["title"], auto["description"], auto["tags"], overrides
        )
        return {
            "auto": auto,
            "overrides": overrides,
            "effective": {"title": title, "description": description, "tags": tags},
        }

    def get_seo(self, cluster_id):
        job = self.jobs.get(cluster_id)
        if not job:
            raise VideoNotReady("Cluster chưa có video job")
        return self._seo_view(cluster_id, job)

    def update_seo(self, cluster_id, *, title=None, description=None, tags=None):
        """Replaces the cluster's whole override set: a field passed as None
        goes back to the auto-generated value. Only applied at upload, so it
        can't change a video that's already on YouTube."""
        job = self.jobs.get(cluster_id)
        if not job:
            raise VideoNotReady("Cluster chưa có video job")
        if job.get("status") in ("UPLOADING", "PUBLISHED"):
            raise VideoNotReady("Video đã/đang được đăng, không sửa SEO được nữa")
        overrides = normalize_seo_overrides(title, description, tags)
        job = self.jobs.set_seo_overrides(cluster_id, overrides)
        return self._seo_view(cluster_id, job)

    def update_published_seo(
        self, cluster_id, *, title=None, description=None, tags=None, category_id=None
    ):
        """Edits the metadata of the video already live on YouTube. PATCH
        semantics (unlike update_seo's PUT): only the fields passed change,
        the rest stay as they are on YouTube, Studio edits included. The
        edit is also merged into seo_overrides so GET .../seo reflects it."""
        job = self.jobs.get(cluster_id)
        if not job:
            raise VideoNotReady("Cluster chưa có video job")
        if job.get("status") != "PUBLISHED" or not job.get("yb_job_id"):
            raise VideoNotReady("Video chưa được đăng lên YouTube")
        changes = normalize_seo_overrides(title, description, tags)
        if category_id is not None and not category_id.strip():
            raise ValueError("category_id không được để trống")
        if not changes and category_id is None:
            raise ValueError("Cần ít nhất một trường để sửa")
        self.youtube_client.update_metadata(
            job["yb_job_id"],
            **changes,
            category_id=category_id.strip() if category_id else None,
        )
        job = self.jobs.set_seo_overrides(
            cluster_id, {**(job.get("seo_overrides") or {}), **changes}
        )
        return self._seo_view(cluster_id, job)

    def reset_seo(self, cluster_id):
        return self.update_seo(cluster_id)

    def upload(
        self, cluster_id, *, channel_id=None, platform="youtube", video_generation_id=None
    ):
        """Uploads the cluster's current video, or, with video_generation_id,
        any finished video from its history -- each to its own channel."""
        platform = (platform or "youtube").strip().lower()
        if platform == "facebook":
            return self.facebook.upload(
                cluster_id, channel_id=channel_id, video_generation_id=video_generation_id
            )
        if platform not in self.SUPPORTED_UPLOAD_PLATFORMS:
            raise VideoNotReady(
                f"Upload to '{platform}' isn't available yet -- it needs its "
                "own API integration and credentials, not just a UI option. "
                f"Only {sorted(self.SUPPORTED_UPLOAD_PLATFORMS)} works today."
            )
        job = self.jobs.get(cluster_id)
        # None from here on means "the current video" to the repository.
        older = None
        if video_generation_id and video_generation_id != (job or {}).get(
            "video_generation_id"
        ):
            older = video_generation_id
            job = self.jobs.get_video_generation(cluster_id, older)
            if job and not channel_id:
                raise VideoNotReady("Chọn kênh YouTube cho video này")

        def reload():
            if older:
                return self.jobs.get_video_generation(cluster_id, older)
            return self.jobs.get(cluster_id)

        # OR'd against legacy status: a job already VIDEO_READY from before
        # video_status existed hasn't had a new write to backfill it yet.
        if not job or (
            job.get("video_status") != "READY"
            and job.get("status") not in ("VIDEO_READY", "UPLOAD_FAILED")
        ):
            raise VideoNotReady("Video not ready to upload")
        cluster = self.pipeline.clusters.get(cluster_id) or {}
        headline = video_title_for(cluster, job)
        video_path = f"videos/{older}" if older else "video"
        file_url = f"{Config.STORY_API_PUBLIC_URL.rstrip('/')}/story-intelligence/clusters/{cluster_id}/{video_path}/file"

        # Re-verify against vimo-ai's current output rather than trusting the
        # cached checksum/size -- vimo-ai's project can complete again after
        # this job was already marked ready (observed in production: a stage
        # retried outside this poller's tracking left a stale record), and
        # yb-integration's own checksum check then correctly rejects the
        # mismatch at upload time instead of here, where it's cheaper to
        # catch and fix. Falls back to the cached record if this check
        # itself fails (e.g. vimo-ai unreachable) rather than blocking
        # upload on it.
        output = None
        try:
            output = self.vimo_client.get_video_project_output(job["vimo_project_id"])
            if output["contentHash"] != job.get("video_checksum"):
                job = self.jobs.mark_video_ready(
                    cluster_id, output, job.get("video_generation_id")
                )
        except Exception:
            pass

        # Same "out-of-band retry" edge case as above -- if this job never
        # passed through _run_poll's own COMPLETED handling (see
        # refresh_thumbnail_from_script's docstring), thumbnail_url_for(job)
        # just below would still see whatever the one early SCRIPT_READY-time
        # script read left behind, almost always null. Re-fetch job after so
        # both this and the metadata below see whatever this just stored.
        refresh_thumbnail_from_script(
            self.vimo_client,
            self.jobs,
            cluster_id,
            job["vimo_project_id"],
            job.get("video_generation_id"),
        )
        job = reload()
        if output:
            # Mutates job["script_snapshot"]["scenes"][...] in place -- no
            # further re-fetch needed for build_youtube_metadata below to
            # see the merged timing.
            merge_scene_timing(
                self.jobs,
                cluster_id,
                job.get("video_generation_id"),
                job.get("script_snapshot"),
                output,
            )

        cta_link = self.pipeline.build_youtube_cta_link(cluster_id)
        description, tags = build_youtube_metadata(
            job,
            cta_link=cta_link,
            article_keywords=cluster.get("keywords") or [],
            trend_keywords=cluster.get("trend_keywords") or [],
            entities=cluster.get("entities"),
            channel_id=channel_id,
        )
        headline, description, tags = apply_seo_overrides(
            headline, description, tags, job.get("seo_overrides")
        )

        publication = self.publications.reserve(
            cluster_id,
            platform,
            video_generation_id=job.get("video_generation_id"),
            destination_id=channel_id,
        )
        if not publication:
            raise PublicationAlreadyExists(
                f"This video is already being published to {platform}"
            )

        self.jobs.mark_uploading(cluster_id, older)

        def run():
            with run_context(job.get("video_generation_id")):
                run_traced()

        def run_traced():
            try:
                job_id = self.youtube_client.publish(
                    cluster_id,
                    job["vimo_project_id"],
                    headline,
                    file_url,
                    job.get("video_checksum"),
                    job.get("video_file_size"),
                    job.get("duration_seconds"),
                    channel_id=channel_id,
                    description=description,
                    tags=tags,
                    thumbnail_url=thumbnail_url_for(job),
                )
                self.jobs.link_upload_job(cluster_id, job_id, older)
                self.publications.mark_uploading(
                    publication["publication_id"], job_id
                )
            except Exception as exc:
                self.jobs.mark_upload_failed(cluster_id, str(exc), older)
                self.publications.mark_failed(publication["publication_id"], exc)
                return
            self._poll_upload(cluster_id, job_id, publication["publication_id"], older)

        threading.Thread(target=run, daemon=True).start()
        return job

    def _poll_upload(self, cluster_id, yb_job_id, publication_id=None, older=None):
        job = self.jobs.get(cluster_id) or {}
        with run_context(older or job.get("video_generation_id")):
            self._poll_upload_traced(cluster_id, yb_job_id, publication_id, older)

    def _poll_upload_traced(
        self, cluster_id, yb_job_id, publication_id=None, older=None
    ):
        try:
            result = self.youtube_client.poll_publication_job(
                yb_job_id,
                lambda pub_job: self.jobs.record_upload_progress(
                    cluster_id, pub_job["status"], older
                ),
            )
            if result["status"] == "PUBLISHED":
                youtube_url = (result.get("published_video") or {}).get("youtube_url")
                self.jobs.mark_published(cluster_id, youtube_url, older)
                if publication_id:
                    external_post_id = (result.get("published_video") or {}).get(
                        "youtube_video_id"
                    )
                    self.publications.mark_published(
                        publication_id,
                        external_post_id=external_post_id,
                        public_url=youtube_url,
                    )
            else:
                # Regression found 2026-10-20: every real UPLOAD_FAILED
                # auto-publish slot for weeks stored the exact same
                # uninformative "status=UPLOAD_FAILED" string here -- this
                # discarded whatever detail yb-integration's job response
                # actually carried (error/failure_reason/validation errors,
                # exact field name unconfirmed without live access to
                # yb-integration), leaving every real failure
                # undiagnosable after the fact. Capture the whole response
                # instead of guessing one field name, so whatever detail is
                # there survives regardless of its key.
                detail = {k: v for k, v in result.items() if k not in ("id",)}
                error_message = (
                    f"status={result['status']}: "
                    f"{json.dumps(detail, ensure_ascii=False, default=str)}"
                )
                self.jobs.mark_upload_failed(cluster_id, error_message, older)
                if publication_id:
                    self.publications.mark_failed(publication_id, error_message)
        except Exception as exc:
            self.jobs.mark_upload_failed(cluster_id, str(exc), older)
            if publication_id:
                self.publications.mark_failed(publication_id, exc)

    def continue_upload_polling(self, cluster_id, yb_job_id, older=None):
        """Resumes background polling for an in-flight YouTube upload after
        a story-api restart -- mirrors continue_polling for video
        generation. See resume_pending."""
        generation_id = older or (self.jobs.get(cluster_id) or {}).get(
            "video_generation_id"
        )
        publication = self.publications.current(cluster_id, "youtube", generation_id)
        publication_id = publication.get("publication_id") if publication else None
        threading.Thread(
            target=self._poll_upload,
            args=(cluster_id, yb_job_id, publication_id, older),
            daemon=True,
        ).start()

    def resume_pending(self):
        """Call once at startup (see api/app.py's lifespan). A job stuck in
        GENERATING or UPLOADING when story-api exits (crash, deploy restart)
        has no in-process thread left polling it -- the job doc just sits
        there forever, indistinguishable from "still working" until someone
        notices and manually intervenes. Both vimo-ai and yb-integration are
        durable/resumable on their own side (polling re-reads their current
        state, doesn't resubmit), so simply re-attaching a poller is
        sufficient; nothing needs to be recreated."""
        self.facebook.resume_pending()
        for job in self.jobs.collection.find({"status": "GENERATING"}):
            project_id = job.get("vimo_project_id")
            if project_id:
                self.continue_polling(
                    job["cluster_id"], project_id, job.get("video_generation_id")
                )
        for job in self.jobs.collection.find({"status": "UPLOADING"}):
            yb_job_id = job.get("yb_job_id")
            if yb_job_id:
                self.continue_upload_polling(job["cluster_id"], yb_job_id)
        for video in self.jobs.list_uploading_generations():
            current = self.jobs.get(video["cluster_id"]) or {}
            generation_id = video["video_generation_id"]
            if video.get("yb_job_id") and current.get("video_generation_id") != generation_id:
                self.continue_upload_polling(
                    video["cluster_id"], video["yb_job_id"], generation_id
                )
