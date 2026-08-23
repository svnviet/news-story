"""Config CRUD + read-only status for the autonomous per-category video
publisher (pipeline/auto_publish/). The worker itself runs out-of-process
on a cron/systemd timer (see auto_publish_worker.py) -- this only manages
its settings and lets the config page show what it's done today."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from repositories import AutoPublishConfigRepository, AutoPublishSlotRepository
from .responses import MongoJSONResponse

VN_TZ = timezone(timedelta(hours=7))
_CATEGORIES_DIR = Path(__file__).resolve().parent.parent / "pipeline" / "scripting" / "templates" / "categories"


def _known_category_ids() -> list[str]:
    if not _CATEGORIES_DIR.is_dir():
        return []
    return sorted(path.stem for path in _CATEGORIES_DIR.glob("*.yaml"))


class AutoPublishConfigRequest(BaseModel):
    enabled: bool = False
    videos_per_day: int = Field(default=0, ge=0, le=20)
    upload_times: list[str] = Field(default_factory=list)
    min_articles: int = Field(default=4, ge=1)
    min_images: int = Field(default=4, ge=0)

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

    @router.get("/story-intelligence/auto-publish/configs")
    def list_configs():
        by_category = {doc["category_id"]: doc for doc in configs.list()}
        # Every known category shows up even if never configured, so the
        # settings page renders one row per category out of the box.
        for category_id in _known_category_ids():
            by_category.setdefault(
                category_id,
                {
                    "category_id": category_id,
                    "enabled": False,
                    "videos_per_day": 0,
                    "upload_times": [],
                    "min_articles": 4,
                    "min_images": 4,
                },
            )
        return MongoJSONResponse(sorted(by_category.values(), key=lambda doc: doc["category_id"]))

    @router.put("/story-intelligence/auto-publish/configs/{category_id}")
    def upsert_config(category_id: str, body: AutoPublishConfigRequest):
        body.validate_times()
        return MongoJSONResponse(configs.upsert(category_id, body.model_dump()))

    @router.get("/story-intelligence/auto-publish/slots")
    def list_slots(date: str | None = None):
        target_date = date or datetime.now(VN_TZ).strftime("%Y-%m-%d")
        return MongoJSONResponse(list(slots.collection.find({"date": target_date}).sort("slot_time", 1)))

    return router
