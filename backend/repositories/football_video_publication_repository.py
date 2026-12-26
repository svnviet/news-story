import uuid
from datetime import datetime, timezone

from pymongo.errors import DuplicateKeyError


PLATFORM = "youtube"


class FootballVideoPublicationRepository:
    """One row per news-nlp-sports video this service has tried to upload.
    Same field names as ``cluster_publications`` (ClusterPublicationRepository):
    the sports ``video_project_id`` is stored as ``video_generation_id`` and
    the sports cluster as ``cluster_id``. The sports service keeps no publish state, so this
    collection is the only record of what is already on YouTube.

    The unique ``video_generation_id`` is the guard against a duplicate upload:
    a row in any status, including ``failed``, blocks another reserve(). A
    failed upload is never retried automatically -- an earlier incident of
    duplicate real uploads came from retrying after a request that had
    actually gone through. Delete the row to allow a retry."""

    def __init__(self, db):
        self.collection = db.football_video_publications

    def ensure_indexes(self):
        # An earlier version of this collection had a unique index on
        # video_project_id. Rows no longer carry that field (it is stored as
        # video_generation_id), so every new row was null there and collided
        # with the first one: reserve() silently returned None and no video
        # was ever uploaded after the first. video_generation_id+platform
        # below is the real duplicate guard.
        try:
            self.collection.drop_index("video_project_id_1")
        except Exception:
            pass  # already gone
        self.collection.create_index("publication_id", unique=True)
        self.collection.create_index(
            [("video_generation_id", 1), ("platform", 1)], unique=True
        )
        self.collection.create_index([("cluster_id", 1), ("platform", 1)])
        self.collection.create_index([("platform", 1), ("status", 1)])
        self.collection.create_index("external_post_id")

    def get(self, video_project_id):
        return self.collection.find_one(
            {"video_generation_id": video_project_id, "platform": PLATFORM}
        )

    def known_ids(self, video_project_ids):
        return set(
            self.collection.distinct(
                "video_generation_id",
                {"video_generation_id": {"$in": list(video_project_ids)}, "platform": PLATFORM},
            )
        )

    def last_attempt_at(self, channel_id):
        """When this service last started an upload to the channel (any
        status), or None. Used for the per-channel gap between uploads."""
        row = self.collection.find_one(
            {"platform": PLATFORM, "destination_id": channel_id},
            sort=[("created_at", -1)],
            projection={"created_at": 1},
        )
        at = (row or {}).get("created_at")
        if at is not None and at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return at

    def list_uploading(self):
        return list(self.collection.find({"status": "uploading", "platform": PLATFORM}).sort("created_at", 1))

    def list_unnotified(self):
        """Published rows the sports service was not yet told about."""
        return list(
            self.collection.find(
                {"status": "published", "platform": PLATFORM, "sports_notified_at": None}
            ).sort("published_at", 1)
        )

    def mark_sports_notified(self, video_project_id):
        self._set(video_project_id, sports_notified_at=datetime.now(timezone.utc))

    def reserve(
        self,
        video_project_id,
        *,
        item_id,
        cluster_id,
        channel_id,
        schedule_id=None,
        title=None,
        obs=None,
    
    ):
        """The new row, or None when this video already has one. ``obs`` is
        the sports service's workflow/trace ids for the video, kept so later
        ticks keep reporting into the same run."""
        now = datetime.now(timezone.utc)
        doc = {
            "publication_id": f"publication_{uuid.uuid4().hex[:12]}",
            "cluster_id": cluster_id,
            "video_generation_id": video_project_id,
            "platform": PLATFORM,
            "destination_id": channel_id,
            "schedule_id": schedule_id,
            "schedule_item_id": None,
            "status": "reserved",
            "attempts": 1,
            "created_at": now,
            "updated_at": now,
            # football only
            "item_id": item_id,
            "title": title,
            "obs": obs,
            # set once PUT /videos/{id}/publication succeeded
            "sports_notified_at": None,
        }
        try:
            self.collection.insert_one(doc)
        except DuplicateKeyError:
            return None
        return doc

    def _set(self, video_project_id, **fields):
        self.collection.update_one(
            {"video_generation_id": video_project_id, "platform": PLATFORM},
            {"$set": {**fields, "updated_at": datetime.now(timezone.utc)}},
        )

    def mark_uploading(self, video_project_id, yb_job_id):
        self._set(video_project_id, status="uploading", upload_job_id=yb_job_id)

    def mark_published(self, video_project_id, *, external_post_id=None, public_url=None):
        self._set(
            video_project_id,
            status="published",
            external_post_id=external_post_id,
            public_url=public_url,
            published_at=datetime.now(timezone.utc),
        )

    def mark_failed(self, video_project_id, error):
        self._set(video_project_id, status="failed", last_error=str(error))
