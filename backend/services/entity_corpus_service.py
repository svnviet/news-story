"""Training and test sentences for a future entity model, and the score of
the current extractor against them."""

import random
import re

from pipeline.entity.vocabulary import TYPES
from settings.entity_seed import LOCATION_ALIASES


def spans_of(text: str, entities: list[dict]) -> list[dict] | None:
    """Offsets of every occurrence, longest names first. ``None`` when a name
    is not in the sentence or its type is unknown: the row needs fixing."""
    spans = []
    for entity in sorted(entities, key=lambda e: -len(e.get("text") or "")):
        value, kind = entity.get("text"), entity.get("type")
        found = list(re.finditer(rf"(?<!\w){re.escape(value)}(?!\w)", text)) if value else []
        if kind not in TYPES or not found:
            return None
        spans += [
            {"start": m.start(), "end": m.end(), "text": value, "type": kind}
            for m in found
            if not any(m.start() < s["end"] and s["start"] < m.end() for s in spans)
        ]
    return sorted(spans, key=lambda s: s["start"])


def _key(kind: str, name: str) -> tuple[str, str]:
    """One spelling per place on both sides."""
    return kind, LOCATION_ALIASES.get(name, name) if kind == "LOCATION" else name


class EntityCorpusService:
    def __init__(self, corpus, extractions, extract):
        self.corpus = corpus
        self.extractions = extractions
        self.extract = extract  # sentence -> [{type, canonical}]

    def sample(self, count: int, seed: int | None = None) -> int:
        """Store ``count`` new sentences from recent articles."""
        self.corpus.ensure_indexes()
        rng, added = random.Random(seed), 0
        pipeline = [{"$sample": {"size": count * 2}}, {"$project": {"evidence_units.text": 1}}]
        for document in self.extractions.aggregate(pipeline):
            units = [u["text"].strip() for u in document.get("evidence_units") or []]
            units = [u for u in units if 40 <= len(u) <= 400]
            if not units:
                continue
            text = rng.choice(units)
            predicted = [{"text": e["canonical"], "type": e["type"]}
                         for e in self.extract(text) if e["canonical"] in text]
            added += self.corpus.add(text, predicted)
            if added >= count:
                break
        return added

    def export(self, limit: int) -> list[dict]:
        return [{"id": row["_id"], "text": row["text"], "entities": row["predicted"], "done": False}
                for row in self.corpus.unlabeled(limit)]

    def apply_labels(self, rows: list[dict], reviewer: str) -> dict:
        applied, invalid = 0, []
        for row in rows:
            if not row.get("done"):
                continue
            stored = self.corpus.get(row.get("id"))
            spans = spans_of(stored["text"], row.get("entities") or []) if stored else None
            if spans is None:
                invalid.append(row.get("id"))
                continue
            self.corpus.label(row["id"], spans, reviewer)
            applied += 1
        return {"labeled": applied, "invalid": invalid}

    def evaluate(self, split: str | None = "test") -> dict:
        """Precision and recall of the current extractor on labelled sentences,
        comparing the set of (type, name) per sentence."""
        totals = {kind: [0, 0, 0] for kind in TYPES}  # found right, found, expected
        rows = self.corpus.labeled(split)
        for row in rows:
            gold = {_key(s["type"], s["text"]) for s in row["gold"]}
            found = {_key(e["type"], e["canonical"]) for e in self.extract(row["text"])}
            for kind in TYPES:
                expected = {n for k, n in gold if k == kind}
                got = {n for k, n in found if k == kind}
                for i, value in enumerate((len(got & expected), len(got), len(expected))):
                    totals[kind][i] += value
        result = {"split": split or "all", "sentences": len(rows)}
        for kind, (right, got, expected) in totals.items():
            result[kind] = {
                "precision": round(right / got, 3) if got else None,
                "recall": round(right / expected, 3) if expected else None,
                "found": got, "expected": expected,
            }
        return result
