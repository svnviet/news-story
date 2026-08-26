import uuid
from datetime import datetime, timezone


class AutoPublishScheduleRepository:
    """CRUD for auto-publish schedules (pipeline/auto_publish/): each
    schedule is a fully self-contained set of settings (template, per-cycle
    eligibility bar, YouTube channel, enabled flag) that can fire at
    several VN local clock times.

    Deliberately two collections, not one schedule document with an
    embedded `times` array: schedule-level settings and the times a
    schedule fires at are different things that grow independently (a new
    schedule-level attribute later doesn't touch how times are stored, and
    vice versa), and a flat `times` collection gets a real unique index on
    `time` for free -- two schedules can never silently collide on the same
    clock time (which would corrupt auto_publish_slots' one-row-per-
    (date, time) invariant), whereas de-duplicating across a set of
    embedded arrays would need an application-level scan on every write.
    """

    def __init__(self, db):
        self.schedules = db.auto_publish_schedules
        self.times = db.auto_publish_schedule_times

    def ensure_indexes(self):
        self.schedules.create_index("schedule_id", unique=True)
        self.times.create_index("time", unique=True)
        self.times.create_index("schedule_id")

    def _with_times(self, schedule):
        times = sorted(t["time"] for t in self.times.find({"schedule_id": schedule["schedule_id"]}))
        return {**schedule, "times": times}

    def list(self):
        return [self._with_times(schedule) for schedule in self.schedules.find().sort("created_at", 1)]

    def get(self, schedule_id):
        schedule = self.schedules.find_one({"schedule_id": schedule_id})
        return self._with_times(schedule) if schedule else None

    def find_by_time(self, time):
        """The schedule (with its full times list) that fires at this
        clock time, if any -- used by the worker to resolve a slot's
        settings from slot_time alone."""
        entry = self.times.find_one({"time": time})
        return self.get(entry["schedule_id"]) if entry else None

    def time_owner(self, time):
        """schedule_id already using this time, if any -- for
        create/update validation (a time can only belong to one schedule)."""
        entry = self.times.find_one({"time": time})
        return entry["schedule_id"] if entry else None

    def _replace_times(self, schedule_id, times, now):
        self.times.delete_many({"schedule_id": schedule_id})
        for time in times:
            self.times.insert_one({"schedule_id": schedule_id, "time": time, "created_at": now})

    def create(self, data):
        now = datetime.now(timezone.utc)
        schedule_id = f"schedule_{uuid.uuid4().hex[:12]}"
        times = data.pop("times", [])
        self.schedules.insert_one({"schedule_id": schedule_id, **data, "created_at": now, "updated_at": now})
        self._replace_times(schedule_id, times, now)
        return self.get(schedule_id)

    def update(self, schedule_id, data):
        now = datetime.now(timezone.utc)
        times = data.pop("times", None)
        if data:
            self.schedules.update_one({"schedule_id": schedule_id}, {"$set": {**data, "updated_at": now}})
        if times is not None:
            self._replace_times(schedule_id, times, now)
        return self.get(schedule_id)

    def delete(self, schedule_id):
        self.schedules.delete_one({"schedule_id": schedule_id})
        self.times.delete_many({"schedule_id": schedule_id})
