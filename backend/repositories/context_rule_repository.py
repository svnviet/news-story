"""Context rules, their word lists, and the cases seen and reviewed."""

from datetime import datetime, timezone


class ContextRuleRepository:
    def __init__(self, db):
        self.words = db.entity_context_words
        self.classes = db.entity_context_classes
        self.rules = db.entity_context_rules
        self.cases = db.entity_context_cases

    def ensure_indexes(self):
        self.words.create_index("word", unique=True)
        self.classes.create_index("name", unique=True)
        self.rules.create_index("id", unique=True)
        self.cases.create_index("key", unique=True)
        self.cases.create_index([("verdict", 1), ("review", 1), ("seen", -1)])

    def load(self) -> dict:
        words = {
            w["word"]: {"canonical": w["canonical"], "default": w["default"], "rules": []}
            for w in self.words.find({}, {"_id": 0})
        }
        for rule in self.rules.find({}, {"_id": 0}).sort("id", 1):
            if rule["word"] in words:
                words[rule["word"]]["rules"].append(rule)
        return {"classes": {c["name"]: c["values"] for c in self.classes.find()}, "words": words}

    def put_word(self, word: str, canonical: str, default: str):
        self.words.update_one({"word": word}, {"$setOnInsert": {"canonical": canonical, "default": default}},
                              upsert=True)

    def put_class(self, name: str, values: list[str]):
        self.classes.update_one({"name": name}, {"$addToSet": {"values": {"$each": values}}}, upsert=True)

    def add_rule(self, rule: dict) -> bool:
        result = self.rules.update_one(
            {"id": rule["id"]},
            {"$setOnInsert": {**rule, "created_at": datetime.now(timezone.utc)}}, upsert=True)
        return result.upserted_id is not None

    def update_rule(self, rule_id: str, fields: dict):
        self.rules.update_one({"id": rule_id}, {"$set": fields})

    def observe(self, records: list[dict]) -> None:
        now = datetime.now(timezone.utc)
        for record in records:
            update = {
                "$inc": {"seen": record["seen"]},
                "$set": {"seen_at": now, "guess": record["guess"], "rule": record["rule"]},
                "$setOnInsert": {"word": record["word"], "text": record["text"],
                                 "start": record["start"], "created_at": now},
            }
            update["$set" if record["review"] else "$setOnInsert"]["review"] = record["review"]
            self.cases.update_one({"key": record["key"]}, update, upsert=True)

    def queue(self, limit: int) -> list[dict]:
        return list(self.cases.find(
            {"verdict": None, "review": True},
            {"_id": 0, "key": 1, "word": 1, "text": 1, "start": 1, "guess": 1, "rule": 1, "seen": 1},
        ).sort("seen", -1).limit(limit))

    def judge(self, key: str, verdict: str, reviewer: str, fields: dict | None = None) -> bool:
        """A person's verdict is never replaced by a model's."""
        current = self.cases.find_one({"key": key}, {"reviewer": 1})
        if current and current.get("reviewer") == "human" and reviewer != "human":
            return False
        if not current and not fields:
            return False
        self.cases.update_one(
            {"key": key},
            {"$set": {"verdict": verdict, "reviewer": reviewer, "judged_at": datetime.now(timezone.utc)},
             "$setOnInsert": fields or {}},
            upsert=bool(fields))
        return True

    def examples(self) -> list[dict]:
        return list(self.cases.find({"verdict": {"$ne": None}},
                                    {"_id": 0, "key": 1, "word": 1, "text": 1, "start": 1, "verdict": 1}))

    def counts(self) -> dict:
        return {"cases": self.cases.count_documents({}),
                "judged": self.cases.count_documents({"verdict": {"$ne": None}}),
                "waiting": self.cases.count_documents({"verdict": None, "review": True})}
