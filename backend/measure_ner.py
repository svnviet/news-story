"""Precision and recall of name extraction against a hand-labelled set. Read-only.

``--units`` holds the article sentences (kept outside the repository), ``--gold`` the labels
(ids and names only). Even-numbered articles are the development half, odd ones the held-out
half: look at errors in the first, only at scores in the second.

    python measure_ner.py --units ~/news-story-backups/ner-gold/units.json \
        --gold ../docs/baselines/ner-gold-2026-12-30.json --out result.json \
        --against ../docs/baselines/ner-2026-12-30-after.json

Levels: cluster (names clustering merges on), facts (names on fact sheets), article
(article_extractions), mention (the sentence-level extractor on its own).
"""

import argparse
import html
import json
import re
import unicodedata
from collections import Counter

from bson import ObjectId

import settings  # noqa: F401  (loads .env before settings.config is read)
from pipeline.entity import context_rules
from pipeline.entity.pipeline import EntityPipeline
from pipeline.facts.fact_entities import FactEntityAnnotator
from pipeline.features.article_extraction import ArticleExtractionService
from pipeline.preprocessing.evidence_builder import EvidenceUnitBuilder
from pipeline.geocoding.geo_resolver import GeoResolver
from pipeline.preprocessing import VietnameseNormalizer
from repositories.context_rule_repository import ContextRuleRepository
from repositories.entity_dictionary_repository import EntityDictionaryRepository
from services import knowledge_bridge
from settings.db import get_db

TYPES = ("PERSON", "ORGANIZATION", "LOCATION")


def norm(name: str) -> str:
    """One spelling for comparison: NFC, one space, no punctuation at the ends, "TPHCM" = "TP.HCM"."""
    text = " ".join(unicodedata.normalize("NFC", html.unescape(name)).split())
    text = text.strip(" .,;:\"'()“”‘’").casefold()
    return re.sub(r"^tp[. ]*(?=\w)", "tp ", text)


def inside(name: str, longer: str) -> bool:
    """``name`` is written, as whole words, inside ``longer``."""
    return name != longer and bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", longer))


def extractor() -> ArticleExtractionService:
    """The extraction service without its constructor, which creates indexes."""
    db = get_db("core")
    knowledge_bridge.connect(EntityDictionaryRepository(db))
    context_rules.configure(ContextRuleRepository(db).load, lambda *a, **k: None)
    service = object.__new__(ArticleExtractionService)
    service.normalizer = VietnameseNormalizer()
    service.geo_resolver = GeoResolver(db)
    service.entity, service.evidence_builder = EntityPipeline(), EvidenceUnitBuilder()
    return service


def article_level(service, article) -> list[tuple[str, set]]:
    text = "\n".join(u["text"] for u in article["units"])
    found = []
    for e in service._entities(text):
        if e.get("role") == "PHOTO_CREDIT":  # a name, but not one the story is about
            continue
        geo = e.get("geo") or {}
        forms = {e["text"], e["canonical"], geo.get("matched_alias"), geo.get("canonical_name"),
                 *(geo.get("aliases") or [])}
        found.append((e["type"], {norm(f) for f in forms if f}))
    return found


def mention_level(pipeline, article) -> list[tuple[str, set]]:
    units = EvidenceUnitBuilder().build(
        source_item_id=ObjectId(), article_extraction_id=ObjectId(), cluster_id=None,
        sections=[(u["section"], u["text"]) for u in article["units"]])
    found = {}
    for unit in units:
        for mention in pipeline.extract(unit):
            row = mention.model_dump()
            kind = str(getattr(row["entity_type"], "value", row["entity_type"]))
            found[(kind, norm(row["text"]))] = (kind, {norm(row["text"])})
    return list(found.values())


def cluster_text(article) -> str:
    """What clustering reads names from: the title and the first sentence of the summary."""
    title = [u["text"] for u in article["units"] if u["section"] == "title"]
    summary = [u["text"] for u in article["units"] if u["section"] == "summary"]
    return " ".join(title[:1] + summary[:1])


def cluster_level(normalizer, article) -> list[tuple[str, set]]:
    found = normalizer.normalize(cluster_text(article)).entities
    return [(kind, {norm(name)}) for kind, names in (("PERSON", found.people),
            ("ORGANIZATION", found.organizations), ("LOCATION", found.locations)) for name in names]


def fact_level(annotator, article) -> list[tuple[str, set]]:
    """What fact sheets carry, taking each sentence as a fact."""
    facts = [{"sentence": html.unescape(u["text"])} for u in article["units"]]
    annotator.annotate(facts)
    found = {(e["type"], norm(e["name"])): norm(e.get("text") or e["name"])
             for fact in facts for e in fact.get("entities", [])}
    return [(kind, {name, text}) for (kind, name), text in found.items()]


