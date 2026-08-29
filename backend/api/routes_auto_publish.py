"""Schedule CRUD + read-only status for the autonomous video publisher
(pipeline/auto_publish/). The worker itself runs in-process on an interval
(see services/auto_publish_worker_loop.py) -- this only manages schedules
and lets the settings page show what it's done today. Not scoped per
category -- YouTube doesn't need topical consistency within a channel."""

from datetime import datetime, timedelta, timezone

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from pipeline.scripting.script_template import ScriptTemplateLoader
from repositories import AutoPublishConfigRepository, AutoPublishScheduleRepository, AutoPublishSlotRepository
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
        templates.append({"template_id": doc.get("template_id", path.stem), "name": doc.get("name", path.stem)})
    return templates


class ScheduleItemRequest(BaseModel):
    schedule_item_id: str | None = None
    schedule_time_id: str | None = None
    time: str
    template_id: str | None = None
    enabled: bool = True
    min_articles: int = Field(default=4, ge=1)
    min_images: int = Field(default=4, ge=0)


class LegacyAutoPublishConfigRequest(BaseModel):
    """Runtime config retained until the worker is migrated in a later release."""

    enabled: bool = False
    videos_per_day: int = Field(default=0, ge=0, le=20)
    upload_times: list[str] = Field(default_factory=list)
    min_articles: int = Field(default=4, ge=1)
    min_images: int = Field(default=4, ge=0)
    channel_id: str | None = None


class ScheduleRequest(BaseModel):
    enabled: bool = True
    platform: str = "youtube"
    # The channel belongs to the schedule, never to an individual item.
    channel_id: str | None = None
    items: list[ScheduleItemRequest] = Field(default_factory=list)

    def validate_items(self, schedules: AutoPublishScheduleRepository | None = None, *, schedule_id: str | None = None) -> None:
        self.platform = self.platform.strip().lower()
        if not self.platform:
            raise HTTPException(422, "Upload platform is required")
        if schedules and self.channel_id:
            owner = schedules.channel_owner(self.channel_id)
            if owner and owner != schedule_id:
                raise HTTPException(422, f"Channel {self.channel_id!r} already belongs to schedule {owner!r}")
        seen = set()
        for item in self.items:
            value = item.time
            try:
                hour, minute = value.split(":")
                if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
                    raise ValueError
            except ValueError:
                raise HTTPException(422, f"Invalid schedule time {value!r} -- expected HH:MM")
            if value in seen:
                raise HTTPException(422, f"Duplicate schedule time {value!r}")
            seen.add(value)
            if item.template_id:
                ScriptTemplateLoader().load(item.template_id)


def create_auto_publish_router(db) -> APIRouter:
    router = APIRouter()
    legacy_configs = AutoPublishConfigRepository(db)
    schedules = AutoPublishScheduleRepository(db)
    slots = AutoPublishSlotRepository(db)
    schedules.ensure_indexes()
    slots.ensure_indexes()

    @router.get("/story-intelligence/auto-publish/config")
    def get_legacy_config():
        return MongoJSONResponse(legacy_configs.get())

    @router.put("/story-intelligence/auto-publish/config")
    def update_legacy_config(body: LegacyAutoPublishConfigRequest):
        return MongoJSONResponse(legacy_configs.upsert(body.model_dump()))

    @router.get("/story-intelligence/auto-publish/schedules")
    def list_schedules():
        return MongoJSONResponse(schedules.list())

    @router.post("/story-intelligence/auto-publish/schedules")
    def create_schedule(body: ScheduleRequest):
        body.validate_items(schedules, schedule_id=None)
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
        body.validate_items(schedules, schedule_id=schedule_id)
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
            target_dates = [(today - timedelta(days=i)).isoformat() for i in range(max(days, 1))]
        return MongoJSONResponse(
            list(slots.collection.find({"date": {"$in": target_dates}}).sort([("date", -1), ("slot_time", -1)]))
        )

    @router.get("/story-intelligence/auto-publish/templates")
    def list_templates():
        return MongoJSONResponse(_list_templates())

    return router
