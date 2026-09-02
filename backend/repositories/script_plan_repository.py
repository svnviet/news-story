class ScriptPlanRepository:
    def __init__(self, db):
        self.collection = db.script_plans

    def get(self, plan_id):
        return self.collection.find_one({"script_plan_id": plan_id})

    def get_latest_for_cluster(self, cluster_id):
        return self.collection.find_one(
            {"cluster_id": cluster_id}, sort=[("created_at", -1)]
        )

    def find_existing(self, fact_sheet_id, revision):
        return self.collection.find_one(
            {"fact_sheet_id": fact_sheet_id, "fact_sheet_revision": revision}
        )

    def create(self, document):
        result = self.collection.insert_one(document)
        document["_id"] = result.inserted_id
        return document

    def update(self, plan_id, changes):
        self.collection.update_one({"script_plan_id": plan_id}, {"$set": changes})
        return self.get(plan_id)

    def ensure_indexes(self):
        self.collection.create_index("script_plan_id", unique=True)
        self.collection.create_index(
            [("fact_sheet_id", 1), ("fact_sheet_revision", 1)], unique=True
        )
        self.collection.create_index([("cluster_id", 1), ("created_at", -1)])
