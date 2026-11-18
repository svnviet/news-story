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

    def latest_for_clusters(self, cluster_ids):
        """{cluster_id: latest-revision sheet} for many clusters in one query."""
        latest = {}
        for sheet in self.collection.find({"cluster_id": {"$in": list(cluster_ids)}}):
            current = latest.get(sheet["cluster_id"])
            if current is None or sheet.get("revision", 0) > current.get("revision", 0):
                latest[sheet["cluster_id"]] = sheet
        return latest

    def summaries_for_clusters(self, cluster_ids):
        """{cluster_id: {revision, fact_count, fact_words}} of each cluster's
        latest sheet, computed inside MongoDB so no fact text crosses the wire
        (the catalog only needs counts). Clusters whose latest sheet has no
        facts are absent from the result."""
        pipeline = [
            {"$match": {"cluster_id": {"$in": list(cluster_ids)}}},
            {"$sort": {"cluster_id": 1, "revision": -1}},
            {
                "$group": {
                    "_id": "$cluster_id",
                    "revision": {"$first": "$revision"},
                    "facts": {
                        "$first": {
                            "$concatArrays": [
                                {"$ifNull": ["$confirmed_facts", []]},
                                {"$ifNull": ["$single_source_facts", []]},
                            ]
                        }
                    },
                }
            },
            {"$unwind": "$facts"},
            {
                "$project": {
                    "revision": 1,
                    "words": {
                        "$size": {
                            "$filter": {
                                "input": {
                                    "$split": [
                                        {"$ifNull": ["$facts.sentence", {"$ifNull": ["$facts.value", ""]}]},
                                        " ",
                                    ]
                                },
                                "as": "word",
                                "cond": {"$ne": ["$$word", ""]},
                            }
                        }
                    },
                }
            },
            {
                "$group": {
                    "_id": "$_id",
                    "revision": {"$first": "$revision"},
                    "fact_count": {"$sum": 1},
                    "fact_words": {"$sum": "$words"},
                }
            },
        ]
        return {
            row["_id"]: {
                "revision": row["revision"],
                "fact_count": row["fact_count"],
                "fact_words": row["fact_words"],
            }
            for row in self.collection.aggregate(pipeline)
        }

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