def written_in(names: set, text: str) -> set:
    return {n for n in names if n == text or inside(n, text)}


def score(predicted: list, gold: dict, credits: set) -> dict:
    """``gold`` is ``{type: {names}}``. Matching is per article, name and type."""
    out = {t: Counter() for t in TYPES}
    errors = []
    every = {n: t for t in TYPES for n in gold[t]}
    matched = set()
    for kind, forms in predicted:
        if kind not in TYPES:
            continue
        hit = forms & gold[kind]
        out[kind]["predicted"] += 1
        if hit:
            out[kind]["correct"] += 1
            matched |= {(kind, n) for n in hit}
            continue
        name = sorted(forms, key=len)[-1]
        # A place inside an organisation's name is neither asked for nor counted against.
        if kind == "LOCATION" and any(inside(f, o) for f in forms for o in gold["ORGANIZATION"]):
            out[kind]["predicted"] -= 1
            continue
        if forms & credits:
            why = "photo_credit"
        elif forms & set(every):
            why = "wrong_type"
        elif any(f in g or g in f for f in forms for g in every):
            why = "wrong_boundary"
        else:
            why = "not_a_name"
        errors.append({"kind": "false_positive", "why": why, "type": kind, "name": name})
    for kind in TYPES:
        for n in gold[kind]:
            out[kind]["gold"] += 1
            if (kind, n) in matched:
                out[kind]["found"] += 1
                continue
            if any(n in forms for k, forms in predicted if k != kind):
                why = "wrong_type"
            elif any(f in n or n in f for _, forms in predicted for f in forms):
                why = "wrong_boundary"
            else:
                why = "missed"
            errors.append({"kind": "false_negative", "why": why, "type": kind, "name": n})
    return {"counts": out, "errors": errors}


def table(rows: list) -> dict:
    total = {t: Counter() for t in (*TYPES, "ALL")}
    for row in rows:
        for t in TYPES:
            total[t].update(row["counts"][t])
            total["ALL"].update(row["counts"][t])
    result = {}
    for t, c in total.items():
        p = c["correct"] / c["predicted"] if c["predicted"] else 0.0
        r = c["found"] / c["gold"] if c["gold"] else 0.0
        result[t] = {"gold": c["gold"], "predicted": c["predicted"], "precision": round(100 * p, 1),
                     "recall": round(100 * r, 1), "f1": round(200 * p * r / (p + r), 1) if p + r else 0.0}
    return result


def main():
    args = argparse.ArgumentParser()
    for name in ("--units", "--gold", "--out"):
        args.add_argument(name, required=True)
    args.add_argument("--against", help="an earlier result; fail when a held-out F1 fell by over a point")
    args = args.parse_args()
    units = json.load(open(args.units, encoding="utf-8"))
    labels = json.load(open(args.gold, encoding="utf-8"))["articles"]
    service, pipeline = extractor(), EntityPipeline()
    annotator = FactEntityAnnotator(max_facts=1000)
    rows = {level: ([], []) for level in ("cluster", "facts", "article", "mention")}
    for i, article in enumerate(units):
        entry = labels[article["article"]]
        gold = {t: {norm(n) for n in entry.get(t, [])} for t in TYPES}
        credits = {norm(n) for n in entry.get("CREDIT", [])}
        lead = norm(html.unescape(cluster_text(article)))
        for level, predicted, expected in (
                ("cluster", cluster_level(service.normalizer, article),
                 {t: written_in(gold[t], lead) for t in TYPES}),
                ("facts", fact_level(annotator, article), gold),
                ("article", article_level(service, article), gold),
                ("mention", mention_level(pipeline, article), gold)):
            rows[level][i % 2].append(score(predicted, expected, credits))
    report = {level: {"dev": table(dev), "test": table(test),
                      "dev_errors": dict(Counter(f"{e['kind']}:{e['why']}:{e['type']}"
                                                 for r in dev for e in r["errors"]).most_common())}
              for level, (dev, test) in rows.items()}
    json.dump(report, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump({level: [e for r in dev for e in r["errors"]] for level, (dev, _) in rows.items()},
              open(args.out + ".dev-errors.json", "w", encoding="utf-8"), ensure_ascii=False)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    if args.against:
        earlier = json.load(open(args.against, encoding="utf-8"))
        worse = [f"{level} {kind}: {earlier[level]['test'][kind]['f1']} -> {row['f1']}"
                 for level in earlier if level in report
                 for kind, row in report[level]["test"].items() if row["f1"] < earlier[level]["test"][kind]["f1"] - 1]
        if worse:
            raise SystemExit("worse than " + args.against + ": " + "; ".join(worse))


if __name__ == "__main__":
    main()
