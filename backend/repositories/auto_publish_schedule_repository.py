import uuid
from datetime import datetime, timezone


def _id(prefix):
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class AutoPublishScheduleRepository:
    """Schedule aggregate storage.

    A schedule owns exactly one YouTube channel and contains independent
    schedule items.  Each item points at one schedule-time entity and one
    script template, and owns its eligibility settings.
    """

    def __init__(self, db):
        self.schedules = db.auto_publish_schedules
        self.times = db.auto_publish_schedule_times
        self.items = db.auto_publish_schedule_items

    def ensure_indexes(self):
        self.schedules.create_index("schedule_id", unique=True)
        # One configured channel can belong to at most one schedule. Null is
        # intentionally excluded so multiple draft schedules may exist.
        self.schedules.create_index(
            "channel_id",
            unique=True,
            partialFilterExpression={"channel_id": {"$type": "string"}},
        )
        self.times.create_index("schedule_time_id", unique=True)
        # A clock time may be reused by different schedules; it is only
        # unique within one schedule aggregate.
        self.times.create_index([("schedule_id", 1), ("time", 1)], unique=True)
        self.times.create_index("schedule_id")
        self.items.create_index("schedule_item_id", unique=True)
        self.items.create_index(
            [("schedule_id", 1), ("schedule_time_id", 1)], unique=True
        )
        self.items.create_index("schedule_id")

    def _item_view(self, item):
        schedule_time = (
            self.times.find_one({"schedule_time_id": item["schedule_time_id"]}) or {}
        )
        return {**item, "time": schedule_time.get("time")}

    def _with_items(self, schedule):
        items = [
            self._item_view(item)
            for item in self.items.find({"schedule_id": schedule["schedule_id"]}).sort(
                "created_at", 1
            )
        ]
        return {"platform": "youtube", **schedule, "items": items}

    def list(self):
        return [
            self._with_items(schedule)
            for schedule in self.schedules.find().sort("created_at", 1)
        ]

    def get(self, schedule_id):
        schedule = self.schedules.find_one({"schedule_id": schedule_id})
        return self._with_items(schedule) if schedule else None

    def channel_owner(self, channel_id):
        if not channel_id:
            return None
        schedule = self.schedules.find_one({"channel_id": channel_id})
        return schedule["schedule_id"] if schedule else None

    def _replace_items(self, schedule_id, item_data, now):
        existing_items = {
            item["schedule_item_id"]: item
            for item in self.items.find({"schedule_id": schedule_id})
        }
        retained_item_ids = set()
        retained_time_ids = set()

        for data in item_data:
            data = dict(data)
            schedule_item_id = data.pop("schedule_item_id", None)
            schedule_time_id = data.pop("schedule_time_id", None)
            time = data.pop("time")

            existing = (
                existing_items.get(schedule_item_id) if schedule_item_id else None
            )
            if not existing:
                schedule_item_id = _id("item")
                schedule_time_id = _id("time")
                created_at = now
            else:
                # Never allow a client to move an existing item onto an
                # arbitrary time entity belonging to another aggregate.
                schedule_time_id = existing["schedule_time_id"]
                created_at = existing.get("created_at", now)

            self.times.update_one(
                {"schedule_time_id": schedule_time_id},
                {
                    "$set": {
                        "schedule_id": schedule_id,
                        "time": time,
                        "updated_at": now,
                    },
                    "$setOnInsert": {"created_at": now},
                },
                upsert=True,
            )
            self.items.update_one(
                {"schedule_item_id": schedule_item_id},
                {
                    "$set": {
                        "schedule_id": schedule_id,
                        "schedule_time_id": schedule_time_id,
                        **data,
                        "updated_at": now,
                    },
                    "$setOnInsert": {"created_at": created_at},
                },
                upsert=True,
            )
            retained_item_ids.add(schedule_item_id)
            retained_time_ids.add(schedule_time_id)

        removed = list(
            self.items.find(
                {
                    "schedule_id": schedule_id,
                    "schedule_item_id": {"$nin": list(retained_item_ids)},
                }
            )
        )
        removed_time_ids = [item["schedule_time_id"] for item in removed]
        self.items.delete_many(
            {
                "schedule_id": schedule_id,
                "schedule_item_id": {"$nin": list(retained_item_ids)},
            }
        )
        if removed_time_ids:
            self.times.delete_many({"schedule_time_id": {"$in": removed_time_ids}})

    def create(self, data):
        data = dict(data)
        now = datetime.now(timezone.utc)
        schedule_id = _id("schedule")
        items = data.pop("items", [])
        self.schedules.insert_one(
            {"schedule_id": schedule_id, **data, "created_at": now, "updated_at": now}
        )
        self._replace_items(schedule_id, items, now)
        return self.get(schedule_id)

    def update(self, schedule_id, data):
        data = dict(data)
        now = datetime.now(timezone.utc)
        items = data.pop("items", None)
        if data:
            self.schedules.update_one(
                {"schedule_id": schedule_id}, {"$set": {**data, "updated_at": now}}
            )
        if items is not None:
            self._replace_items(schedule_id, items, now)
        return self.get(schedule_id)

    def delete(self, schedule_id):
        time_ids = [
            item["schedule_time_id"]
            for item in self.items.find({"schedule_id": schedule_id})
        ]
        self.schedules.delete_one({"schedule_id": schedule_id})
        self.items.delete_many({"schedule_id": schedule_id})
        if time_ids:
            self.times.delete_many({"schedule_time_id": {"$in": time_ids}})
