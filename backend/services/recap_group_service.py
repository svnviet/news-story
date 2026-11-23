"""Weekly recap groups: pick the week's published videos, let a person merge,
reorder and chapter them, then hand the ordered list to vimo-ai.

This service never builds or downloads a video. vimo-ai builds the new video
from the scripts and TTS audio it already holds, so each item carries only the
identifiers that tell vimo-ai which script version and audio track to use
(docs/vimo-recap-composition-api-spec.md). Layering: this file orchestrates;
rows live in RecapGroupRepository, selection rules in RecapSelector, and the
wire format in VimoClient/clients.dto.
"""

import logging
import re
from datetime import date, datetime, timedelta, timezone

from services.recap_workflow_tracer import NullRecapTracer
from services.recap_selector import (
    LEADING_CARD_SECONDS,
    OTHER,
    RecapSelector,
    chapter_title,
)

log = logging.getLogger("story_api.recap_groups")

VN_TZ = timezone(timedelta(hours=7))
EDITABLE = {"draft"}
REOPENABLE = {"failed", "cancelled", "completed"}
MIN_ITEMS_TO_SEND = 3
WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$")


class RecapGroupError(Exception):
    status_code = 400


class RecapGroupNotFound(RecapGroupError):
    status_code = 404


class RecapGroupConflict(RecapGroupError):
    status_code = 409


class RecapGroupInvalid(RecapGroupError):
    status_code = 422


class RecapUpstreamError(RecapGroupError):
    status_code = 502


def week_bounds(week):
    """ISO week 'YYYY-Www' -> (first day, last day) as dates (Mon..Sun)."""
    match = WEEK_RE.match(week or "")
    if not match:
        raise RecapGroupInvalid(f"week must look like 2026-W47, got {week!r}")
    try:
        monday = date.fromisocalendar(int(match.group(1)), int(match.group(2)), 1)
    except ValueError as exc:
        raise RecapGroupInvalid(f"week {week!r} does not exist") from exc
    return monday, monday + timedelta(days=6)


def previous_week(now):
    """ISO week label of the week that ended before `now` (Vietnam time)."""
    today = now.astimezone(VN_TZ).date()
    year, number, _ = (today - timedelta(days=today.weekday() + 1)).isocalendar()
    return f"{year}-W{number:02d}"


def _utc_naive(day, hour=0):
    """Midnight Vietnam time of `day` as the naive-UTC datetime Mongo stores."""
    local = datetime(day.year, day.month, day.day, hour, tzinfo=VN_TZ)
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def _period_label(first, last):
    return f"{first:%d/%m} - {last:%d/%m/%Y}"


