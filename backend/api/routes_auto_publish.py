"""Config CRUD + read-only status for the autonomous video publisher
(pipeline/auto_publish/). The worker itself runs in-process on an interval
(see services/auto_publish_worker_loop.py) -- this only manages its
settings and lets the config page show what it's done today. One global
schedule, not per-category -- YouTube doesn't need topical consistency
within a channel."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from repositories import AutoPublishConfigRepository, AutoPublishSlotRepository
from .responses import MongoJSONResponse

VN_TZ = timezone(timedelta(hours=7))


class AutoPublishConfigRequest(BaseModel):
    enabled: bool = False
    videos_per_day: int = Field(default=0, ge=0, le=20)
    upload_times: list[str] = Field(default_factory=list)
    min_articles: int = Field(default=4, ge=1)
    min_images: int = Field(default=4, ge=0)
    # None -> yb_client falls back to its own first-active-channel pick.
    channel_id: str | None = None

    def validate_times(self) -> None:
        for value in self.upload_times:
            try:
                hour, minute = value.split(":")
                if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
                    raise ValueError
            except ValueError:
                raise HTTPException(422, f"Invalid upload time {value!r} -- expected HH:MM")
        if self.enabled and self.videos_per_day > len(self.upload_times):
            raise HTTPException(
                422, f"videos_per_day ({self.videos_per_day}) exceeds the number of upload_times given ({len(self.upload_times)})"
            )


def create_auto_publish_router(db) -> APIRouter:
    router = APIRouter()
    configs = AutoPublishConfigRepository(db)
    slots = AutoPublishSlotRepository(db)
    configs.ensure_indexes()
    slots.ensure_indexes()

    @router.get("/story-intelligence/auto-publish/config")
    def get_config():
        return MongoJSONResponse(configs.get())

    @router.put("/story-intelligence/auto-publish/config")
    def upsert_config(body: AutoPublishConfigRequest):
        body.validate_times()
        return MongoJSONResponse(configs.upsert(body.model_dump()))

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

    return router
