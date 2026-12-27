import hashlib
from datetime import datetime, timezone


class EntityCorpusRepository:
    """Sentences with every entity marked, kept for good (``entity_training_sentences``):
    article extractions expire, training data must not."""

    def __init__(self, db):
        self.collection = db.entity_training_sentences

    def ensure_indexes(self):
        self.collection.create_index([("labeled_by", 1), ("split", 1)])

    def add(self, text: str, predicted: list[dict]) -> bool:
        key = hashlib.sha256(text.encode()).hexdigest()
        # One sentence in five is held out, decided by its text alone.
        split = "test" if int(key[:8], 16) % 5 == 0 else "train"
        result = self.collection.update_one(
            {"_id": key},
            {"$setOnInsert": {"text": text, "predicted": predicted, "gold": None, "labeled_by": None,
                              "split": split, "created_at": datetime.now(timezone.utc)}},
            upsert=True,
        )
        return result.upserted_id is not None

    def unlabeled(self, limit: int) -> list[dict]:
        return list(self.collection.find({"labeled_by": None}).sort("_id", 1).limit(limit))

    def labeled(self, split: str | None = None) -> list[dict]:
        query = {"labeled_by": {"$ne": None}}
        if split:
            query["split"] = split
        return list(self.collection.find(query).sort("_id", 1))

    def get(self, key: str) -> dict | None:
        return self.collection.find_one({"_id": key})

    def label(self, key: str, spans: list[dict], reviewer: str) -> None:
        self.collection.update_one(
            {"_id": key},
            {"$set": {"gold": spans, "labeled_by": reviewer, "labeled_at": datetime.now(timezone.utc)}},
        )

    def counts(self) -> dict:
        labeled = {"labeled_by": {"$ne": None}}
        return {
            "sentences": self.collection.count_documents({}),
            "train": self.collection.count_documents({**labeled, "split": "train"}),
            "test": self.collection.count_documents({**labeled, "split": "test"}),
        }
