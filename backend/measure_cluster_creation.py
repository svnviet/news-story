"""Rebuild clusters from real articles in memory under several merge rules. Read-only.

Articles are taken in publication order. Each variant keeps its own clusters;
pair similarities are computed once and shared. This approximates production:
fewer candidates are compared (--token-candidates, --recent-candidates) and the
representative is the member closest to the others.

    python measure_cluster_creation.py --start 2026-12-17T00:00 --end 2026-12-18T12:00 \
        --case 6f851bc9,d3d14f4b --out out.json
"""

import argparse
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import settings  # noqa: F401  (loads .env before settings.config is read)
from clients.kie_client import KieClient
from pipeline.clustering.candidate_finder import index_window_hours
from pipeline.clustering.cluster_service import ClusterService
from pipeline.clustering.similarity_calculator import SimilarityCalculator, numeric_anchors
from pipeline.entity import vocabulary
from pipeline.preprocessing import VietnameseNormalizer
from pipeline.preprocessing.title_matcher import normalize_title_for_match
from services.snapshot_service import SnapshotService
from settings.config import (
    INDEX_MIN_SHARED_TOKENS,
    KIE_API_KEY,
    KIE_URL,
    NEAR_DUPLICATE_TITLE,
    REVIEW_THRESHOLD,
)
from settings.db import get_db

SAME_STORY_CONTENT = 0.75
NO_CATEGORY = (None, "", "chua-xac-dinh")

VARIANTS = {
    "before": {"folded_contradictions": True},
    "accent_fix": {},
    "accent_fix+cross_category_by_content": {"cross_by_content": True},
    "accent_fix+cross_category+no_size_ramp_by_content": {"cross_by_content": True, "ramp_by_content": True},
}


def folded_contradictions(left, right):
    """The action rule as it was, on accent-stripped titles."""
    a = set(normalize_title_for_match(left).split())
    b = set(normalize_title_for_match(right).split())
    return [code for plus, minus, code in (("tang", "giam", "ACTION_INCREASE_DECREASE"),
                                           ("thang", "thua", "ACTION_WIN_LOSE"),
                                           ("mo", "dong", "ACTION_OPEN_CLOSE"))
            if (plus in a and minus in b) or (minus in a and plus in b)]


class Pairs:
    """One similarity computation per article pair, contradictions kept apart."""

    def __init__(self, items):
        self.items, self.cache = items, {}
        self.similarity = SimilarityCalculator()
        self.action_rule = SimilarityCalculator._contradictions
        SimilarityCalculator._contradictions = staticmethod(lambda *args: [])

    def get(self, i, j, folded):
        row = self.cache.get((i, j))
        if row is None:
            left, right = self.items[i], self.items[j]
            result = self.similarity.calculate(left, right)
            entities = (left.title_enriched.entities, right.title_enriched.entities)
            row = self.cache[(i, j)] = (
                result,
                bool(self.action_rule(left.title_raw, right.title_raw, *entities)),
                bool(self.action_rule("", "", *entities) or folded_contradictions(left.title_raw, right.title_raw)),
            )
        result, contradicted_now, contradicted_before = row
        eligible = result.auto_merge_eligible and not (contradicted_before if folded else contradicted_now)
        return result, eligible


