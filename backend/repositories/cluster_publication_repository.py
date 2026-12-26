import re
import uuid
from datetime import datetime, timezone

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError


class ClusterPublicationRepository:
    """One publication lifecycle per (video generation, upload platform) --
    deliberately NOT per (cluster, platform). A cluster's video can be
    regenerated (retry/rebuild) after an earlier generation of the same
    cluster was already published; that new generation is a distinct video
    and must be independently uploadable, not permanently blocked by the
    cluster's publish history. Confirmed real-world hit 2026-09-18: cluster
    769c6858's video was regenerated after an earlier upload, and the old
    per-cluster uniqueness rejected the new upload with
    PublicationAlreadyExists even though it was a different video.
    video_generation_id (VideoJobRepository.set_generating, a fresh
    f"video_{uuid4}" every time generation starts) is the right key -- it's
    already how the rest of the video pipeline distinguishes one generation
    attempt of a cluster from another."""

    def __init__(self, db):
        self.collection = db.cluster_publications

    def ensure_indexes(self):
        self.collection.create_index("publication_id", unique=True)
        # Superseded by video_generation_id_1_platform_1 below (2026-09-18) --
        # drop_index no-ops if it's already gone from a prior run.
        try:
            self.collection.drop_index("cluster_id_1_platform_1")
        except Exception:
            pass
        self.collection.create_index(
            [("video_generation_id", 1), ("platform", 1)], unique=True
        )
        # Not unique -- a cluster can now have more than one publication
        # (one per video_generation_id). Kept for get()/list_for_cluster().
        self.collection.create_index([("cluster_id", 1), ("platform", 1)])
        self.collection.create_index([("platform", 1), ("status", 1)])
        self.collection.create_index("external_post_id")

    def get(self, cluster_id, platform):
        """Most recent publication for this cluster+platform. A cluster can
        have more than one now (see class docstring) -- callers that track
        "the" publication for an in-flight upload always mean the latest
        one, since a new reserve() for a fresh video_generation_id is a
        separate row, not an update to an older generation's row."""
        return self.collection.find_one(
            {"cluster_id": cluster_id, "platform": self._platform(platform)},
            sort=[("created_at", -1)],
        )

    def current(self, cluster_id, platform, video_generation_id):
        """The publication of one video generation. get() is only the fallback
        for a job from before generations had ids: a cluster's other videos
        can be published too, so "the latest" may belong to another one."""
        if not video_generation_id:
            return self.get(cluster_id, platform)
        return self.collection.find_one(
            {
                "video_generation_id": video_generation_id,
                "platform": self._platform(platform),
            }
        )

    def find_by_external_post_id(self, external_post_id):
        """Publications of one platform video id (a YouTube video id), newest
        first. Falls back to the tail of public_url for rows published before
        external_post_id was recorded."""
        return list(
            self.collection.find(
                {
                    "$or": [
                        {"external_post_id": external_post_id},
                        {"public_url": {"$regex": f"[=/]{re.escape(external_post_id)}$"}},
                    ]
                }
            ).sort("created_at", -1)
        )

    def published_cluster_ids(self, cluster_ids):
        return set(
            self.collection.distinct(
                "cluster_id",
                {"cluster_id": {"$in": list(cluster_ids)}, "status": "published"},
            )
        )

    def list_for_cluster(self, cluster_id):
        return list(
            self.collection.find({"cluster_id": cluster_id}).sort("created_at", 1)
        )

    def last_attempt_at(self, platform, destination_id):
        """When reserve() last ran for this platform+channel, across every
        status -- including "failed". A failed reserve still made a real
        publish() call against the provider's API, so it counts the same
        as a successful one for spacing out how often this channel is hit."""
        platform = self._platform(platform)
        doc = self.collection.find_one(
            {"platform": platform, "destination_id": destination_id},
            sort=[("created_at", -1)],
        )
        return doc["created_at"] if doc else None

    @staticmethod
    def _platform(platform):
        value = str(platform).strip().lower()
        if not value:
            raise ValueError("platform is required")
        return value

    def reserve(
        self,
        cluster_id,
        platform,
        *,
        video_generation_id,
        destination_id=None,
        schedule_id=None,
        schedule_item_id=None,
    ):
        """Atomically reserves a platform publication for one specific video
        generation (see class docstring for why this is keyed on
        video_generation_id, not cluster_id).

        Returns the reserved document when this caller may upload. An
        existing reserved/uploading/published publication for this SAME
        video_generation_id returns None -- a different (e.g. regenerated)
        video_generation_id for the same cluster is unaffected. A failed row
        for this generation is reclaimed in place so retries never create a
        second mapping.
        """
        platform = self._platform(platform)
        now = datetime.now(timezone.utc)
        publication_id = f"publication_{uuid.uuid4().hex[:12]}"
        try:
            self.collection.insert_one(
                {
                    "publication_id": publication_id,
                    "cluster_id": cluster_id,
                    "video_generation_id": video_generation_id,
                    "platform": platform,
                    "destination_id": destination_id,
                    "schedule_id": schedule_id,
                    "schedule_item_id": schedule_item_id,
                    "status": "reserved",
                    "attempts": 1,
                    "created_at": now,
                    "updated_at": now,
                }
            )
            return self.collection.find_one({"publication_id": publication_id})
        except DuplicateKeyError:
            return self.collection.find_one_and_update(
                {
                    "video_generation_id": video_generation_id,
                    "platform": platform,
                    "status": "failed",
                },
                {
                    "$set": {
                        "status": "reserved",
                        "destination_id": destination_id,
                        "schedule_id": schedule_id,
                        "schedule_item_id": schedule_item_id,
                        "last_error": None,
                        "updated_at": now,
                    },
                    "$inc": {"attempts": 1},
                },
                return_document=ReturnDocument.AFTER,
            )

    def mark_uploading(self, publication_id, upload_job_id):
        self.collection.update_one(
            {"publication_id": publication_id},
            {
                "$set": {
                    "status": "uploading",
                    "upload_job_id": upload_job_id,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )

    def mark_published(self, publication_id, *, external_post_id=None, public_url=None):
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"publication_id": publication_id},
            {
                "$set": {
                    "status": "published",
                    "external_post_id": external_post_id,
                    "public_url": public_url,
                    "published_at": now,
                    "updated_at": now,
                }
            },
        )

    def mark_failed(self, publication_id, error):
        self.collection.update_one(
            {"publication_id": publication_id},
            {
                "$set": {
                    "status": "failed",
                    "last_error": str(error),
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