class RecapGroupService:
    def __init__(
        self,
        recap_groups,
        clusters,
        video_jobs,
        vimo_client,
        selector: RecapSelector,
        *,
        output=None,
        drop_trailing_sentences=0,
        tracer=None,
    ):
        self.groups = recap_groups
        self.clusters = clusters
        self.video_jobs = video_jobs
        self.vimo = vimo_client
        self.selector = selector
        self.default_output = output or {"width": 1920, "height": 1080, "fps": 30}
        self.default_drop = drop_trailing_sentences
        # Reports the recap as the OBS workflow select -> review -> render.
        self.tracer = tracer or NullRecapTracer()

    def ensure_indexes(self):
        self.groups.ensure_indexes()

    # ---- reads -----------------------------------------------------------

    def list(self, status=None, week=None, limit=50):
        return self.groups.list(status=status, week=week, limit=limit)

    def get(self, group_id):
        group = self.groups.get(group_id)
        if not group:
            raise RecapGroupNotFound(group_id)
        return group

    def get_detail(self, group_id):
        group = self.get(group_id)
        by_id = self.clusters.get_many([i["cluster_id"] for i in group["items"]])
        chapters = {c["chapter_id"]: c["title"] for c in group["chapters"]}
        members = []
        for item in group["items"]:
            cluster = by_id.get(item["cluster_id"]) or {}
            job = self.video_jobs.get(item["cluster_id"]) or {}
            members.append(
                {
                    **item,
                    "chapter_title": chapters.get(item.get("chapter_id")),
                    "canonical_title": cluster.get("canonical_title"),
                    "category_id": cluster.get("category_id"),
                    "published_at": job.get("published_at"),
                    "youtube_url": job.get("youtube_url"),
                    "duration_seconds": job.get("duration_seconds"),
                    "source_changed": self._source_changed(item, job),
                    "missing": not cluster,
                }
            )
        return {**group, "members": members}

    # ---- weekly trigger ----------------------------------------------------

    def trigger_weekly(self, week=None, dry_run=False, now=None):
        now = now or datetime.now(timezone.utc)
        week = week or previous_week(now)
        first, last = week_bounds(week)
        existing = self.groups.get_by_week(week)
        if existing and not dry_run:
            return {"group": existing, "created": False, "skipped": []}
        start, end = _utc_naive(first), _utc_naive(last + timedelta(days=1))
        if dry_run:
            picked, rejected = self.selector.select(start, end)
            return {
                "dry_run": True,
                "week": week,
                "period": {"from": first.isoformat(), "to": last.isoformat()},
                "existing_group_id": existing["group_id"] if existing else None,
                "picked": picked,
                "rejected": rejected,
            }
        group_id = self.groups.new_id()
        self.tracer.select_started(group_id, week)
        try:
            picked, _ = self.selector.select(start, end)
            items, skipped = [], []
            for row in picked:
                try:
                    items.append({**self._snapshot_source(row["cluster_id"]), "_row": row})
                except RecapGroupError as exc:
                    skipped.append({"cluster_id": row["cluster_id"], "reason": str(exc)})
            chapters = self._chapters_for(items)
            group = self.groups.create(
                {
                    "group_id": group_id,
                    "week": week,
                    "period": {"from": first.isoformat(), "to": last.isoformat()},
                    "title": f"Điểm tin tuần {_period_label(first, last)}",
                    "chapters": [{k: v for k, v in c.items() if k != "key"} for c in chapters],
                    "items": [self._item_from_snapshot(i, chapters) for i in items],
                    "output": dict(self.default_output),
                    "drop_trailing_sentences": self.default_drop,
                    "created_by": "weekly-trigger",
                }
            )
        except Exception as exc:
            self.tracer.select_failed(group_id, exc)
            raise
        self.tracer.selected(group, skipped=len(skipped))
        log.info(
            "recap group %s for %s: %d items, %d skipped",
            group["group_id"], week, len(group["items"]), len(skipped),
        )
        return {"group": group, "created": True, "skipped": skipped}

    # ---- edits (draft only) ------------------------------------------------

    def create(self, title, cluster_ids=None, period=None, created_by=None):
        """A hand-made group. Every cluster is checked first so a bad id leaves
        no half-made group (and no failed workflow run) behind."""
        group_id = self.groups.new_id()
        self.tracer.select_started(group_id)
        try:
            items = [
                self._item_from_snapshot({**self._snapshot_source(c), "chapter_id": None})
                for c in dict.fromkeys(cluster_ids or [])
            ]
            group = self.groups.create(
                {
                    "group_id": group_id,
                    "title": title,
                    "period": period,
                    "items": items,
                    "output": dict(self.default_output),
                    "drop_trailing_sentences": self.default_drop,
                    "created_by": created_by,
                }
            )
        except Exception as exc:
            self.tracer.select_failed(group_id, exc)
            raise
        self.tracer.selected(group)
        return group

    def add_clusters(self, group_id, cluster_ids, position=None):
        group = self._editable(group_id)
        have = {i["cluster_id"] for i in group["items"]}
        new = []
        for cluster_id in dict.fromkeys(cluster_ids):
            if cluster_id in have:
                continue
            new.append({**self._snapshot_source(cluster_id), "chapter_id": None})
        if not new:
            return group
        items = list(group["items"])
        index = len(items) if position is None else max(0, min(position, len(items)))
        items[index:index] = [self._item_from_snapshot(n) for n in new]
        return self._save(group, {"items": items})

    def remove_clusters(self, group_id, cluster_ids):
        group = self._editable(group_id)
        drop = set(cluster_ids)
        items = [i for i in group["items"] if i["cluster_id"] not in drop]
        if len(items) == len(group["items"]):
            return group
        return self._save(group, {"items": items})

    def set_order(self, group_id, cluster_ids):
        group = self._editable(group_id)
        current = [i["cluster_id"] for i in group["items"]]
        if sorted(cluster_ids) != sorted(current) or len(set(cluster_ids)) != len(cluster_ids):
            raise RecapGroupInvalid(
                "order must list every cluster of the group exactly once"
            )
        by_id = {i["cluster_id"]: i for i in group["items"]}
        return self._save(group, {"items": [by_id[c] for c in cluster_ids]})

    def set_chapters(self, group_id, chapters, assignments=None):
        group = self._editable(group_id)
        existing = {c["chapter_id"] for c in group["chapters"]}
        out, counter = [], 0
        for chapter in chapters:
            title = (chapter.get("title") or "").strip()
            if not title:
                raise RecapGroupInvalid("every chapter needs a title")
            chapter_id = chapter.get("chapter_id")
            if not chapter_id:
                counter += 1
                while f"ch_{counter:02d}" in existing or any(
                    o["chapter_id"] == f"ch_{counter:02d}" for o in out
                ):
                    counter += 1
                chapter_id = f"ch_{counter:02d}"
            out.append({"chapter_id": chapter_id, "title": title})
        valid = {c["chapter_id"] for c in out}
        assignments = assignments or {}
        cluster_ids = {i["cluster_id"] for i in group["items"]}
        unknown = set(assignments) - cluster_ids
        if unknown:
            raise RecapGroupInvalid(f"assignments for clusters not in the group: {sorted(unknown)}")
        items = []
        for item in group["items"]:
            chapter_id = assignments.get(item["cluster_id"], item.get("chapter_id"))
            if chapter_id is not None and chapter_id not in valid:
                if item["cluster_id"] in assignments:
                    raise RecapGroupInvalid(f"unknown chapter {chapter_id!r}")
                chapter_id = None  # its chapter was removed
            items.append({**item, "chapter_id": chapter_id})
        return self._save(group, {"chapters": out, "items": items})

    def patch(self, group_id, title=None, output=None, period=None,
              drop_trailing_sentences=None, item_drop=None):
        group = self._editable(group_id)
        changes = {}
        if title is not None:
            if not title.strip():
                raise RecapGroupInvalid("title must not be empty")
            changes["title"] = title.strip()
        if output is not None:
            changes["output"] = {**group["output"], **output}
        if period is not None:
            changes["period"] = period
        if drop_trailing_sentences is not None:
            changes["drop_trailing_sentences"] = drop_trailing_sentences
        if item_drop:
            ids = {i["cluster_id"] for i in group["items"]}
            if set(item_drop) - ids:
                raise RecapGroupInvalid("item_drop names clusters not in the group")
            changes["items"] = [
                {**i, "drop_trailing_sentences": item_drop.get(i["cluster_id"], i.get("drop_trailing_sentences"))}
                for i in group["items"]
            ]
        return self._save(group, changes) if changes else group

    def merge(self, group_id, source_group_ids, mode="append"):
        if mode not in {"append", "interleave"}:
            raise RecapGroupInvalid("mode must be append or interleave")
        target = self._editable(group_id)
        if group_id in source_group_ids:
            raise RecapGroupInvalid("a group cannot be merged into itself")
        sources = []
        for source_id in dict.fromkeys(source_group_ids):
            source = self.get(source_id)
            if source["group_type"] != "weekly_recap" or source["status"] != "draft":
                raise RecapGroupConflict(f"{source_id} is not a draft recap group")
            sources.append(source)
        # Chapters merge by title so "THẾ GIỚI" from two groups stays one chapter.
        chapters = [dict(c) for c in target["chapters"]]
        by_title = {c["title"]: c["chapter_id"] for c in chapters}
        used = {c["chapter_id"] for c in chapters}

        def remap(source):
            mapping = {}
            for chapter in source["chapters"]:
                if chapter["title"] in by_title:
                    mapping[chapter["chapter_id"]] = by_title[chapter["title"]]
                    continue
                n = len(used) + 1
                while f"ch_{n:02d}" in used:
                    n += 1
                chapter_id = f"ch_{n:02d}"
                used.add(chapter_id)
                by_title[chapter["title"]] = chapter_id
                chapters.append({"chapter_id": chapter_id, "title": chapter["title"]})
                mapping[chapter["chapter_id"]] = chapter_id
            return [
                {**i, "chapter_id": mapping.get(i.get("chapter_id"))} for i in source["items"]
            ]

        lists = [list(target["items"])] + [remap(s) for s in sources]
        seen, merged = set(), []
        if mode == "append":
            ordered = [item for group_items in lists for item in group_items]
        else:
            ordered = []
            for rank in range(max(len(x) for x in lists)):
                ordered.extend(x[rank] for x in lists if rank < len(x))
        for item in ordered:
            if item["cluster_id"] not in seen:
                seen.add(item["cluster_id"])
                merged.append(item)
        result = self._save(target, {"items": merged, "chapters": chapters})
        for source in sources:
            retired = self.groups.update(
                source["group_id"], {"status": "merged", "merged_into": group_id}
            )
            self.tracer.abandoned(retired, f"merged into {group_id}")
        return result

    def refresh_sources(self, group_id):
        """Re-reads script version, audio track and video hash from vimo-ai for
        every item -- after a source video was rebuilt."""
        group = self._editable(group_id)
        items = []
        for item in group["items"]:
            fresh = self._snapshot_source(item["cluster_id"])
            items.append({**item, **{k: v for k, v in fresh.items() if k != "cluster_id"}})
        return self._save(group, {"items": items})

    # ---- vimo-ai ------------------------------------------------------------

    def build_composition_request(self, group):
        """The exact body sent to vimo-ai: ordered cards and `project_scenes`
        items. Identifiers only -- vimo-ai resolves script and TTS itself."""
        items = group["items"]
        self._validate_sendable(group)
        first = date.fromisoformat(group["period"]["from"]) if group.get("period") else None
        last = date.fromisoformat(group["period"]["to"]) if group.get("period") else None
        label = _period_label(first, last) if first else ""
        chapter_titles = {c["chapter_id"]: c["title"] for c in group["chapters"]}
        counts = {}
        for item in items:
            counts[item.get("chapter_id")] = counts.get(item.get("chapter_id"), 0) + 1
        body = [
            {
                "type": "card",
                "style": "title",
                "lines": [line for line in ["ĐIỂM TIN TUẦN", label, f"{len(items)} tin nổi bật"] if line],
                "duration_ms": 3500,
            }
        ]
        current, number = object(), 0
        for item in items:
            chapter_id = item.get("chapter_id")
            if group["chapters"] and chapter_id != current:
                current = chapter_id
                number += 1
                body.append(
                    {
                        "type": "card",
                        "style": "chapter",
                        "lines": [f"PHẦN {number}", chapter_titles[chapter_id], f"{counts[chapter_id]} tin"],
                        "duration_ms": 3000,
                    }
                )
            drop = item.get("drop_trailing_sentences")
            entry = {
                "type": "project_scenes",
                "video_project_id": item["video_project_id"],
                "script_version": item["script_version"],
                "audio_track_id": item["audio_track_id"],
                "drop_trailing_sentences": group.get("drop_trailing_sentences", 0) if drop is None else drop,
            }
            if item.get("audio_version"):
                entry["audio_version"] = item["audio_version"]
            if item.get("content_hash"):
                entry["expected_content_hash"] = item["content_hash"]
            body.append(entry)
        body.append(
            {"type": "card", "style": "outro", "lines": ["Tin360", "Điểm tin tuần"], "duration_ms": 3000}
        )
        return {
            "title": group["title"],
            "language": "vi-VN",
            "output": group["output"],
            "items": body,
            "metadata": {
                "recap_group_id": group["group_id"],
                "week": group.get("week"),
                "origin": "news-story",
            },
        }

    def send(self, group_id, dry_run=False):
        group = self._editable(group_id)
        stale = [
            i["cluster_id"]
            for i in group["items"]
            if self._source_changed(i, self.video_jobs.get(i["cluster_id"]) or {})
        ]
        if stale:
            raise RecapGroupConflict(
                "source video changed since it was added; call refresh-sources: "
                + ", ".join(stale)
            )
        request = self.build_composition_request(group)
        if dry_run:
            return {"dry_run": True, "request": request}
        key = f"recap-{group['group_id']}-r{group['revision']}"
        try:
            with self.tracer.context(group_id):
                response = self.vimo.create_composition(request, idempotency_key=key)
        except Exception as exc:
            log.warning("vimo create_composition failed for %s: %s", group_id, exc)
            raise RecapUpstreamError(f"vimo-ai did not accept the composition: {exc}") from exc
        vimo = {
            **group["vimo"],
            "composition_id": response["composition_id"],
            "status": response["status"],
            "sent_at": datetime.now(timezone.utc),
            "failure": None,
        }
        saved = self._save(group, {"status": "sent", "vimo": vimo})
        self.tracer.sent(saved)
        return saved

    def refresh_status(self, group_id):
        group = self.get(group_id)
        composition_id = group["vimo"].get("composition_id")
        if group["status"] not in {"sent", "rendering"} or not composition_id:
            return group
        try:
            with self.tracer.context(group_id):
                remote = self.vimo.get_composition(composition_id)
        except Exception as exc:
            raise RecapUpstreamError(f"vimo-ai status unavailable: {exc}") from exc
        vimo = {**group["vimo"], "status": remote["status"]}
        status = group["status"]
        if remote["status"] == "COMPLETED":
            status = "completed"
            vimo["completed_at"] = datetime.now(timezone.utc)
            output = self._safe_output(composition_id)
            if output:
                vimo["output"] = output
        elif remote["status"] == "FAILED":
            status = "failed"
            vimo["failure"] = {"code": remote.get("failure_code"), "message": remote.get("failure_message")}
        elif remote["status"] == "CANCELLED":
            status = "cancelled"
        else:
            status = "rendering"
        if status == group["status"] and vimo == group["vimo"]:
            return group
        saved = self._save(group, {"status": status, "vimo": vimo})
        if status == "completed":
            self.tracer.completed(saved)
        elif status == "failed":
            failure = vimo.get("failure") or {}
            self.tracer.failed(saved, failure.get("message") or failure.get("code"))
        elif status == "cancelled":
            self.tracer.cancelled(saved)
        return saved

    # ---- background poll (shared loop) and webhook lookups -----------------

    def has_in_flight(self):
        return self.groups.count_in_flight() > 0

    def find_by_composition(self, composition_id):
        return self.groups.find_by_composition(composition_id)

    def reconcile(self, max_age_seconds, now=None):
        """Periodic safety net, called from the shared reconcile loop
        (services/auto_publish_worker_loop.py): re-reads every in-flight group
        from vimo-ai, so completion is noticed whether or not anyone calls
        /status and whether or not a webhook arrived. A group that has been in
        flight longer than `max_age_seconds` is failed instead of waited on
        forever. Returns counters for the log."""
        now = now or datetime.now(timezone.utc)
        counts = {"checked": 0, "changed": 0, "timed_out": 0, "errors": 0}
        for group in self.groups.list_in_flight():
            counts["checked"] += 1
            try:
                after = self.refresh_status(group["group_id"])
                if after["status"] != group["status"] or after["vimo"] != group["vimo"]:
                    counts["changed"] += 1
                sent_at = after["vimo"].get("sent_at")
                if after["status"] in {"sent", "rendering"} and sent_at:
                    if sent_at.tzinfo is None:  # Mongo hands back naive UTC
                        sent_at = sent_at.replace(tzinfo=timezone.utc)
                    if (now - sent_at).total_seconds() > max_age_seconds:
                        self._time_out(after, max_age_seconds)
                        counts["timed_out"] += 1
            except RecapGroupError as exc:
                counts["errors"] += 1
                log.warning("recap reconcile: %s: %s", group["group_id"], exc)
        return counts

    def _time_out(self, group, max_age_seconds):
        message = f"no result from vimo-ai after {int(max_age_seconds)} seconds"
        vimo = {**group["vimo"], "failure": {"code": "RENDER_TIMEOUT", "message": message}}
        saved = self._save(group, {"status": "failed", "vimo": vimo})
        self.tracer.failed(saved, message)
        return saved

    def cancel(self, group_id):
        group = self.get(group_id)
        composition_id = group["vimo"].get("composition_id")
        if group["status"] not in {"sent", "rendering"} or not composition_id:
            raise RecapGroupConflict("nothing to cancel: the group is not rendering")
        try:
            with self.tracer.context(group_id):
                self.vimo.cancel_composition(
                    composition_id, idempotency_key=f"recap-cancel-{composition_id}"
                )
        except Exception as exc:
            raise RecapUpstreamError(f"vimo-ai did not cancel: {exc}") from exc
        saved = self._save(
            group, {"status": "cancelled", "vimo": {**group["vimo"], "status": "CANCELLED"}}
        )
        self.tracer.cancelled(saved)
        return saved

    def reopen(self, group_id):
        group = self.get(group_id)
        if group["status"] not in REOPENABLE:
            raise RecapGroupConflict(f"a {group['status']} group cannot be reopened")
        history = list(group.get("vimo_history") or [])
        if group["vimo"].get("composition_id"):
            history.append(group["vimo"])
        blank = {"composition_id": None, "status": None, "sent_at": None, "completed_at": None, "failure": None}
        saved = self._save(group, {"status": "draft", "vimo": blank, "vimo_history": history})
        self.tracer.reopened(saved)
        return saved

    def chapters_text(self, group_id):
        """`mm:ss Title` lines for a YouTube description, from the chapter cards
        vimo-ai reports in the composition output."""
        group = self.get(group_id)
        output = (group["vimo"].get("output") or {})
        lines = []
        for item in output.get("items") or []:
            if item.get("type") == "card" and item.get("style") == "chapter":
                title = (item.get("lines") or ["", ""])[1] if len(item.get("lines") or []) > 1 else ""
                seconds = int((item.get("start_ms") or 0) / 1000)
                lines.append(f"{seconds // 60:02d}:{seconds % 60:02d} {title}".strip())
        if not lines:
            raise RecapGroupConflict("no chapter timings yet: the composition has not completed")
        if not lines[0].startswith("00:00"):
            lines.insert(0, "00:00 Mở đầu")
        return "\n".join(lines)

    # ---- internals ----------------------------------------------------------

    def _editable(self, group_id):
        group = self.get(group_id)
        if group["status"] not in EDITABLE:
            raise RecapGroupConflict(
                f"group is {group['status']}; only a draft can be edited (reopen it first)"
            )
        return group

    def _save(self, group, changes):
        saved = self.groups.update(
            group["group_id"], changes, expected_revision=group["revision"]
        )
        if saved is None:
            raise RecapGroupConflict("the group was changed by someone else; reload and retry")
        return saved

    def _snapshot_source(self, cluster_id):
        """What vimo-ai needs to find this cluster's script and TTS."""
        cluster = self.clusters.get(cluster_id)
        if not cluster:
            raise RecapGroupNotFound(f"cluster {cluster_id} does not exist")
        job = self.video_jobs.get(cluster_id)
        if (
            not job
            or job.get("upload_status") != "PUBLISHED"
            or job.get("video_status") != "READY"
            or not job.get("vimo_project_id")
        ):
            raise RecapGroupConflict(f"cluster {cluster_id} has no published video to build on")
        project_id = job["vimo_project_id"]
        try:
            script = self.vimo.get_script(project_id)
            audio = self.vimo.get_audio(project_id)
        except Exception as exc:
            raise RecapUpstreamError(f"vimo-ai unreachable for project {project_id}: {exc}") from exc
        if not script or not audio or not audio.get("id"):
            raise RecapGroupConflict(f"vimo-ai has no script or TTS audio for project {project_id}")
        return {
            "cluster_id": cluster_id,
            "video_project_id": project_id,
            "video_generation_id": job.get("video_generation_id"),
            "content_hash": job.get("video_checksum"),
            "script_version": script["version"],
            "audio_track_id": audio["id"],
            "audio_version": audio.get("version"),
            "drop_trailing_sentences": None,
            "category_id": cluster.get("category_id") or OTHER,
        }

    @staticmethod
    def _item_from_snapshot(snapshot, chapters=()):
        key = (snapshot.get("_row") or {}).get("chapter_key")
        chapter_id = next(
            (c["chapter_id"] for c in chapters if c.get("key") == key),
            snapshot.get("chapter_id"),
        )
        item = {
            k: v for k, v in snapshot.items() if k not in {"_row", "category_id", "chapter_id"}
        }
        item["chapter_id"] = chapter_id
        return item

    @staticmethod
    def _chapters_for(snapshots):
        chapters, seen = [], set()
        for snap in snapshots:
            key = (snap.get("_row") or {}).get("chapter_key") or snap.get("category_id") or OTHER
            if key in seen:
                continue
            seen.add(key)
            chapters.append({"chapter_id": f"ch_{len(chapters) + 1:02d}", "title": chapter_title(key), "key": key})
        return chapters

    @staticmethod
    def _source_changed(item, job):
        if not job:
            return True
        if item.get("video_generation_id") and job.get("video_generation_id") != item["video_generation_id"]:
            return True
        return bool(item.get("content_hash") and job.get("video_checksum") != item["content_hash"])

    def _validate_sendable(self, group):
        items = group["items"]
        if len(items) < MIN_ITEMS_TO_SEND:
            raise RecapGroupInvalid(f"a recap needs at least {MIN_ITEMS_TO_SEND} stories")
        if group["chapters"]:
            valid = {c["chapter_id"] for c in group["chapters"]}
            missing = [i["cluster_id"] for i in items if i.get("chapter_id") not in valid]
            if missing:
                raise RecapGroupInvalid(f"clusters without a chapter: {missing}")
            seen, previous = set(), object()
            for item in items:
                if item["chapter_id"] != previous:
                    if item["chapter_id"] in seen:
                        raise RecapGroupInvalid(
                            "chapters must be contiguous in the order; reorder the stories"
                        )
                    seen.add(item["chapter_id"])
                    previous = item["chapter_id"]
        seconds = sum(
            max(0.0, float((self.video_jobs.get(i["cluster_id"]) or {}).get("duration_seconds") or 0) - LEADING_CARD_SECONDS)
            for i in items
        )
        if seconds > self.selector.max_seconds * 2:
            raise RecapGroupInvalid(
                f"estimated {seconds / 60:.0f} minutes is over the limit; remove stories"
            )

    def _safe_output(self, composition_id):
        try:
            return self.vimo.get_composition_output(composition_id)
        except Exception:
            log.warning("composition output unavailable for %s", composition_id, exc_info=True)
            return None
