"""Label, compare, and hand the result back to NLP processing."""


class LearningService:
    def __init__(self, kie, store):
        self.kie, self.store = kie, store

    def queue(self, kind, status="candidate", limit=50, query="", fresh=False):
        return self.kie.queue(kind, status, limit, query, fresh)

    def facts(self, limit=20, unnamed=True):
        return self.kie.facts(limit, unnamed)

    def annotate_fact(self, body: dict):
        return self.kie.annotate_fact(body)

    def label(self, kind, key, judgment, reviewer, entity_type="", canonical="", reviewer_type="HUMAN"):
        """KIE takes the label first; only an accepted label is recorded."""
        result = self.kie.label({"kind": kind, "key": key, "judgment": judgment, "reviewer": reviewer,
                                 "type": entity_type, "canonical": canonical,
                                 "reviewer_type": reviewer_type})
        self.store.add_label({"kind": kind, "item_key": key, "text": result["text"], "type": entity_type,
                              "canonical": canonical, "judgment": judgment, "reviewer": reviewer,
                              "reviewer_type": reviewer_type})
        return result

    @staticmethod
    def summary(report: dict) -> dict:
        """The figures worth following from one comparison to the next."""
        figures = {}
        for kind, grades in report["entities"].items():
            total = sum(grades.values())
            for grade in ("confirmed", "rejected", "truncated"):
                figures[f"{kind} {grade} %"] = round(100 * grades[grade] / total, 2) if total else 0.0
        for kind, row in report["reference_recall"].items():
            figures[f"{kind} recall %"] = None if row["recall"] is None else round(100 * row["recall"], 1)
        facts = report["facts"]
        for name in ("no_entity", "boilerplate", "fragment", "duplicate"):
            figures[f"fact {name} %"] = round(100 * facts[name] / facts["total"], 2) if facts["total"] else 0.0
        return figures

    def compare(self) -> dict:
        self.store.add_comparison(self.kie.grade_story_api())
        return self.latest_comparison()

    def latest_comparison(self) -> dict:
        rows = self.store.comparisons(2)
        if not rows:
            return {"figures": [], "top_errors": [], "clusters": 0, "at": None}
        now = self.summary(rows[0]["report"])
        before = self.summary(rows[1]["report"]) if len(rows) > 1 else {}
        return {
            "clusters": rows[0]["report"]["clusters"], "at": rows[0]["created_at"],
            "figures": [{"name": k, "now": v, "before": before.get(k)} for k, v in now.items()],
            "top_errors": rows[0]["report"]["top_errors"],
        }

    def feedback(self) -> list[dict]:
        """People's entity labels, in the form ``backend/entity_vocab.py review-apply``
        reads. Writing it to story-api's database stays a deliberate step."""
        status = {"TRUE": "approved", "FALSE": "rejected"}
        return [{"name": r["item_key"], "type": r["type"], "status": status[r["judgment"]],
                 "canonical": r["canonical"]}
                for r in self.store.latest_entity_labels() if r["judgment"] in status]