class Clusters:
    def __init__(self, items, pairs, options, token_limit, recent_limit):
        self.items, self.pairs, self.options = items, pairs, options
        self.token_limit, self.recent_limit = token_limit, recent_limit
        self.clusters, self.index = [], defaultdict(set)

    def candidates(self, i):
        item = self.items[i]
        tokens = {t.casefold() for t in item.title_enriched.important_tokens}
        since = item.published_at - timedelta(hours=index_window_hours(item.category_id))
        hits = defaultdict(set)
        for token in tokens:
            for number in self.index.get(token, ()):
                if self.clusters[number]["last"] >= since:
                    hits[number].add(token)
        df = Counter(t for shared in hits.values() for t in shared)
        weight = {t: math.log((len(hits) + 1) / (n + 0.5)) for t, n in df.items()}
        anchors = numeric_anchors(tokens)
        ranked = sorted((n for n, s in hits.items() if len(s) >= INDEX_MIN_SHARED_TOKENS or s & anchors),
                        key=lambda n: -sum(weight[t] for t in hits[n]))[: self.token_limit]
        recent = sorted((n for n, c in enumerate(self.clusters) if c["category"] == item.category_id),
                        key=lambda n: self.clusters[n]["last"], reverse=True)[: self.recent_limit]
        return list(dict.fromkeys(ranked + recent))

    def add(self, i):
        item, folded = self.items[i], self.options.get("folded_contradictions", False)
        best = None
        for number in self.candidates(i):
            cluster = self.clusters[number]
            members = [{"_id": m, "published_at": self.items[m].published_at, "similarity_score": s}
                       for m, s in cluster["members"].items()]
            compared = ClusterService._comparison_members({"representative_item_id": cluster["representative"]}, members)
            rows = [(m["_id"], *self.pairs.get(i, m["_id"], folded)) for m in compared]
            same_story = sum(r.content_similarity >= SAME_STORY_CONTENT and ok for _, r, ok in rows) * 2 > len(rows)
            cross = (item.category_id not in NO_CATEGORY and cluster["category"] not in NO_CATEGORY
                     and cluster["category"] != item.category_id)
            if cross and max(r.title_tfidf_similarity for _, r, _ in rows) < NEAR_DUPLICATE_TITLE:
                if not (self.options.get("cross_by_content") and same_story):
                    continue
            scores = [r.score for _, r, _ in rows]
            head = next((r.score for m, r, _ in rows if m == cluster["representative"]), scores[0])
            score = 0.45 * max(scores) + 0.30 * head + 0.25 * sum(scores) / len(scores)
            eligible = [r for _, r, ok in rows if ok]
            passed = bool(eligible) if len(rows) == 1 else (
                (len(eligible) >= 2 and sum(scores) / len(scores) >= REVIEW_THRESHOLD)
                or any(r.title_tfidf_similarity >= NEAR_DUPLICATE_TITLE for r in eligible))
            if not best or score > best[0]:
                best = (score, passed, number, same_story)
        if best:
            score, passed, number, same_story = best
            size = len(self.clusters[number]["members"]) + 1
            if self.options.get("ramp_by_content") and same_story:
                size = 1
            if passed and score >= ClusterService._size_scaled_merge_threshold(size):
                self.join(number, i, round(score, 4))
                return
        self.clusters.append({"members": {}, "representative": i, "category": item.category_id, "last": item.published_at})
        self.join(len(self.clusters) - 1, i, 1.0)

    def join(self, number, i, score):
        cluster, item = self.clusters[number], self.items[i]
        cluster["members"][i] = score
        cluster["last"] = max(cluster["last"], item.published_at)
        for token in item.title_enriched.important_tokens:
            self.index[token.casefold()].add(number)
        categories = Counter(self.items[m].category_id for m in cluster["members"]
                             if self.items[m].category_id not in NO_CATEGORY)
        cluster["category"] = categories.most_common(1)[0][0] if categories else None
        ids = list(cluster["members"])
        if len(ids) > 2:
            closeness = {a: sum(self.pairs.get(max(a, b), min(a, b), False)[0].score for b in ids if b != a) for a in ids[-12:]}
            cluster["representative"] = max(closeness, key=closeness.get)

    def labels(self):
        return {m: n for n, c in enumerate(self.clusters) for m in c["members"]}


def load(db, start, end, limit):
    snapshots, normalizer = SnapshotService(db), VietnameseNormalizer()
    service = object.__new__(ClusterService)  # enrich() only
    service.normalizer, service.snapshots = normalizer, snapshots
    rows = db.source_items.find({"published_at": {"$gte": start, "$lt": end}, "title_raw": {"$nin": [None, ""]}},
                                sort=[("published_at", 1)], limit=limit)
    ids, items = [], []
    for row in rows:
        ids.append(str(row["_id"]))
        items.append(service.enrich(row))
    return ids, items


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, type=datetime.fromisoformat)
    parser.add_argument("--end", required=True, type=datetime.fromisoformat)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--token-candidates", type=int, default=15)
    parser.add_argument("--recent-candidates", type=int, default=5)
    parser.add_argument("--case", default="", help="cluster id prefixes whose articles belong together")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    db = get_db()
    local = list(db.entity_dictionary.find({"status": {"$in": ["approved", "rejected"]}},
                                           {"_id": 0, "name": 1, "type": 1, "canonical": 1, "status": 1}))
    live = KieClient(KIE_URL, KIE_API_KEY, timeout=60).reviewed_entities()
    vocabulary.configure(lambda: local + live)

    case_items = set()
    for prefix in filter(None, args.case.split(",")):
        cluster = db.story_clusters.find_one({"cluster_id": {"$regex": "^" + prefix}})
        case_items |= {str(m["source_item_id"]) for m in db.cluster_memberships.find(
            {"cluster_id": cluster["cluster_id"], "active": True})}

    ids, items = load(db, args.start, args.end, args.limit)
    case = [i for i, item_id in enumerate(ids) if item_id in case_items]
    print("articles", len(items), "case articles", len(case), flush=True)
    pairs = Pairs(items)
    states = {name: Clusters(items, pairs, options, args.token_candidates, args.recent_candidates)
              for name, options in VARIANTS.items()}
    for i in range(len(items)):
        for state in states.values():
            state.add(i)
        if i % 250 == 249:
            print(i + 1, "articles", len(pairs.cache), "pairs", flush=True)

    report = {"start": args.start.isoformat(), "end": args.end.isoformat(), "articles": len(items),
              "case_articles": len(case), "variants": {}}
    for name, state in states.items():
        sizes = [len(c["members"]) for c in state.clusters]
        labels = state.labels()
        groups = Counter(labels[i] for i in case)
        report["variants"][name] = {
            "clusters": len(sizes),
            "singletons": sum(s == 1 for s in sizes),
            "largest": sorted(sizes, reverse=True)[:5],
            "case_clusters": len(groups),
            "case_largest_fragment": max(groups.values(), default=0),
            "case_sizes": sorted(groups.values(), reverse=True),
            "outsiders_in_case_clusters": sum(len(state.clusters[n]["members"]) - k for n, k in groups.items()),
        }
        report["variants"][name]["groups"] = [[ids[m] for m in c["members"]] for c in state.clusters if len(c["members"]) > 1]
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=1)
    for name, row in report["variants"].items():
        print(name, {k: v for k, v in row.items() if k != "groups"})


if __name__ == "__main__":
    main()
