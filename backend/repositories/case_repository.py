import uuid
from datetime import datetime, timezone


class CaseRepository:
    """One row per legal case. `case_id` is its own uuid, NOT the seed
    cluster's id: the seed is whichever cluster the worker picked first and
    can be closed or merged later, which must not split one case in two."""

    def __init__(self, db):
        self.collection = db.cases

    def get(self, case_id):
        return self.collection.find_one({"case_id": case_id})

    def get_by_seed(self, seed_cluster_id):
        return self.collection.find_one({"seed_cluster_id": seed_cluster_id})

    def create(self, seed_cluster_id, title, now=None):
        now = now or datetime.now(timezone.utc)
        case = {
            "case_id": uuid.uuid4().hex,
            "seed_cluster_id": seed_cluster_id,
            "title": title,
            "link_reason": None,
            "created_at": now,
            "updated_at": now,
        }
        self.collection.insert_one(case)
        return case

    def update(self, case_id, changes):
        self.collection.update_one({"case_id": case_id}, {"$set": changes})
        return self.get(case_id)

    def ensure_indexes(self):
        self.collection.create_index("case_id", unique=True)
        self.collection.create_index("seed_cluster_id")
