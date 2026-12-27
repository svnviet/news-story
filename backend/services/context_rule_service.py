"""Turns verdicts into rule trust, and admits a new rule only if nothing gets worse."""

from pipeline.entity.context_rules import CONDITIONS, COUNTRY, OTHER, RuleSet, case_key, context


def wilson(correct: int, total: int, z: float = 1.96) -> float:
    """Lower bound of the share of correct answers: few verdicts, low score."""
    if not total:
        return 0.0
    share, z2 = correct / total, z * z
    spread = z * ((share * (1 - share) + z2 / (4 * total)) / total) ** 0.5
    return round((share + z2 / (2 * total) - spread) / (1 + z2 / total), 3)


class ContextRuleService:
    def __init__(self, repository):
        self.repository = repository

    def seed(self, data: dict, examples: list[dict]) -> dict:
        self.repository.ensure_indexes()
        for name, values in data["classes"].items():
            self.repository.put_class(name, values)
        added = 0
        for word, entry in data["words"].items():
            self.repository.put_word(word, entry["canonical"], entry["default"])
            for rule in entry["rules"]:
                added += self.repository.add_rule(
                    {**rule, "id": f"{word}/{rule['id']}", "word": word, "status": "active"})
        stored = 0
        for row in examples:
            c = context(row["text"], row["start"], len(row["word"]))
            stored += self.repository.judge(
                f"{case_key(row['word'], c)}|seed{stored}", row["verdict"], "llm",
                {"word": row["word"], "text": row["text"], "start": row["start"], "seen": 1})
        return {"rules": added, "examples": stored, "evaluation": self.refresh()}

    def evaluate(self, data: dict | None = None) -> dict:
        rules, examples = RuleSet(data or self.repository.load()), self.repository.examples()
        wrong, used = [], {}
        for row in examples:
            if row["word"] not in rules.words:
                continue
            sense, rule_id, _ = rules.decide(row["word"], row["text"], row["start"])
            tally = used.setdefault(rule_id, [0, 0])
            tally[0] += sense == row["verdict"]
            tally[1] += 1
            if sense != row["verdict"]:
                wrong.append(row["key"])
        return {"examples": len(examples), "correct": len(examples) - len(wrong),
                "wrong": wrong, "by_rule": used}

    def refresh(self) -> dict:
        """Recompute each rule's trust; a rule more often wrong than right is switched off."""
        report = self.evaluate()
        disabled = []
        for entry in self.repository.load()["words"].values():
            for rule in entry["rules"]:
                correct, total = report["by_rule"].get(rule["id"], (0, 0))
                fields = {"correct": correct, "wrong": total - correct, "trust": wilson(correct, total)}
                if rule.get("status") == "active" and total - correct > correct:
                    fields["status"] = "disabled"
                    disabled.append(rule["id"])
                self.repository.update_rule(rule["id"], fields)
        return {"examples": report["examples"], "correct": report["correct"], "disabled": disabled}

    def export_review(self, limit: int) -> list[dict]:
        return [{**row, "verdict": ""} for row in self.repository.queue(limit)]

    def apply_labels(self, rows: list[dict], reviewer: str) -> dict:
        applied = sum(
            self.repository.judge(row["key"], row["verdict"], reviewer)
            for row in rows if row.get("verdict") in (COUNTRY, OTHER))
        return {"applied": applied, "skipped": len(rows) - applied, "evaluation": self.refresh()}

    def add_rules(self, proposals: list[dict]) -> list[dict]:
        """Each proposal ``{word, id, sense, when}`` is kept only if it fixes a
        stored example and breaks none."""
        results = []
        for proposal in proposals:
            word = proposal.get("word")
            data = self.repository.load()
            rule_id = f"{word}/{proposal.get('id')}"
            if word not in data["words"] or proposal.get("sense") not in (COUNTRY, OTHER) \
                    or not proposal.get("when") or set(proposal["when"]) - set(CONDITIONS) \
                    or any(r["id"] == rule_id for r in data["words"][word]["rules"]):
                results.append({"id": rule_id, "added": False, "reason": "invalid or already present"})
                continue
            rule = {"id": rule_id, "word": word, "sense": proposal["sense"],
                    "when": proposal["when"], "status": "active"}
            before = set(self.evaluate(data)["wrong"])
            data["words"][word]["rules"].append(rule)
            after = set(self.evaluate(data)["wrong"])
            broken, fixed = sorted(after - before), sorted(before - after)
            added = bool(fixed) and not broken
            if added:
                self.repository.add_rule(rule)
            results.append({"id": rule_id, "added": added, "fixed": len(fixed), "broken": broken[:5]})
        self.refresh()
        return results
