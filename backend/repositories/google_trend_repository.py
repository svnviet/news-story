import hashlib
from datetime import datetime, timezone


class GoogleTrendRepository:
    def __init__(self, db):
        self.collection = db.google_trends

    def ensure_indexes(self):
        self.collection.create_index([("geo", 1), ("keyword_key", 1)], unique=True)
        self.collection.create_index(
            [("geo", 1), ("active", 1), ("approx_traffic_value", -1)]
        )
        self.collection.create_index("last_seen_at")

    def sync(self, trends, *, geo, observed_at=None):
        observed_at = observed_at or datetime.now(timezone.utc)
        keys = []
        for trend in trends:
            document = trend.model_dump()
            key = self.keyword_key(trend.keyword)
            keys.append(key)
            trend_id = hashlib.sha256(f"{geo}:{key}".encode()).hexdigest()[:24]
            self.collection.update_one(
                {"geo": geo, "keyword_key": key},
                {
                    "$set": {
                        **document,
                        "trend_id": trend_id,
                        "keyword_key": key,
                        "active": True,
                        "last_seen_at": observed_at,
                        "updated_at": observed_at,
                    },
                    "$setOnInsert": {"first_seen_at": observed_at},
                },
                upsert=True,
            )
        self.collection.update_many(
            {"geo": geo, "keyword_key": {"$nin": keys}, "active": True},
            {"$set": {"active": False, "updated_at": observed_at}},
        )
        return len(keys)

    def list(self, *, geo="VN", active=True, limit=100):
        query = {"geo": geo}
        if active is not None:
            query["active"] = active
        return list(
            self.collection.find(query)
            .sort([("approx_traffic_value", -1), ("started_at", -1)])
            .limit(max(1, min(int(limit), 500)))
        )

    @staticmethod
    def keyword_key(keyword):
        return " ".join(str(keyword).casefold().split())
