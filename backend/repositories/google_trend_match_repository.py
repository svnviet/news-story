from datetime import datetime, timezone


class GoogleTrendMatchRepository:
    def __init__(self, db):
        self.collection = db.google_trend_matches

    def ensure_indexes(self):
        self.collection.create_index([("trend_id", 1), ("cluster_id", 1)], unique=True)
        self.collection.create_index([("cluster_id", 1), ("active", 1)])
        self.collection.create_index(
            [("trend_id", 1), ("active", 1), ("match_score", -1)]
        )

    def cluster_ids_for_trend(self, trend_id, limit=100):
        return [
            match["cluster_id"]
            for match in self.collection.find(
                {"trend_id": trend_id, "active": True}, {"cluster_id": 1}
            )
            .sort([("match_score", -1), ("matched_at", 1)])
            .limit(limit)
        ]

    def upsert(self, *, trend, cluster_id, source_item_id, match_score, matched_terms):
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"trend_id": trend["trend_id"], "cluster_id": cluster_id},
            {
                "$set": {
                    "keyword": trend["keyword"],
                    "geo": trend["geo"],
                    "cluster_id": cluster_id,
                    "matched_terms": matched_terms,
                    "traffic_value": trend.get("approx_traffic_value", 0),
                    "trend_started_at": trend.get("started_at"),
                    "last_source_item_id": source_item_id,
                    "active": trend.get("active", True),
                    "matched_at": now,
                    "algorithm_version": "google-trend-match-v1",
                },
                "$max": {"match_score": match_score},
                "$addToSet": {"source_item_ids": source_item_id},
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
        )
        return self.collection.find_one(
            {"trend_id": trend["trend_id"], "cluster_id": cluster_id}
        )

    def keywords_for_cluster(self, cluster_id):
        return [
            item["keyword"]
            for item in self.collection.find(
                {"cluster_id": cluster_id, "active": True}
            ).sort("match_score", -1)
        ]
