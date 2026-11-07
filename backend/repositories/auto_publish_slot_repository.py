from datetime import datetime, timezone

from pymongo import ReturnDocument

# Slots claim a cluster the moment generation starts, so the same cluster
# is never picked twice while its video is in flight or already uploading.
ACTIVE_STATUSES = ("generating", "selecting", "ready", "uploading")

# Statuses request_run_now() can pull forward without reviving anything.
RUN_NOW_STATUSES = ("pending_selection", "generating", "ready")


class AutoPublishSlotRepository:
    """One row per (VN calendar date, schedule item) -- the autonomous
    publisher's durable memory of which cluster it picked for which
    scheduled upload, so a restart doesn't re-pick or double-publish.

    Everything the pipeline needs to advance a slot (channel_id, platform,
    template_id, min_articles, min_images, category_id) is snapshotted onto
    the slot itself at creation time, from whatever schedule/item owned
    that time slot at that moment -- same reasoning as cluster_id: state
    persists here instead of being re-derived from a schedule that a user
    could edit or delete out from under an in-flight slot."""

    def __init__(self, db):
        self.collection = db.auto_publish_slots

    def ensure_indexes(self):
        # Excludes schedule_item_id: null via partialFilterExpression --
        # without it, index creation crashes outright on any existing data
        # from before this field existed (multiple legacy slots share date +
        # null schedule_item_id, which a plain unique index rejects as
        # duplicates; MongoDB does not treat separate nulls as distinct the
        # way it does for a normal unique index). Learned this the hard way:
        # first version of this index took production down in a crash loop
        # on deploy. Same pattern already used for auto_publish_schedules'
        # channel_id (see auto_publish_schedule_repository.py).
        self.collection.create_index(
            [("date", 1), ("schedule_item_id", 1)],
            unique=True,
            partialFilterExpression={"schedule_item_id": {"$type": "string"}},
        )
        self.collection.create_index("status")
        self.collection.create_index("cluster_id")

    def ensure_slot(
        self,
        date,
        schedule_item_id,
        slot_time,
        *,
        schedule_id,
        platform,
        channel_id,
        template_id,
        min_articles,
        min_images,
        category_id=None,
        cluster_category_id=None
    ):
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"date": date, "schedule_item_id": schedule_item_id},
            {
                "$setOnInsert": {
                    "date": date,
                    "schedule_item_id": schedule_item_id,
                    "slot_time": slot_time,
                    "schedule_id": schedule_id,
                    "platform": platform,
                    "channel_id": channel_id,
                    "template_id": template_id,
                    "min_articles": min_articles,
                    "min_images": min_images,
                    "category_id": category_id,
                    "cluster_category_id": cluster_category_id,
                    "status": "pending_selection",
                    "cluster_id": None,
                    "tried_cluster_ids": [],
                    "created_at": now,
                    "updated_at": now,
                }
            },
            upsert=True,
        )
        return self.collection.find_one(
            {"date": date, "schedule_item_id": schedule_item_id}
        )

    def update(self, slot_id, changes):
        self.collection.update_one(
            {"_id": slot_id},
            {"$set": {**changes, "updated_at": datetime.now(timezone.utc)}},
        )

    def request_run_now(self, slot_id, date):
        """Flags today's slot to skip the clock-time gates -- the "too early"
        LEAD_TIME hold, the "already passed" miss, and the hold-until-slot-time
        before upload -- so the whole flow can be tested without waiting for
        the schedule's configured time. Only a slot that hasn't started
        uploading can still be pulled forward: a "missed" slot is revived to
        pending_selection; pending_selection/generating/ready keep their
        status and just gain the flag. `date` must be today's VN date -- the
        worker only ever advances today's slots, so flagging any other day's
        slot would silently do nothing. Returns the updated slot, or None if
        it doesn't exist / isn't eligible."""
        now = datetime.now(timezone.utc)
        revived = self.collection.find_one_and_update(
            {"_id": slot_id, "date": date, "status": "missed"},
            {
                "$set": {
                    "status": "pending_selection",
                    "run_now": True,
                    "last_error": None,
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if revived:
            return revived
        return self.collection.find_one_and_update(
            {
                "_id": slot_id,
                "date": date,
                "status": {"$in": RUN_NOW_STATUSES},
            },
            {"$set": {"run_now": True, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )

    def request_retry_upload(self, slot_id):
        """Puts a failed slot that already holds a cluster back to "ready" with
        the run_now flag, so the worker's next tick uploads the existing
        render instead of waiting for the slot's clock time. Returns the
        updated slot, or None if it isn't failed / has no cluster."""
        return self.collection.find_one_and_update(
            {"_id": slot_id, "status": "failed", "cluster_id": {"$ne": None}},
            {
                "$set": {
                    "status": "ready",
                    "run_now": True,
                    "last_error": None,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
            return_document=ReturnDocument.AFTER,
        )

    def claim(self, slot_id, *, from_status, to_status):
        """Atomically transitions a slot's status -- the only safe way to
        move a slot off a shared starting status (pending_selection, ready)
        when multiple slots are advanced in parallel (AUTO_PUBLISH_CONCURRENCY),
        or an overlapping tick starts before the previous one finished.
        Returns the updated doc if this call won the race, None if another
        worker already claimed it first -- callers must treat None as
        "someone else is handling this, do nothing"."""
        return self.collection.find_one_and_update(
            {"_id": slot_id, "status": from_status},
            {"$set": {"status": to_status, "updated_at": datetime.now(timezone.utc)}},
            return_document=ReturnDocument.AFTER,
        )

    def add_tried_cluster(self, slot_id, cluster_id):
        """Records a cluster that was selected for this slot but turned out
        not to be usable (e.g. no fact sheet yet), so the next tick tries a
        different candidate instead of picking the same one again."""
        self.collection.update_one(
            {"_id": slot_id},
            {
                "$addToSet": {"tried_cluster_ids": cluster_id},
                "$set": {"updated_at": datetime.now(timezone.utc)},
            },
        )

    def active_cluster_ids(self, platform):
        """Clusters already claimed by a slot (on this platform) that
        hasn't reached a terminal state -- never pick the same cluster into
        a second slot on the same platform. Scoped per platform, not
        global: the same cluster may still go out on a different platform
        (e.g. already claimed for a YouTube slot, still eligible for a
        TikTok slot) -- matches ClusterPublicationRepository's own
        (cluster_id, platform) uniqueness at the actual reservation step."""
        return set(
            self.collection.distinct(
                "cluster_id",
                {
                    "platform": platform,
                    "status": {"$in": ACTIVE_STATUSES},
                    "cluster_id": {"$ne": None},
                },
            )
        )
