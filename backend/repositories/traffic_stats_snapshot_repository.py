import json
from datetime import datetime, timezone


class TrafficStatsSnapshotRepository:
    """One stored traffic-stats result per (window, VN calendar day): the
    dashboard reads it instead of re-aggregating the raw traffic collections
    on every request, and it is recomputed at most once a day.

    The result is kept as a JSON string, not a nested document: it has
    dynamic dict keys (countries, referrers, hit classes) and Mongo rejects
    keys containing '.' or starting with '$'."""

    def __init__(self, db):
        self.collection = db.traffic_stats_snapshots

    def ensure_indexes(self):
        self.collection.create_index([("window", 1), ("day", 1)], unique=True)

    def get(self, window: int, day: str) -> dict | None:
        row = self.collection.find_one({"window": window, "day": day})
        return json.loads(row["payload_json"]) if row else None

    def save(self, window: int, day: str, payload: dict) -> None:
        self.collection.update_one(
            {"window": window, "day": day},
            {
                "$set": {
                    "payload_json": json.dumps(payload, ensure_ascii=False),
                    "computed_at": datetime.now(timezone.utc),
                }
            },
            upsert=True,
        )
