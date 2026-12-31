"""Schedule CRUD + read-only status for the autonomous video publisher
(pipeline/auto_publish/). The worker itself runs in-process on an interval
(see services/auto_publish_worker_loop.py) -- this only manages schedules
and lets the settings page show what it's done today. Each item may
optionally pin a category_id (see list_categories()/selector.py), so a
schedule with several daily slots can spread them across topics instead of
every slot competing purely on trend score."""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Literal

import yaml
from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, HTTPException
from pipeline.scripting.script_template import ScriptTemplateLoader
from pydantic import BaseModel, Field
from repositories import (
    AutoPublishScheduleRepository,
    AutoPublishSlotRepository,
    VideoJobRepository,
)

from .responses import MongoJSONResponse

VN_TZ = timezone(timedelta(hours=7))


def _list_templates() -> list[dict]:
    """Non-recursive glob naturally skips templates/categories/ -- only
    top-level template files (short-news.yaml, impact-first.yaml, ...) are
    real, standalone templates a schedule can be pointed at."""
    templates = []
    for path in sorted(ScriptTemplateLoader().directory.glob("*.yaml")):
        with path.open(encoding="utf-8") as stream:
            doc = yaml.safe_load(stream) or {}
        templates.append(
            {
                "template_id": doc.get("template_id", path.stem),
                "name": doc.get("name", path.stem),
                "duration": doc.get("duration"),
            }
        )
    return templates


def _require_reel_template(template_id: str) -> None:
    """A Reel must be vertical and at most 90s, so reject templates that
    cannot produce one before any video is rendered for them."""
    path = ScriptTemplateLoader().directory / f"{template_id}.yaml"
    doc = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.is_file() else {}
    resolution = doc.get("resolution") or {}
    landscape = (resolution.get("width") or 0) > (resolution.get("height") or 0)
    max_seconds = (doc.get("duration") or {}).get("max_seconds") or 0
    if not doc or "duration" not in doc or landscape or max_seconds > 90:
        raise HTTPException(
            422, f"Template {template_id!r} can't make a Facebook Reel (vertical, max 90s)"
        )


def _list_category_ids() -> list[str]:
    """Every category with a style overlay (pipeline/scripting/templates/
    categories/*.yaml) -- the same set ScriptTemplateLoader.load() accepts
    as category_id, and what story_clusters.category_id is populated from
    upstream. Used both to validate a schedule item's category_id and to
    list choices for the settings UI's per-item dropdown."""
    return sorted(
        path.stem
        for path in (ScriptTemplateLoader().directory / "categories").glob("*.yaml")
    )


class ScheduleItemRequest(BaseModel):
    schedule_item_id: str | None = None
    schedule_time_id: str | None = None
    time: str
    template_id: str | None = None
    enabled: bool = True
    min_articles: int = Field(default=4, ge=1)
    min_images: int = Field(default=4, ge=0)
    # None means "any category" (previous, still-default behavior) -- see
    # selector.py's find_eligible_cluster.
    category_id: str | None = None
    # Editorial cluster-category (cluster_categories, e.g. "chinh-sach"):
    # picks only clusters filed under it. Independent of category_id.
    cluster_category_id: str | None = None


class ScheduleRequest(BaseModel):
    enabled: bool = True
    platform: str = "youtube"
    # The channel belongs to the schedule, never to an individual item.
    channel_id: str | None = None
    # "news": clusters picked and rendered at each item's clock time.
    # "football": videos finished by news-nlp-sports, uploaded at the time
    # that service sets per video (publish_at); no items.
    source: Literal["news", "football"] = "news"
    items: list[ScheduleItemRequest] = Field(default_factory=list)

    def validate_items(
        self,
        schedules: AutoPublishScheduleRepository | None = None,
        *,
        schedule_id: str | None = None,
        cluster_categories=None,
    ) -> None:
        self.platform = self.platform.strip().lower()
        if self.platform not in ("youtube", "facebook"):
            raise HTTPException(422, "Upload platform must be youtube or facebook")
        if self.platform == "facebook":
            if not self.channel_id:
                raise HTTPException(422, "A Facebook schedule needs a Facebook channel")
            for item in self.items:
                _require_reel_template(item.template_id or "short-news")
        if self.source == "football":
            if self.items:
                raise HTTPException(
                    422, "A football schedule has no items: its upload times come from news-nlp-sports"
                )
            if self.platform != "youtube" or not self.channel_id:
                raise HTTPException(422, "A football schedule needs a YouTube channel")
        if schedules and self.channel_id:
            owner = schedules.channel_owner(self.channel_id, self.source)
            if owner and owner != schedule_id:
                raise HTTPException(
                    422,
                    f"Channel {self.channel_id!r} already has a {self.source} schedule {owner!r}",
                )
        seen = set()
        for item in self.items:
            value = item.time
            try:
                hour, minute = value.split(":")
                if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
                    raise ValueError
            except ValueError:
                raise HTTPException(
                    422, f"Invalid schedule time {value!r} -- expected HH:MM"
                )
            if value in seen:
                raise HTTPException(422, f"Duplicate schedule time {value!r}")
            seen.add(value)
            if item.template_id:
                ScriptTemplateLoader().load(item.template_id)
            if item.category_id and item.category_id not in _list_category_ids():
                raise HTTPException(
                    422, f"Unknown category {item.category_id!r}"
                )
            if item.cluster_category_id and cluster_categories is not None and not cluster_categories.find_one(
                {"category_id": item.cluster_category_id}
            ):
                raise HTTPException(
                    422, f"Unknown cluster category {item.cluster_category_id!r}"
                )


