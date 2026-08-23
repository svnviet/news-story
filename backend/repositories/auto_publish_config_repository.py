from datetime import datetime, timezone

DEFAULT_MIN_ARTICLES = 4
DEFAULT_MIN_IMAGES = 4

# Global settings for the autonomous publisher live in a single document --
# YouTube doesn't require topical consistency within a channel, so there is
# no per-category schedule/threshold, just one for the whole publisher.
_SINGLETON_ID = "global"

DEFAULTS = {
    "_id": _SINGLETON_ID,
    "enabled": False,
    "videos_per_day": 0,
    "upload_times": [],
    "min_articles": DEFAULT_MIN_ARTICLES,
    "min_images": DEFAULT_MIN_IMAGES,
    # None -> yb_client falls back to its own first-active-channel pick
    # (YouTubeIntegrationClient.publish / list_active_channels).
    "channel_id": None,
}


class AutoPublishConfigRepository:
    """Settings for the autonomous publisher (pipeline/auto_publish/): how
    many videos/day, at which VN local clock times, and the eligibility bar
    a cluster must clear to be picked -- one global config, not per-category."""

    def __init__(self, db):
        self.collection = db.auto_publish_configs

    def ensure_indexes(self):
        pass  # single fixed-_id document -- no query pattern needs an index

    def get(self):
        doc = self.collection.find_one({"_id": _SINGLETON_ID})
        return {**DEFAULTS, **doc} if doc else dict(DEFAULTS)

    def upsert(self, changes):
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"_id": _SINGLETON_ID},
            {"$set": {**changes, "updated_at": now}, "$setOnInsert": {"created_at": now}},
            upsert=True,
        )
        return self.get()
