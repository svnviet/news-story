"""Run Story Intelligence for news that the sync layer already collected."""

import argparse
import asyncio
from datetime import datetime, timedelta, timezone

from story_intelligence.settings.db import get_db
from story_intelligence import StoryPipeline
from story_intelligence.repositories import ensure_indexes


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since-hours", type=int, default=24, help="Process items first seen within this window")
    parser.add_argument("--limit", type=int, default=100, help="Maximum items to process")
    parser.add_argument("--sources", nargs="*", help="Optional source_id allow-list")
    return parser.parse_args()


def main():
    args = parse_args()
    db = get_db("core")
    ensure_indexes(db)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, args.since_hours))
    query = {"first_seen_at": {"$gte": cutoff}}
    if args.sources:
        query["source_id"] = {"$in": args.sources}
    items = list(db.source_items.find(query, {"_id": 1}).sort("published_at", -1).limit(max(1, args.limit)))
    pipeline = StoryPipeline(db)
    counters = {"completed": 0, "errors": 0}
    for index, item in enumerate(items, 1):
        try:
            result = asyncio.run(pipeline.process_new_item(item["_id"]))
            counters["completed"] += 1
            print(
                f"[{index}/{len(items)}] {result['cluster_action']} "
                f"cluster={result['cluster_id']} trend={result['trend_level']} script={result['script_status']}"
            )
        except Exception as exc:
            counters["errors"] += 1
            print(f"[{index}/{len(items)}] ERROR {item['_id']}: {type(exc).__name__}: {exc}")
    print(f"Done: {counters}")


if __name__ == "__main__":
    main()
