"""Send stored extractions' mentions to KIE again: what was missed while it was down.

    python send_mentions.py --hours 24        # safe to repeat, an article's run is replaced
"""

import argparse
from datetime import datetime, timedelta, timezone

import settings  # noqa: F401  (loads .env before settings.config is read)
from pipeline.features.article_extraction import ARTICLE_EXTRACTION_VERSION, send_to_kie
from pipeline.preprocessing.evidence_builder import EvidenceUnit
from repositories.entity_dictionary_repository import EntityDictionaryRepository
from services import knowledge_bridge
from settings.db import get_db


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hours", type=float, default=24)
    args = parser.parse_args()
    knowledge_bridge.connect(EntityDictionaryRepository(get_db("core")))
    since = datetime.now(timezone.utc) - timedelta(hours=args.hours)
    sent = 0
    for doc in get_db("core").article_extractions.find(
            {"created_at": {"$gte": since}, "processing.extractor_version": ARTICLE_EXTRACTION_VERSION},
            {"source_item_id": 1, "entities": 1, "evidence_units": 1, "events": 1, "entity_mentions": 1}):
        units = [EvidenceUnit(**unit) for unit in doc.get("evidence_units") or []]
        if not send_to_kie(str(doc["source_item_id"]), doc.get("entities") or [], units,
                           doc.get("events") or [], doc.get("entity_mentions") or []):
            print("stopped: KIE did not take", doc["source_item_id"])
            break
        sent += 1
    print("articles sent", sent)


if __name__ == "__main__":
    main()