def create_auto_publish_router(db, *, wakeup: asyncio.Event | None = None) -> APIRouter:
    router = APIRouter()
    schedules = AutoPublishScheduleRepository(db)
    slots = AutoPublishSlotRepository(db)
    jobs = VideoJobRepository(db)
    schedules.ensure_indexes()
    slots.ensure_indexes()

    @router.get("/story-intelligence/auto-publish/schedules")
    def list_schedules():
        return MongoJSONResponse(schedules.list())

    @router.post("/story-intelligence/auto-publish/schedules")
    def create_schedule(body: ScheduleRequest):
        body.validate_items(schedules, schedule_id=None, cluster_categories=db.cluster_categories)
        return MongoJSONResponse(schedules.create(body.model_dump()))

    @router.get("/story-intelligence/auto-publish/schedules/{schedule_id}")
    def get_schedule(schedule_id: str):
        schedule = schedules.get(schedule_id)
        if not schedule:
            raise HTTPException(404, f"Schedule {schedule_id!r} not found")
        return MongoJSONResponse(schedule)

    @router.put("/story-intelligence/auto-publish/schedules/{schedule_id}")
    def update_schedule(schedule_id: str, body: ScheduleRequest):
        if not schedules.get(schedule_id):
            raise HTTPException(404, f"Schedule {schedule_id!r} not found")
        body.validate_items(schedules, schedule_id=schedule_id, cluster_categories=db.cluster_categories)
        return MongoJSONResponse(schedules.update(schedule_id, body.model_dump()))

    @router.delete("/story-intelligence/auto-publish/schedules/{schedule_id}")
    def delete_schedule(schedule_id: str):
        schedules.delete(schedule_id)
        return MongoJSONResponse({"deleted": schedule_id})

    @router.get("/story-intelligence/auto-publish/slots")
    def list_slots(date: str | None = None, days: int = 1):
        """A single date (default today) unless days>1, in which case it
        returns that many calendar days ending today -- the history view
        (which video got picked for which scheduled slot, when, and what
        happened) needs more than just "today", but a single date stays
        the default so existing callers are unaffected."""
        if date:
            target_dates = [date]
        else:
            today = datetime.now(VN_TZ).date()
            target_dates = [
                (today - timedelta(days=i)).isoformat() for i in range(max(days, 1))
            ]
        return MongoJSONResponse(
            list(
                slots.collection.find({"date": {"$in": target_dates}}).sort(
                    [("date", -1), ("slot_time", -1)]
                )
            )
        )

    @router.post("/story-intelligence/auto-publish/slots/{slot_id}/run-now")
    async def run_slot_now(slot_id: str):
        """Test hook for the schedule flow: pulls today's slot forward past
        its clock-time gates (select/generate now, upload as soon as the
        render is ready) and wakes the worker instead of waiting out its
        interval. This really publishes to the slot's channel."""
        try:
            oid = ObjectId(slot_id)
        except InvalidId:
            raise HTTPException(404, f"Slot {slot_id!r} not found")
        today = datetime.now(VN_TZ).date().isoformat()
        slot = await asyncio.to_thread(slots.request_run_now, oid, today)
        if not slot:
            raise HTTPException(
                409,
                "Slot can't be run now -- only today's slots that haven't "
                "started uploading yet (pending/generating/ready/missed) qualify",
            )
        if wakeup:
            wakeup.set()
        return MongoJSONResponse(slot)

    @router.post("/story-intelligence/auto-publish/slots/{slot_id}/retry-upload")
    async def retry_slot_upload(slot_id: str):
        """Manual "Đăng lại" for a failed slot: re-uploads its already-rendered
        video. Nothing retries a failed upload on its own."""
        try:
            oid = ObjectId(slot_id)
        except InvalidId:
            raise HTTPException(404, f"Slot {slot_id!r} not found")
        slot = await asyncio.to_thread(slots.collection.find_one, {"_id": oid})
        if not slot:
            raise HTTPException(404, f"Slot {slot_id!r} not found")
        job = (
            await asyncio.to_thread(jobs.get, slot["cluster_id"])
            if slot.get("cluster_id")
            else None
        )
        if not job or (
            job.get("video_status") != "READY" and job.get("status") not in ("VIDEO_READY", "UPLOAD_FAILED")
        ):
            raise HTTPException(
                409, "Slot has no rendered video to upload -- nothing to retry"
            )
        retried = await asyncio.to_thread(slots.request_retry_upload, oid)
        if not retried:
            raise HTTPException(409, "Only a failed slot with a video can be retried")
        if wakeup:
            wakeup.set()
        return MongoJSONResponse(retried)

    @router.get("/story-intelligence/auto-publish/templates")
    def list_templates():
        return MongoJSONResponse(_list_templates())

    @router.get("/story-intelligence/auto-publish/categories")
    def list_categories():
        return MongoJSONResponse(_list_category_ids())

    return router
