class ClusterRepository:
    def __init__(self, db):
        self.collection = db.story_clusters

    def get(self, cluster_id):
        return self.collection.find_one({"cluster_id": cluster_id})

    def create(self, document):
        self.collection.insert_one(document)
        return document

    def update(self, cluster_id, changes):
        self.collection.update_one({"cluster_id": cluster_id}, {"$set": changes})
        return self.get(cluster_id)

    def list(self, query=None, limit=100, sort=None):
        ordering = sort or [("last_activity_at", -1)]
        return list(self.collection.find(query or {}).sort(ordering).limit(limit))

    def find_candidates(self, category_id, since, limit):
        query = {
            "status": {"$in": ["developing", "active"]},
            "last_activity_at": {"$gte": since},
        }
        if category_id and category_id != "chua-xac-dinh":
            # Several RSS publishers do not provide a normalized category.
            # Keep their clusters eligible; similarity still decides whether
            # the actual event matches.
            query["category_id"] = {"$in": [category_id, None]}
        return list(
            self.collection.find(query).sort("last_activity_at", -1).limit(limit)
        )

    def ensure_indexes(self):
        self.collection.create_index("cluster_id", unique=True)
        self.collection.create_index(
            [("status", 1), ("category_id", 1), ("last_activity_at", -1)]
        )
        self.collection.create_index([("trend.level", 1), ("trend.score", -1)])
