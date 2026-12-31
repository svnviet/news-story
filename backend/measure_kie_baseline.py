"""Before/after baseline for a KIE vocabulary or matching change. Read-only.

Replays the same real articles twice and reports what changed in:
  clustering  title/summary entities and pair merge decisions
  extraction  names dropped by KIE context rules (article_extractions only)
  facts       fact merging, old resolver vs the working tree's

"Before" is the local dictionary plus a backup of the KIE `entities` table (and,
for facts, the resolver given by --old-resolver); "after" is the live KIE.
Only ids, names and numbers are written out, never article text.

    python measure_kie_baseline.py --before entities.json --old-resolver old.py --out out.json
"""

import argparse
import importlib.util
import json
import random
import sys
from collections import Counter
from datetime import timedelta
from itertools import combinations

import settings  # noqa: F401  (loads .env before settings.config is read)
from clients.kie_client import KieClient
from domain.source_item import SourceItem
from pipeline.entity import vocabulary
from pipeline.clustering.similarity_calculator import SimilarityCalculator
from pipeline.facts.fact_resolution_service import FactResolutionService
from pipeline.facts.fact_sheet_service import FactSheetService
from pipeline.features.article_extraction import ArticleExtractionService
from pipeline.geocoding.geo_resolver import GeoResolver
from pipeline.preprocessing import VietnameseNormalizer
from services.snapshot_service import SnapshotService
from settings.config import AUTO_MERGE_THRESHOLD, KIE_API_KEY, KIE_URL
from settings.db import get_db

SEED = 20261229


class _NoAnnotation:
    def annotate(self, facts):
        return facts


def use_vocabulary(records):
    vocabulary.configure(lambda: records)


def merged_records(local, kie_rows):
    merged = {(r["type"], r["name"]): r for r in local}
    merged.update({(r["type"], r["name"]): r for r in kie_rows})
    return list(merged.values())


def load_items(db, days, limit):
    """Recent clustered articles, with the cluster each one is in today."""
    newest = db.source_items.find_one(sort=[("published_at", -1)], projection={"published_at": 1})
    since = newest["published_at"] - timedelta(days=days)
    rows = {r["_id"]: r for r in db.source_items.find(
        {"published_at": {"$gte": since}, "title_raw": {"$nin": [None, ""]}})}
    members = {m["source_item_id"]: m["cluster_id"] for m in db.cluster_memberships.find(
        {"active": True, "source_item_id": {"$in": list(rows)}})}
    ids = sorted(members, key=str)
    # Whole clusters are sampled, so that same-cluster pairs survive the sampling.
    by_cluster = {}
    for item_id in ids:
        by_cluster.setdefault(members[item_id], []).append(item_id)
    order = sorted(by_cluster)
    random.Random(SEED).shuffle(order)
    chosen = []
    for cluster_id in order:
        if len(chosen) >= limit:
            break
        chosen.extend(by_cluster[cluster_id])
    snapshots = SnapshotService(db)
    items = []
    for item_id in chosen:
        raw = dict(rows[item_id])
        raw["content_text"] = raw.get("content_text") or snapshots.clean_text(snapshots.get(raw))
        items.append((str(item_id), members[item_id], SourceItem.model_validate(raw)))
    return items, {"since": since.isoformat(), "articles": len(items), "available": len(ids)}


def build_pairs(items, per_cluster=3, hard_limit=1500):
    """Pairs that are together today, and look-alike pairs that are apart today."""
    rng = random.Random(SEED)
    by_cluster = {}
    for index, (_, cluster_id, _) in enumerate(items):
        by_cluster.setdefault(cluster_id, []).append(index)
    together = []
    for members in by_cluster.values():
        pairs = list(combinations(members, 2))
        together.extend(rng.sample(pairs, min(per_cluster, len(pairs))))
    tokens = [{t for t in item.title_raw.lower().split() if len(t) > 1} for _, _, item in items]
    apart = []
    for i, j in combinations(range(len(items)), 2):
        a, b = items[i][2], items[j][2]
        if (items[i][1] != items[j][1] and a.category_id == b.category_id
                and abs((a.published_at - b.published_at).total_seconds()) <= 48 * 3600
                and len(tokens[i] & tokens[j]) >= 3):
            apart.append((i, j))
    apart = rng.sample(apart, min(hard_limit, len(apart)))
    return together, apart


