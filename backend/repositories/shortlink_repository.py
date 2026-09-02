from datetime import datetime, timezone


class ShortlinkRepository:
    """Short links created for a cluster's Tin360 funnel URL. One per
    (cluster_id, long_url) so re-running a publish reuses the existing
    short link instead of minting a new one for the same content.

    `service_endpoint` snapshots which shortlink service produced this
    record at creation time (not read from current config) -- so migrating
    SHORTLINK_SERVICE_URL to a new provider later doesn't retroactively
    misattribute old records, and it's always visible which service backs
    a given short_url."""

    def __init__(self, db):
        self.collection = db.shortlinks

    def ensure_indexes(self):
        self.collection.create_index([("cluster_id", 1), ("long_url", 1)], unique=True)

    def get(self, cluster_id, long_url):
        return self.collection.find_one(
            {"cluster_id": cluster_id, "long_url": long_url}
        )

    def create(self, cluster_id, long_url, short_url, service_endpoint, code=None):
        doc = {
            "cluster_id": cluster_id,
            "long_url": long_url,
            "short_url": short_url,
            "code": code,
            "service_endpoint": service_endpoint,
            "created_at": datetime.now(timezone.utc),
        }
        self.collection.insert_one(doc)
        return doc
