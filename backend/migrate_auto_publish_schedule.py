"""Migrate the legacy single auto_publish_configs document into the new
multi-schedule model (auto_publish_schedules/times/items).

Dry-run by default. Production usage:
    PYTHONPATH=backend python backend/migrate_auto_publish_schedule.py --apply

The legacy config repository (repositories/auto_publish_config_repository.py)
was deleted as part of this same change -- the singleton document may still
exist in Mongo from before, so this reads it directly off the collection
rather than through a (now gone) repository class.
"""

import argparse

from repositories import AutoPublishScheduleRepository
from settings.db import get_db

DEFAULT_TEMPLATE_ID = "short-news"


def migrate(db, *, apply=False):
    legacy = db.auto_publish_configs.find_one({"_id": "global"})
    schedules = AutoPublishScheduleRepository(db)
    counters = {"upload_times_found": 0, "items_created": 0, "schedule": "skipped"}
    if not legacy:
        return counters

    # Only the effective times the worker actually acted on -- upload_times
    # entries beyond videos_per_day were already dead in the legacy system,
    # so there's nothing meaningful to carry forward for them.
    upload_times = (legacy.get("upload_times") or [])[: legacy.get("videos_per_day", 0)]
    counters["upload_times_found"] = len(upload_times)
    if not upload_times:
        return counters

    channel_id = legacy.get("channel_id")
    if channel_id:
        existing = schedules.channel_owner(channel_id)
    else:
        # No channel to key off of -- fall back to a marker field so a
        # re-run doesn't create a second null-channel schedule.
        existing_doc = schedules.schedules.find_one({"migrated_from_legacy": True})
        existing = existing_doc["schedule_id"] if existing_doc else None
    if existing:
        counters["schedule"] = f"already exists ({existing})"
        return counters

    if not apply:
        counters["schedule"] = "would create"
        return counters

    created = schedules.create(
        {
            "enabled": legacy.get("enabled", False),
            "platform": "youtube",
            "channel_id": channel_id,
            "migrated_from_legacy": True,
            "items": [
                {
                    "time": upload_time,
                    "template_id": DEFAULT_TEMPLATE_ID,
                    "enabled": True,
                    "min_articles": legacy.get("min_articles", 4),
                    "min_images": legacy.get("min_images", 4),
                }
                for upload_time in upload_times
            ],
        }
    )
    counters["schedule"] = created["schedule_id"]
    counters["items_created"] = len(upload_times)
    return counters


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write the migrated schedule; otherwise report only",
    )
    args = parser.parse_args()
    result = migrate(get_db("core"), apply=args.apply)
    mode = "APPLY" if args.apply else "DRY RUN"
    print(f"{mode}: {result}")
