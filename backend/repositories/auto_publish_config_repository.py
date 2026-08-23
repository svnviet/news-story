from datetime import datetime, timezone

DEFAULT_MIN_ARTICLES = 4
DEFAULT_MIN_IMAGES = 4


class AutoPublishConfigRepository:
    """Per-category settings for the autonomous publisher
    (pipeline/auto_publish/): how many videos/day, at which VN local
    clock times, and the eligibility bar a cluster must clear to be picked."""

    def __init__(self, db):
        self.collection = db.auto_publish_configs

    def ensure_indexes(self):
        self.collection.create_index("category_id", unique=True)

    def list(self):
        return list(self.collection.find({}).sort("category_id", 1))

    def list_enabled(self):
        return list(self.collection.find({"enabled": True}))

    def get(self, category_id):
        return self.collection.find_one({"category_id": category_id})

    def upsert(self, category_id, changes):
        # A field can't appear in both $set and $setOnInsert in the same
        # update (Mongo rejects that as a conflict) -- changes usually
        # already carries min_articles/min_images from a full form submit,
        # so only fall the defaults into $setOnInsert when changes omits them.
        now = datetime.now(timezone.utc)
        set_fields = {**changes, "updated_at": now}
        set_on_insert = {"category_id": category_id, "created_at": now}
        for key, value in (("min_articles", DEFAULT_MIN_ARTICLES), ("min_images", DEFAULT_MIN_IMAGES)):
            if key not in set_fields:
                set_on_insert[key] = value
        self.collection.update_one(
            {"category_id": category_id},
            {"$set": set_fields, "$setOnInsert": set_on_insert},
            upsert=True,
        )
        return self.get(category_id)

    def delete(self, category_id):
        self.collection.delete_one({"category_id": category_id})
