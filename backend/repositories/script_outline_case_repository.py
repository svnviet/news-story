from datetime import datetime, timezone


class ScriptOutlineCaseRepository:
    """How the script writer changed a proposed outline, one case per video
    project, kept in the "ml" database. A case is only evidence: nothing reads
    it into a rule until a person has reviewed it."""

    UNREVIEWED = "unreviewed"

    def __init__(self, db):
        self.collection = db.script_outline_cases

    def ensure_indexes(self):
        self.collection.create_index([("review_status", 1), ("recorded_at", -1)])

    def add(self, project_id: str, document: dict) -> None:
        # $setOnInsert: a later poll never overwrites a case someone reviewed.
        self.collection.update_one(
            {"_id": project_id},
            {"$setOnInsert": {**document, "review_status": self.UNREVIEWED,
                              "recorded_at": datetime.now(timezone.utc)}},
            upsert=True,
        )
