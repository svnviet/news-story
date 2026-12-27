"""Weekly measurement of entity, cluster and fact quality, and dictionary upkeep."""

import random
from datetime import datetime, timedelta, timezone

from pipeline.entity.mining import TermMiner
from pipeline.entity.vocabulary import TYPES, Vocabulary
from settings.constants import VN_SURNAMES
from settings.entity_seed import GENERIC_ORGANIZATIONS, JUNK_NAMES, SEED_TERMS

_FIELDS = {"PERSON": "people", "ORGANIZATION": "organizations", "LOCATION": "locations"}
_REVIEW_STATUSES = ("approved", "rejected")
# A full name this frequent is certainly a person: no review needed.
_AUTO_APPROVE_PERSON_COUNT = 15
# Correct minus wrong verdicts needed to approve (+) or reject (-) a name.
_VERDICT_MARGIN = 3
_VALUE_KEYS = {"entities": "name", "clusters": "cluster_id", "facts": "sentence"}


class EntityQualityService:
    def __init__(self, dictionary, clusters, source_items, memberships, fact_sheets):
        self.dictionary = dictionary
        self.clusters = clusters
        self.source_items = source_items
        self.memberships = memberships
        self.fact_sheets = fact_sheets

    # -- dictionary ---------------------------------------------------------

    def seed(self) -> int:
        self.dictionary.ensure_indexes()
        return self.dictionary.propose(
            [{**term, "count": 0, "examples": [], "status": "approved", "source": "seed"} for term in SEED_TERMS]
        )

    def mine(self, days: int, min_count: int) -> dict:
        miner, seen = TermMiner(), 0
        since = datetime.now(timezone.utc) - timedelta(days=days)
        for item in self.source_items.find(
            {"first_seen_at": {"$gte": since}}, {"title_raw": 1, "summary_raw": 1}
        ):
            miner.add(f"{item.get('title_raw') or ''}\n{item.get('summary_raw') or ''}")
            seen += 1
        records = miner.candidates(min_count)
        for record in records:
            name = record["name"].split()
            if record["type"] == "PERSON" and len(name) in (3, 4) and name[0] in VN_SURNAMES \
                    and record["count"] >= _AUTO_APPROVE_PERSON_COUNT:
                record.update(status="approved", source="auto")
        return {"articles": seen, "proposed": len(records), "new": self.dictionary.propose(records)}

    def mine_stored(self, extractions, min_count: int) -> dict:
        """Queue the names already extracted and stored, for review. Always as
        candidates: nothing here changes extraction until a reviewer decides."""
        rows = list(extractions.aggregate([
            {"$unwind": "$entities"},
            {"$group": {
                "_id": {"type": "$entities.type", "name": "$entities.canonical"},
                "count": {"$sum": 1},
                "first": {"$min": "$_id"},
                "last": {"$max": "$_id"},
            }},
            {"$match": {"count": {"$gte": min_count}}},
        ], allowDiskUse=True))
        rows = [r for r in rows
                if r["_id"].get("type") in TYPES and 0 < len(r["_id"].get("name") or "") <= 120]
        ids = list({r[key] for r in rows for key in ("first", "last")})
        sentences = {}
        for start in range(0, len(ids), 1000):
            for doc in extractions.find({"_id": {"$in": ids[start:start + 1000]}}, {"evidence_units.text": 1}):
                sentences[doc["_id"]] = [u.get("text") or "" for u in doc.get("evidence_units") or []]
        records = []
        for row in rows:
            name, examples = row["_id"]["name"], []
            for key in ("first", "last"):
                found = next((s for s in sentences.get(row[key], []) if name in s), None)
                if found and found[:300] not in examples:
                    examples.append(found[:300])
            records.append({"name": name, "type": row["_id"]["type"], "count": row["count"],
                            "examples": examples, "source": "stored"})
        return {"names": len(records), "new": self.dictionary.propose(records)}

    def export_review(self, limit: int) -> list[dict]:
        return [
            {**record, "status": "", "canonical": ""} for record in self.dictionary.candidates(limit)
        ]

    def apply_review(self, decisions: list[dict], reviewer: str) -> dict:
        valid = [
            d for d in decisions
            if d.get("name") and d.get("type") in TYPES and d.get("status") in _REVIEW_STATUSES
        ]
        return {"applied": self.dictionary.review(valid, reviewer), "skipped": len(decisions) - len(valid)}

    # -- measurement --------------------------------------------------------

    def _recent_clusters(self, days: int) -> list[dict]:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        return list(
            self.clusters.find(
                {"last_activity_at": {"$gte": since}},
                {"_id": 0, "cluster_id": 1, "canonical_title": 1, "entities": 1,
                 "category_id": 1, "article_count": 1},
            )
        )

    @staticmethod
    def measure(clusters: list[dict], vocabulary: Vocabulary | None = None) -> dict:
        """Shares of obviously wrong names. With ``vocabulary``: what the
        stored names would look like after applying it (titles only)."""
        counts = dict.fromkeys(("organizations", "generic_organizations", "people",
                                "one_word_people", "junk", "locations", "aliased_locations"), 0)
        for cluster in clusters:
            names = {kind: list((cluster.get("entities") or {}).get(field) or [])
                     for kind, field in _FIELDS.items()}
            if vocabulary:
                names = vocabulary.apply(cluster.get("canonical_title") or "", names)
            counts["organizations"] += len(names["ORGANIZATION"])
            counts["generic_organizations"] += sum(n in GENERIC_ORGANIZATIONS for n in names["ORGANIZATION"])
            counts["people"] += len(names["PERSON"])
            counts["one_word_people"] += sum(" " not in n for n in names["PERSON"])
            counts["locations"] += len(names["LOCATION"])
            counts["aliased_locations"] += sum(n in ("Hồ Chí Minh", "Thành phố Hồ Chí Minh") for n in names["LOCATION"])
            counts["junk"] += sum(n in JUNK_NAMES for values in names.values() for n in values)
        return counts

    def report(self, days: int, sample: int, seed: int | None = None) -> tuple[dict, dict]:
        """Automatic metrics, and a random sample for a reviewer to judge."""
        clusters = self._recent_clusters(days)
        news = [c for c in clusters if not c["cluster_id"].startswith("gov-")]
        metrics = {
            "kind": "metrics",
            "days": days,
            "clusters": len(clusters),
            "single_article": sum(c.get("article_count", 0) <= 1 for c in clusters),
            "without_category": sum(not c.get("category_id") for c in news),
            "names": self.measure(clusters),
            "dictionary": self.dictionary.status_counts(),
        }
        previous = self.dictionary.recent_reports("metrics", 1)
        self.dictionary.save_report(metrics)
        metrics["previous"] = previous[0] if previous else None
        return metrics, self._sample(news, sample, random.Random(seed))

    def _sample(self, clusters, size, rng) -> dict:
        with_names = [c for c in clusters if any((c.get("entities") or {}).values())]
        multi = [c for c in clusters if 3 <= c.get("article_count", 0) <= 40]
        entities = [
            {"cluster_id": c["cluster_id"], "title": c.get("canonical_title"), "type": kind,
             "name": name, "correct": None}
            for c in rng.sample(with_names, min(size, len(with_names)))
            for kind, field in _FIELDS.items()
            for name in (c.get("entities") or {}).get(field) or []
        ]
        groups, facts = [], []
        for cluster in rng.sample(multi, min(size, len(multi))):
            ids = [m["source_item_id"] for m in self.memberships.find(
                {"cluster_id": cluster["cluster_id"], "active": True}, {"source_item_id": 1}).limit(10)]
            titles = [d.get("title_raw") for d in self.source_items.find({"_id": {"$in": ids}}, {"title_raw": 1})]
            groups.append({"cluster_id": cluster["cluster_id"], "titles": titles, "correct": None})
            sheet = self.fact_sheets.find_one(
                {"cluster_id": cluster["cluster_id"]}, sort=[("revision", -1)]) or {}
            found = (sheet.get("confirmed_facts") or []) + (sheet.get("single_source_facts") or [])
            facts += [
                {"cluster_id": cluster["cluster_id"], "title": cluster.get("canonical_title"),
                 "sentence": fact.get("sentence"), "correct": None}
                for fact in rng.sample(found, min(3, len(found)))
            ]
        return {"entities": entities, "clusters": groups, "facts": facts}

    def score(self, judged: dict, reviewer: str) -> dict:
        """Precision of a judged sample; ``correct`` is true, false or null (not judged).
        Every verdict is kept, and those on names move the dictionary."""
        result = {"kind": "judged", "reviewer": reviewer}
        for part in ("entities", "clusters", "facts"):
            answers = [row["correct"] for row in judged.get(part, []) if isinstance(row.get("correct"), bool)]
            result[part] = {
                "judged": len(answers),
                "correct": sum(answers),
                "precision": round(sum(answers) / len(answers), 3) if answers else None,
            }
        names = set()
        for part, key in _VALUE_KEYS.items():
            for row in judged.get(part, []):
                if isinstance(row.get("correct"), bool) and row.get(key):
                    self.dictionary.record_judgment(part, row, row[key], reviewer)
                    if part == "entities" and row.get("type") in TYPES:
                        names.add((row["type"], row[key]))
        result["dictionary_changes"] = self.adjust(names)
        previous = self.dictionary.recent_reports("judged", 1)
        self.dictionary.save_report(result)
        result["previous"] = previous[0] if previous else None
        return result

    def adjust(self, names) -> list[dict]:
        """Approve or reject a name once verdicts clearly lean one way, and put
        it back to candidate when they no longer do. Human decisions stand."""
        changes = []
        for kind, name in sorted(names):
            correct, wrong = self.dictionary.tally(kind, name)
            current = self.dictionary.get(name, kind) or {}
            if current.get("reviewed_by") == "human":
                continue
            if correct - wrong >= _VERDICT_MARGIN:
                status = "approved"
            elif wrong - correct >= _VERDICT_MARGIN:
                status = "rejected"
            elif current.get("reviewed_by") == "verdicts":
                status = "candidate"
            else:
                continue
            if status == current.get("status"):
                continue
            evidence = {"correct": correct, "wrong": wrong}
            self.dictionary.set_status(name, kind, status, evidence)
            changes.append({"name": name, "type": kind, "status": status, **evidence})
        return changes

    # -- stored data --------------------------------------------------------

    def backfill(self, days: int, vocabulary: Vocabulary, apply: bool) -> dict:
        """Correct the names already stored on recent clusters."""
        changed, examples = 0, []
        for cluster in self._recent_clusters(days):
            old = cluster.get("entities") or {}
            names = vocabulary.apply(
                cluster.get("canonical_title") or "",
                {kind: list(old.get(field) or []) for kind, field in _FIELDS.items()},
            )
            new = {**old, **{field: names[kind] for kind, field in _FIELDS.items()}}
            if new == old:
                continue
            changed += 1
            if len(examples) < 5:
                examples.append({"title": cluster.get("canonical_title"), "before": old, "after": new})
            if apply:
                self.clusters.update_one({"cluster_id": cluster["cluster_id"]}, {"$set": {"entities": new}})
        return {"changed": changed, "applied": apply, "examples": examples}
