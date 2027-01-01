"""Re-extract stored articles' names with the current extractor and send them to KIE.

Reads MongoDB only. Safe to stop and repeat: an article's run is replaced, and ids listed in
``--done`` are skipped. ``--dry-run`` extracts and counts without sending.

    nice python backfill_mentions.py --limit 33000 --shard 0/2 --done done-0.txt
"""

import argparse
import time
from pathlib import Path

import settings  # noqa: F401  (loads .env before settings.config is read)
from clients.kie_client import KieClient
from pipeline.entity import observer
from pipeline.entity.mention_rows import mention_rows
from pipeline.features.article_extraction import ARTICLE_EXTRACTION_VERSION, ArticleExtractionService
from pipeline.preprocessing.evidence_builder import EvidenceUnit
from repositories.entity_dictionary_repository import EntityDictionaryRepository
from services import knowledge_bridge
from settings.config import KIE_API_KEY, KIE_URL
from settings.db import get_db


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=33000, help="newest extractions")
    parser.add_argument("--shard", default="0/1")
    parser.add_argument("--done", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    part, parts = map(int, args.shard.split("/"))
    done_file = Path(args.done) if args.done else None
    done = set(done_file.read_text().split()) if done_file and done_file.exists() else set()

    db = get_db("core")
    knowledge_bridge.connect(EntityDictionaryRepository(db))
    observer.configure(None)  # old articles are not new sightings
    kie = KieClient(KIE_URL, KIE_API_KEY, timeout=60)
    service = ArticleExtractionService(db)
    ids = [d["_id"] for d in db.article_extractions.find({}, {"_id": 1}).sort("_id", -1).limit(args.limit)]
    ids = ids[part::parts]
    sent = rows_total = failed = 0
    started = time.monotonic()
    for start in range(0, len(ids), 100):
        for doc in db.article_extractions.find({"_id": {"$in": ids[start:start + 100]}},
                                               {"source_item_id": 1, "evidence_units": 1}):
            document = str(doc["source_item_id"])
            if document in done:
                continue
            try:
                units = [EvidenceUnit(**unit) for unit in doc.get("evidence_units") or []]
                text = "\n".join(unit.text for unit in units)
                rows = mention_rows(service._entities(text, service._mentions(units)), units)
                if not args.dry_run:
                    kie.save_mentions(document, f"article-v{ARTICLE_EXTRACTION_VERSION}", rows)
                    if done_file:
                        with done_file.open("a") as handle:
                            handle.write(document + "\n")
            except Exception as exc:
                failed += 1
                print("failed", document, type(exc).__name__, flush=True)
                if failed >= 50:
                    raise SystemExit("too many failures")
                continue
            sent += 1
            rows_total += len(rows)
        print(f"articles {sent} mentions {rows_total} failed {failed} "
              f"seconds {time.monotonic() - started:.0f}", flush=True)


if __name__ == "__main__":
    main()
