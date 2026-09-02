import uuid
from datetime import datetime, timezone

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError


class ClusterPublicationRepository:
    """One publication lifecycle per (cluster, upload platform)."""

    def __init__(self, db):
        self.collection = db.cluster_publications

    def ensure_indexes(self):
        self.collection.create_index("publication_id", unique=True)
        self.collection.create_index([("cluster_id", 1), ("platform", 1)], unique=True)
        self.collection.create_index([("platform", 1), ("status", 1)])

    def get(self, cluster_id, platform):
        return self.collection.find_one(
            {"cluster_id": cluster_id, "platform": self._platform(platform)}
        )

    def list_for_cluster(self, cluster_id):
        return list(
            self.collection.find({"cluster_id": cluster_id}).sort("created_at", 1)
        )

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
        destination_id=None,
        schedule_id=None,
        schedule_item_id=None,
    ):
        """Atomically reserves a platform publication.

        Returns the reserved document when this caller may upload. Existing
        reserved/uploading/published publications return None. A failed row
        is reclaimed in place so retries never create a second mapping.
        """
        platform = self._platform(platform)
        now = datetime.now(timezone.utc)
        publication_id = f"publication_{uuid.uuid4().hex[:12]}"
        try:
            self.collection.insert_one(
                {
                    "publication_id": publication_id,
                    "cluster_id": cluster_id,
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
                {"cluster_id": cluster_id, "platform": platform, "status": "failed"},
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
