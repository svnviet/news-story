from datetime import datetime, timezone


class EntityDictionaryRepository:
    """Reviewed and candidate entity names (``entity_dictionary``), plus the
    weekly quality reports (``entity_quality_reports``)."""

    def __init__(self, db):
        self.collection = db.entity_dictionary
        self.reports = db.entity_quality_reports
        self.judgments = db.entity_judgments

    def ensure_indexes(self):
        self.collection.create_index([("name", 1), ("type", 1)], unique=True)
        self.collection.create_index([("status", 1), ("count", -1)])
        self.judgments.create_index(
            [("part", 1), ("cluster_id", 1), ("type", 1), ("value", 1)], unique=True
        )
        self.judgments.create_index([("part", 1), ("type", 1), ("value", 1)])

    def reviewed(self) -> list[dict]:
        return list(
            self.collection.find(
                {"status": {"$in": ["approved", "rejected"]}},
                {"_id": 0, "name": 1, "type": 1, "canonical": 1, "status": 1},
            )
        )

    def candidates(self, limit: int, min_count: int = 3) -> list[dict]:
        return list(
            self.collection.find(
                {"status": "candidate", "count": {"$gte": min_count}},
                {"_id": 0, "name": 1, "type": 1, "count": 1, "examples": 1, "found_by": 1},
            )
            .sort("count", -1)
            .limit(limit)
        )

    def propose(self, records: list[dict]) -> int:
        """Add candidates; a term already reviewed only gets its count updated."""
        now = datetime.now(timezone.utc)
        created = 0
        for record in records:
            result = self.collection.update_one(
                {"name": record["name"], "type": record["type"]},
                {
                    "$set": {"examples": record["examples"], "seen_at": now},
                    "$max": {"count": record["count"]},
                    "$setOnInsert": {
                        "status": record.get("status", "candidate"),
                        "source": record.get("source", "mined"),
                        "created_at": now,
                    },
                },
                upsert=True,
            )
            created += result.upserted_id is not None
        return created

    def observe(self, records: list[dict]) -> None:
        """Names met during extraction: count them, keep the latest examples."""
        now = datetime.now(timezone.utc)
        for record in records:
            self.collection.update_one(
                {"name": record["name"], "type": record["type"]},
                {
                    "$inc": {"count": record["seen"]},
                    "$addToSet": {"found_by": {"$each": record["sources"]}},
                    "$push": {"examples": {"$each": record["examples"], "$slice": -3}},
                    "$set": {"seen_at": now},
                    "$setOnInsert": {"status": "candidate", "source": "observed", "created_at": now},
                },
                upsert=True,
            )

    def review(self, decisions: list[dict], reviewer: str) -> int:
        now = datetime.now(timezone.utc)
        for item in decisions:
            self.collection.update_one(
                {"name": item["name"], "type": item["type"]},
                {
                    "$set": {
                        "status": item["status"],
                        "canonical": item.get("canonical") or item["name"],
                        "reviewed_by": reviewer,
                        "reviewed_at": now,
                    },
                    "$setOnInsert": {"source": reviewer, "count": 0, "created_at": now},
                },
                upsert=True,
            )
        return len(decisions)

    def record_judgment(self, part: str, row: dict, value: str, reviewer: str) -> None:
        """One verdict per story and value: judging it again replaces the old one."""
        self.judgments.update_one(
            {"part": part, "cluster_id": row.get("cluster_id"), "type": row.get("type"), "value": value},
            {"$set": {"correct": row["correct"], "title": row.get("title"),
                      "reviewer": reviewer, "judged_at": datetime.now(timezone.utc)}},
            upsert=True,
        )

    def tally(self, kind: str, name: str) -> tuple[int, int]:
        """(correct, wrong) verdicts ever given to this name."""
        match = {"part": "entities", "type": kind, "value": name}
        return (
            self.judgments.count_documents({**match, "correct": True}),
            self.judgments.count_documents({**match, "correct": False}),
        )

    def get(self, name: str, kind: str) -> dict | None:
        return self.collection.find_one({"name": name, "type": kind}, {"_id": 0})

    def set_status(self, name: str, kind: str, status: str, evidence: dict) -> None:
        """Change made by accumulated verdicts; the history keeps it reversible."""
        now = datetime.now(timezone.utc)
        current = self.get(name, kind) or {}
        self.collection.update_one(
            {"name": name, "type": kind},
            {
                "$set": {"status": status, "reviewed_by": "verdicts", "reviewed_at": now,
                         "canonical": current.get("canonical") or name},
                "$push": {"history": {"from": current.get("status"), "to": status, "at": now, **evidence}},
                "$setOnInsert": {"source": "verdicts", "count": 0, "created_at": now},
            },
            upsert=True,
        )

    def wrong_cases(self, limit: int) -> list[dict]:
        return list(
            self.judgments.find({"correct": False}, {"_id": 0}).sort("judged_at", -1).limit(limit)
        )

    def status_counts(self) -> dict:
        return {
            row["_id"]: row["n"]
            for row in self.collection.aggregate(
                [{"$group": {"_id": "$status", "n": {"$sum": 1}}}]
            )
        }

    def save_report(self, report: dict) -> None:
        self.reports.insert_one({**report, "created_at": datetime.now(timezone.utc)})

    def recent_reports(self, kind: str, limit: int = 2) -> list[dict]:
        return list(
            self.reports.find({"kind": kind}, {"_id": 0}).sort("created_at", -1).limit(limit)
        )
