class ScriptRepository:
    def __init__(self, db):
        self.collection = db.script_projects

    def get(self, project_id):
        return self.collection.find_one({"project_id": project_id})

    def find_draft(self, fact_sheet_id, revision):
        return self.collection.find_one({"fact_sheet_id": fact_sheet_id, "fact_sheet_revision": revision})

    def create(self, document):
        result = self.collection.insert_one(document)
        document["_id"] = result.inserted_id
        return document

    def update(self, project_id, changes):
        self.collection.update_one({"project_id": project_id}, {"$set": changes})
        return self.get(project_id)

    def ensure_indexes(self):
        self.collection.create_index("project_id", unique=True)
        self.collection.create_index([("fact_sheet_id", 1), ("fact_sheet_revision", 1)], unique=True)