def run_clustering(items, pairs, records):
    use_vocabulary(records)
    normalizer, similarity = VietnameseNormalizer(), SimilarityCalculator()
    entities = []
    for _, _, item in items:
        item.title_enriched = normalizer.normalize(item.title_raw)
        item.summary_enriched = normalizer.normalize(item.summary_raw)
        found = item.title_enriched.entities
        entities.append({("PERSON", n) for n in found.people}
                        | {("ORGANIZATION", n) for n in found.organizations}
                        | {("LOCATION", n) for n in found.locations})
    results = {}
    for i, j in pairs:
        r = similarity.calculate(items[i][2], items[j][2])
        results[(i, j)] = (r.score, r.score >= AUTO_MERGE_THRESHOLD and r.auto_merge_eligible,
                           r.entity_similarity, "LOCATION_CONFLICT" in r.contradictions)
    return entities, results


def pair_metrics(results, pairs):
    rows = [results[p] for p in pairs]
    total = len(rows) or 1
    return {
        "pairs": len(rows),
        "would_merge": sum(r[1] for r in rows),
        "would_merge_pct": round(100 * sum(r[1] for r in rows) / total, 2),
        "mean_score": round(sum(r[0] for r in rows) / total, 4),
        "mean_entity_similarity": round(sum(r[2] for r in rows) / total, 4),
        "location_conflicts": sum(r[3] for r in rows),
    }


def clustering_report(items, together, apart, before, after):
    pairs = together + apart
    old_entities, old = run_clustering(items, pairs, before)
    new_entities, new = run_clustering(items, pairs, after)
    added, removed, changed = Counter(), Counter(), 0
    for a, b in zip(old_entities, new_entities):
        changed += a != b
        added.update(b - a)
        removed.update(a - b)
    report = {
        "entities": {
            "per_article_before": round(sum(map(len, old_entities)) / len(items), 3),
            "per_article_after": round(sum(map(len, new_entities)) / len(items), 3),
            "articles_changed": changed,
            "articles_changed_pct": round(100 * changed / len(items), 2),
            "top_added": [[*k, v] for k, v in added.most_common(25)],
            "top_removed": [[*k, v] for k, v in removed.most_common(25)],
        }
    }
    for label, group in (("together_today", together), ("apart_today", apart)):
        flips = [p for p in group if old[p][1] != new[p][1]]
        report[label] = {
            "before": pair_metrics(old, group),
            "after": pair_metrics(new, group),
            "newly_merge": sum(new[p][1] for p in flips),
            "no_longer_merge": sum(old[p][1] for p in flips),
            "flipped_item_ids": [
                {"items": [items[i][0], items[j][0]], "score_before": old[(i, j)][0],
                 "score_after": new[(i, j)][0], "merges_after": new[(i, j)][1]}
                for i, j in flips
            ],
        }
    return report


def extraction_report(db, items, after, limit):
    use_vocabulary(after)
    service = object.__new__(ArticleExtractionService)  # its __init__ creates indexes
    service.normalizer, service.geo_resolver = VietnameseNormalizer(), GeoResolver()
    dropped, total_off, total_on, changed = Counter(), 0, 0, 0
    sample = items[:limit]
    real = ArticleExtractionService.__dict__["_drop_by_context"]
    try:
        for _, _, item in sample:
            text = "\n".join(v for v in ((item.title_raw or "").strip(), (item.summary_raw or "").strip()[:500],
                                         (item.content_text or "").strip()[:1500]) if v)
            ArticleExtractionService._drop_by_context = staticmethod(lambda _text, names: names)
            off = {(e["type"], e["canonical"]) for e in service._entities(text)}
            ArticleExtractionService._drop_by_context = real
            on = {(e["type"], e["canonical"]) for e in service._entities(text)}
            total_off, total_on = total_off + len(off), total_on + len(on)
            changed += off != on
            dropped.update(off - on)
    finally:
        ArticleExtractionService._drop_by_context = real
    return {
        "articles": len(sample),
        "names_without_context_rules": total_off,
        "names_with_context_rules": total_on,
        "articles_changed": changed,
        "top_dropped": [[*k, v] for k, v in dropped.most_common(25)],
    }


