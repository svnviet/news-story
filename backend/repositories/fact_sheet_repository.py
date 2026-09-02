class FactSheetRepository:
    def __init__(self, db):
        self.collection = db.fact_sheets

    def get(self, fact_sheet_id):
        from .source_item_repository import mongo_id

        return self.collection.find_one({"_id": mongo_id(fact_sheet_id)})

    def get_latest(self, cluster_id):
        return self.collection.find_one(
            {"cluster_id": cluster_id}, sort=[("revision", -1)]
        )

    def create(self, document):
        self.collection.update_many(
            {"cluster_id": document["cluster_id"], "status": {"$ne": "superseded"}},
            {"$set": {"status": "superseded"}},
        )
        result = self.collection.insert_one(document)
        document["_id"] = result.inserted_id
        return document

    def replace_fact(self, fact_sheet_id, fact_id, changes):
        sheet = self.get(fact_sheet_id)
        if not sheet:
            return None
        for field in ("confirmed_facts", "single_source_facts"):
            for fact in sheet.get(field, []):
                if fact["fact_id"] == fact_id:
                    fact.update(changes)
        self.collection.replace_one({"_id": sheet["_id"]}, sheet)
        return sheet

    def ensure_indexes(self):
        self.collection.create_index([("cluster_id", 1), ("revision", 1)], unique=True)
