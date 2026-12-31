"""Cluster a small labelled set of articles and nothing else. Read-only.

The test set (docs/baselines/cluster-test-set.json) holds article ids only; the
texts are read from the database. One case should become one cluster, and two
cases must never share one. Cases were picked to be easy to confuse.

    python measure_case_clustering.py ../docs/baselines/cluster-test-set.json
"""

import itertools
import json
import re
import sys
from functools import lru_cache
from urllib.parse import quote

import settings  # noqa: F401  (loads .env before settings.config is read)
from bson import ObjectId
from clients.kie_client import KieClient
from measure_cluster_creation import Clusters, Pairs
from pipeline.clustering.cluster_service import ClusterService
from pipeline.entity import vocabulary
from pipeline.facts.fact_similarity import canonical_names, figures, same_wording
from pipeline.preprocessing import VietnameseNormalizer
from services.snapshot_service import SnapshotService
from settings.config import KIE_API_KEY, KIE_URL
from settings.db import get_db

MAX_SEEN = 100  # a name KIE has seen more often than this says little about one story


# For this experiment only: if adopted, these words belong in KIE as data.
ACTIONS = {
    "legal": ("khởi tố", "truy tố", "bắt", "tạm giam", "điều tra", "triệt phá", "triệu tập", "xét xử"),
    "response": ("phủ nhận", "lên tiếng", "khẳng định", "giải thích"),
    "death": ("qua đời", "tang lễ", "tiễn biệt"),
    "match": ("đấu", "gặp", "thắng", "thua", "vs", "nhận định", "dự đoán"),
}


def features(item, normalizer, seen):
    """Names, fact sentences and figures of one article."""
    text = f"{item.title_raw}. {item.summary_raw or ''}. {(item.content_text or '')[:3000]}"
    entities = normalizer.normalize(text).entities
    head = f"{item.title_raw}. {item.summary_raw or ''}".lower()
    return {
        "actions": {kind for kind, words in ACTIONS.items()
                    if any(re.search(rf"(?<!\w){w}(?!\w)", head) for w in words)},
        "names": {n for n in entities.people + entities.organizations if seen.get(n, 0) <= MAX_SEEN},
        "sentences": [set(re.findall(r"\w+", canonical_names(s).lower()))
                      for s in re.split(r"(?<=[.!?])\s+|\n", text) if len(s) > 60][:25],
        "figures": {f for f in figures(text) if len(f.replace(".", "")) >= 2 and not re.fullmatch(r"(19|20)\d\d", f)},
    }


def rules(found):
    def names(a, b):
        return len(found[a]["names"] & found[b]["names"])

    def sentences(a, b):
        return sum(any(same_wording(x, y) for y in found[b]["sentences"]) for x in found[a]["sentences"])

    def numbers(a, b):
        return len(found[a]["figures"] & found[b]["figures"])

    def action(a, b):
        return bool(found[a]["actions"] & found[b]["actions"])

    def copied(a, b):
        return sentences(a, b) >= 1

    return {
        "A2 sentences>=2 or names>=2": lambda a, b: sentences(a, b) >= 2 or names(a, b) >= 2,
        "C2 sentences>=2 or (names>=2 + action)":
            lambda a, b: sentences(a, b) >= 2 or (names(a, b) >= 2 and action(a, b)),
        "A sentence or names>=2": lambda a, b: copied(a, b) or names(a, b) >= 2,
        "B sentence or names>=3": lambda a, b: copied(a, b) or names(a, b) >= 3,
        "C sentence or (names>=2 + action)": lambda a, b: copied(a, b) or (names(a, b) >= 2 and action(a, b)),
        "D sentence or (names>=2 + figure)": lambda a, b: copied(a, b) or (names(a, b) >= 2 and numbers(a, b) >= 1),
        "E sentence or (names>=2 + action or figure)":
            lambda a, b: copied(a, b) or (names(a, b) >= 2 and (action(a, b) or numbers(a, b) >= 1)),
        "F sentence or (names>=2 + action + figure)":
            lambda a, b: copied(a, b) or (names(a, b) >= 2 and action(a, b) and numbers(a, b) >= 1),
        "G sentence or (names>=3 + action)": lambda a, b: copied(a, b) or (names(a, b) >= 3 and action(a, b)),
        "H no sentence: names>=2 + action": lambda a, b: names(a, b) >= 2 and action(a, b),
    }


def merge(clusters, linked, share):
    linked = lru_cache(maxsize=None)(linked)
    clusters = [set(c) for c in clusters]
    while len(clusters) > 1:
        best, i, j = max((sum(linked(a, b) for a in x for b in y) / (len(x) * len(y)), i, j)
                         for (i, x), (j, y) in itertools.combinations(enumerate(clusters), 2))
        if best < share:
            break
        clusters[i] |= clusters.pop(j)
    return clusters


def show(name, clusters, labels):
    per_case = {}
    for case in dict.fromkeys(labels):
        per_case[case] = sorted((sum(labels[m] == case for m in c) for c in clusters), reverse=True)
    mixed = sum(len({labels[m] for m in c}) > 1 for c in clusters)
    sizes = " | ".join(",".join(str(n) for n in v if n) for v in per_case.values())
    print(f"{name:66} {sizes:44} mixed={mixed}")


def main():
    with open(sys.argv[1], encoding="utf-8") as handle:
        cases = json.load(handle)["cases"]
    case_of = {item_id: case for case, ids in cases.items() for item_id in ids}
    db = get_db()
    kie = KieClient(KIE_URL, KIE_API_KEY, timeout=60)
    local = list(db.entity_dictionary.find({"status": {"$in": ["approved", "rejected"]}},
                                           {"_id": 0, "name": 1, "type": 1, "canonical": 1, "status": 1}))
    live = kie.reviewed_entities()
    vocabulary.configure(lambda: local + live)

    service = object.__new__(ClusterService)  # enrich() only
    service.normalizer, service.snapshots = VietnameseNormalizer(), SnapshotService(db)
    rows = list(db.source_items.find({"_id": {"$in": [ObjectId(i) for i in case_of]}}, sort=[("published_at", 1)]))
    items = [service.enrich(row) for row in rows]
    labels = [case_of[str(row["_id"])] for row in rows]
    # How often KIE has seen each name; only names in these articles are asked for.
    seen = {}
    for item in items:
        e = service.normalizer.normalize(f"{item.title_raw}. {(item.content_text or '')[:3000]}").entities
        seen.update(dict.fromkeys(e.people + e.organizations, 0))
    for name in seen:
        hits = kie._call(f"/v1/entities?limit=200&q={quote(name)}")
        seen[name] = max((r.get("count", 0) for r in hits if r.get("name") == name), default=0)
    found = [features(item, service.normalizer, seen) for item in items]

    pairs = Pairs(items)
    state = Clusters(items, pairs, {}, token_limit=len(items), recent_limit=len(items))
    for i in range(len(items)):
        state.add(i)
    base = [set(c["members"]) for c in state.clusters]
    print("articles", len(items), "| cases:", ", ".join(dict.fromkeys(labels)))
    show("current rules", base, labels)
    for rule_name, linked in rules(found).items():
        for share in (0.3,):
            merged = merge(base, linked, share)
            show(f"+ merge: {rule_name}, share>={share}", merged, labels)
            for c in merged:
                kinds = {labels[m] for m in c}
                if len(kinds) > 1 and not any(c > old for old in base if len({labels[m] for m in old}) > 1):
                    print("    mixes", {k: sum(labels[m] == k for m in c) for k in kinds})


if __name__ == "__main__":
    main()
