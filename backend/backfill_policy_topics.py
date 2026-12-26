"""One-off: re-evaluate documents skipped before new topics were added, then
backfill their news.

1. skipped briefs (first seen within --days) that now match a topic are
   deleted, so the intake treats them as new;
2. intake re-runs over that wider window;
3. one full policy cycle (link backfill of older news, group sync, classifier,
   mapping) runs.

    python backfill_policy_topics.py --days 120          # dry run
    python backfill_policy_topics.py --days 120 --apply
"""

import argparse
import json
from datetime import datetime, timedelta, timezone

from pymongo import MongoClient

from policy.main import run_once
from policy.relevance import classify_topic
from policy.repositories import GovItemRepository, PolicyBriefRepository
from policy.services import PolicyIntakeService
from settings import Config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=120)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    db = MongoClient(Config.MONGO_URI)[Config.DB_NAME]
    gov = GovItemRepository(db)
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=args.days)
    first_seen = {
        item["document_number"]: item
        for item in gov.recent_documents(args.days, 20000)
        if item.get("document_number")
    }
    skipped = list(db.policy_briefs.find({"status": "skipped", "document_number": {"$in": list(first_seen)}}))
    matches = [b for b in skipped if classify_topic(b.get("title") or "", first_seen[b["document_number"]].get("topic"))]
    print(f"documents seen in {args.days}d: {len(first_seen)} | skipped among them: {len(skipped)} | now matching a topic: {len(matches)}")
    for b in matches[:15]:
        print("  -", classify_topic(b["title"], None), "|", (b.get("title") or "")[:80])
    if not args.apply:
        return

    db.policy_briefs.delete_many({"_id": {"$in": [b["_id"] for b in matches]}})
    briefs = PolicyBriefRepository(db)
    intake = PolicyIntakeService(gov, briefs, window_days=args.days)
    print("intake:", intake.run(limit=len(matches) + 50))
    print("cycle:", json.dumps(run_once(db), ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
