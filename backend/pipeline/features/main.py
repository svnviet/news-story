"""Build versioned keyword/entity/product/event extraction documents."""

import argparse

from settings.db import get_db

from .article_extraction import ArticleExtractionService


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--source", help="Optional source_id")
    args = parser.parse_args()
    db = get_db("core")
    query = {"title_raw": {"$nin": [None, ""]}}
    if args.source:
        query["source_id"] = args.source
    service = ArticleExtractionService(db)
    counters = {"completed": 0, "failed": 0}
    for item in (
        db.source_items.find(query).sort("published_at", -1).limit(max(1, args.limit))
    ):
        snapshot = db.source_snapshots.find_one(
            {"source_item_id": item.get("source_item_key")}
        )
        try:
            result = service.extract_item(item, snapshot)
            counters["completed"] += 1
            print(
                f"[{counters['completed']}] {item['source_id']} keywords={len(result['keywords'])} entities={len(result['entities'])}"
            )
        except Exception as exc:
            counters["failed"] += 1
            print(f"FAILED {item.get('_id')}: {type(exc).__name__}: {exc}")
    print(f"Article extraction done: {counters}")


if __name__ == "__main__":
    main()