def fact_clusters(db, limit, size=(3, 25)):
    rows = db.story_clusters.find({}, {"cluster_id": 1}).sort("updated_at", -1).limit(1500)
    picked = []
    for row in rows:
        ids = [m["source_item_id"] for m in db.cluster_memberships.find(
            {"cluster_id": row["cluster_id"], "active": True}, {"source_item_id": 1})]
        if size[0] <= len(ids) <= size[1]:
            picked.append((row["cluster_id"], ids))
        if len(picked) >= limit:
            break
    return picked


def fact_report(db, old_resolver, before, after, limit):
    snapshots = SnapshotService(db)
    loaded = []
    for cluster_id, ids in fact_clusters(db, limit):
        items = list(db.source_items.find({"_id": {"$in": ids}}))
        for item in items:
            item["snapshot_text"] = snapshots.clean_text(snapshots.get(item))
        loaded.append((db.story_clusters.find_one({"cluster_id": cluster_id}), items))
    report = {"clusters": len(loaded), "cluster_ids": [c["cluster_id"] for c, _ in loaded]}
    for label, resolver, records in (("before", old_resolver, before), ("after", FactResolutionService(), after)):
        use_vocabulary(records)
        service = FactSheetService(resolver=resolver, entity_annotator=_NoAnnotation())  # no repository: no writes
        totals = Counter()
        for cluster, items in loaded:
            sheet = service.generate(cluster, items, force=True)
            totals["multi_source_facts"] += len(sheet.get("confirmed_facts") or [])
            totals["single_source_facts"] += len(sheet.get("single_source_facts") or [])
        totals["facts"] = totals["multi_source_facts"] + totals["single_source_facts"]
        report[label] = dict(totals)
    return report


def old_resolver_from(path):
    name = "pipeline.facts._baseline_resolver"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module.FactResolutionService()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", required=True, help="backup of the KIE entities table (JSON)")
    parser.add_argument("--old-resolver", required=True, help="fact_resolution_service.py as it was")
    parser.add_argument("--out", required=True)
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--articles", type=int, default=1200)
    parser.add_argument("--extraction-articles", type=int, default=200)
    parser.add_argument("--clusters", type=int, default=60)
    args = parser.parse_args()

    db = get_db()
    local = list(db.entity_dictionary.find(
        {"status": {"$in": ["approved", "rejected"]}}, {"_id": 0, "name": 1, "type": 1, "canonical": 1, "status": 1}))
    with open(args.before, encoding="utf-8") as handle:
        backup = [{k: r.get(k) for k in ("name", "type", "canonical", "status")}
                  for r in json.load(handle) if r["status"] in ("approved", "rejected")]
    live = KieClient(KIE_URL, KIE_API_KEY, timeout=60).reviewed_entities()
    before, after = merged_records(local, backup), merged_records(local, live)

    items, sample = load_items(db, args.days, args.articles)
    together, apart = build_pairs(items)
    report = {
        "seed": SEED,
        "threshold": AUTO_MERGE_THRESHOLD,
        "sample": sample,
        "vocabulary": {"local": len(local), "kie_before": len(backup), "kie_after": len(live),
                       "merged_before": len(before), "merged_after": len(after)},
    }
    for name, step in (
        ("clustering", lambda: clustering_report(items, together, apart, before, after)),
        ("extraction_context_rules", lambda: extraction_report(db, items, after, args.extraction_articles)),
        ("facts", lambda: fact_report(db, old_resolver_from(args.old_resolver), before, after, args.clusters)),
    ):
        report[name] = step()
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=1, default=str)
        print("done", name, flush=True)


if __name__ == "__main__":
    main()
