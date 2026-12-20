"""Re-score the automatic "chinh-sach" assignments (assigned_by=policy-worker)
with the current classifier and drop the ones that no longer pass.

Gov-cluster / policy-group / hand-made assignments are never touched. Removed
rows are written to a JSON backup first.

    python reclassify_policy.py            # dry run: prints what would go
    python reclassify_policy.py --apply    # backs up, then removes
"""

import argparse
import json
from datetime import datetime, timezone

from pymongo import MongoClient

from policy.classifier import (
    ASSIGNED_BY, CATEGORY_ID, MIN_CONFIDENCE, PRICE_CUES, THRESHOLD, WEAK_KEYWORDS, _has_phrase, score_cluster, tokens,
)
from policy.repositories import PolicyBriefRepository, PolicyLinkRepository
from settings import Config


def _banking_only(row, title, cited):
    """Only the known misclassification: no cited document, and the keyword
    evidence was banking words alone (or the title is a daily price roundup).
    Other low re-scores are left alone -- the tracked-document set has moved
    on since they were assigned, which says nothing about them being wrong."""
    if cited.get(row["cluster_id"]):
        return False
    reasons = (row.get("meta") or {}).get("reasons") or []
    hits = [kw.strip() for r in reasons if r.startswith("keywords:") for kw in r[len("keywords:"):].split(",")]
    only_banking = bool(hits) and all(kw in WEAK_KEYWORDS for kw in hits)
    price = any(_has_phrase(title.lower(), cue) for cue in PRICE_CUES)
    return only_banking or price


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", default="policy_reclassify_backup.json")
    args = parser.parse_args()

    db = MongoClient(Config.MONGO_URI)[Config.DB_NAME]
    mappings = db.cluster_category_map
    rows = list(mappings.find({"category_id": CATEGORY_ID, "assigned_by": ASSIGNED_BY}))
    cited = PolicyLinkRepository(db).documents_by_cluster(MIN_CONFIDENCE)
    briefs = [tokens(b.get("title") or "") for b in PolicyBriefRepository(db).tracked(("facts_ready", "awaiting_text"))]
    clusters = {
        c["cluster_id"]: c
        for c in db.story_clusters.find(
            {"cluster_id": {"$in": [r["cluster_id"] for r in rows]}}, {"cluster_id": 1, "canonical_title": 1, "keywords": 1}
        )
    }

    drop = []
    for row in rows:
        cluster = clusters.get(row["cluster_id"]) or {}
        score, reasons = score_cluster(
            cluster.get("canonical_title") or "", cluster.get("keywords") or [], cited.get(row["cluster_id"], []), briefs
        )
        if score < THRESHOLD and _banking_only(row, cluster.get("canonical_title") or "", cited):
            drop.append((row, cluster.get("canonical_title", "?"), score, reasons))

    print(f"policy-worker assignments: {len(rows)} | would remove: {len(drop)} | keep: {len(rows) - len(drop)}")
    for row, title, score, reasons in drop:
        print(f"  - {score:.2f} {title[:80]}")

    if args.apply and drop:
        backup = [{**{k: v for k, v in row.items() if k != "_id"}, "title": title, "new_score": score} for row, title, score, _ in drop]
        with open(args.backup, "w", encoding="utf-8") as fh:
            json.dump({"at": datetime.now(timezone.utc).isoformat(), "rows": backup}, fh, ensure_ascii=False, default=str, indent=1)
        result = mappings.delete_many({"_id": {"$in": [row["_id"] for row, *_ in drop]}})
        print(f"removed {result.deleted_count}; backup: {args.backup}")


if __name__ == "__main__":
    main()
