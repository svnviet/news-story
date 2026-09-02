"""Read-only Entity V2 diagnostic over a bounded MongoDB sample.

This is intentionally not named ``test_*.py``: normal unit-test runs must not
connect to a real database. Run it explicitly when a production-like baseline
is needed and inspect the generated JSONL file.
"""

import argparse
import json
import logging
import os
import re
from collections import Counter
from pathlib import Path

from pipeline.entity.pipeline import EntityPipeline
from pipeline.preprocessing.evidence_builder import EvidenceUnitBuilder
from pymongo import MongoClient
from settings import Config

DEFAULT_LIMIT = 1_000
DEFAULT_BATCH_SIZE = 250
ENABLE_ENV = "SI_ENABLE_REAL_DB_DIAGNOSTIC"
PROJECTION = {
    "_id": 1,
    "source_item_id": 1,
    "snapshot_id": 1,
    "input.title": 1,
    "entities": 1,
}
TRAILING_PUNCTUATION = re.compile(r"[,.;:!?]$")
LEADING_CONNECTORS = ("và ", "của ", "về ")
TRAILING_CONNECTOR = re.compile(r"\s(?:và|của|về)$", re.IGNORECASE)


def _normalized(value):
    return " ".join(str(value or "").casefold().split())


def _legacy_key(entity):
    return entity.get("type"), _normalized(
        entity.get("canonical") or entity.get("text")
    )


def _mention_anomalies(unit, mention):
    anomalies = []
    if unit.text[mention.start : mention.end] != mention.text:
        anomalies.append("OFFSET_MISMATCH")
    if (
        mention.start < 0
        or mention.end > len(unit.text)
        or mention.end <= mention.start
    ):
        anomalies.append("INVALID_SPAN")
    if TRAILING_PUNCTUATION.search(mention.text):
        anomalies.append("TRAILING_PUNCTUATION")
    if _normalized(mention.text).startswith(LEADING_CONNECTORS):
        anomalies.append("LEADING_CONNECTOR")
    if len(mention.text.split()) > 12:
        anomalies.append("LONG_MENTION")
    if "boundary_expansion" in mention.candidate_sources:
        if mention.entity_type != "ORGANIZATION":
            anomalies.append("BOUNDARY_TYPE_CONFLICT")
        if TRAILING_CONNECTOR.search(mention.text):
            anomalies.append("TRAILING_CONNECTOR")
    return anomalies


def _record_payload(document, source_item, snapshot, builder, pipeline):
    article_id = str(document["_id"])
    title = (
        source_item.get("title_raw") or (document.get("input") or {}).get("title") or ""
    ).strip()
    summary = (source_item.get("summary_raw") or "").strip()[:500]
    body = (snapshot.get("text_content") or "").strip()[:1500]
    text = "\n".join(value for value in (title, summary, body) if value)
    units = builder.build(
        source_item_id=document.get("source_item_id"),
        sections=[("title", title), ("summary", summary), ("body", body)],
        article_extraction_id=article_id,
    )
    mentions = []
    extraction_errors = []
    candidate_diagnostics = []
    anomaly_counts = Counter()
    for unit in units:
        diagnostics = []
        try:
            extracted = pipeline.extract(unit, diagnostics=diagnostics)
        except (
            Exception
        ) as exc:  # preserve the rest of an article when one span is malformed
            extraction_errors.append(
                {
                    "evidence_id": unit.evidence_id,
                    "evidence_text": unit.text,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                }
            )
            continue
        candidate_diagnostics.extend(
            {"evidence_id": unit.evidence_id, **item} for item in diagnostics
        )
        for mention in extracted:
            anomalies = _mention_anomalies(unit, mention)
            anomaly_counts.update(anomalies)
            mentions.append(
                {
                    "evidence_id": unit.evidence_id,
                    "evidence_text": unit.text,
                    "text": mention.text,
                    "start": mention.start,
                    "end": mention.end,
                    "entity_type": mention.entity_type,
                    "candidate_sources": mention.candidate_sources,
                    "anomalies": anomalies,
                }
            )

    legacy = [entity for entity in document.get("entities", []) if entity.get("type")]
    v2_keys = {
        (mention["entity_type"], _normalized(mention["text"])) for mention in mentions
    }
    missed_legacy = [
        {
            "text": entity.get("canonical") or entity.get("text"),
            "entity_type": entity.get("type"),
        }
        for entity in legacy
        if _legacy_key(entity) not in v2_keys
    ]
    return {
        "kind": "record",
        "article_extraction_id": article_id,
        "source_item_id": str(document.get("source_item_id")),
        "title": title,
        "text_length": len(text),
        "evidence_count": len(units),
        "evidence_units": [
            {
                "evidence_id": unit.evidence_id,
                "text": unit.text,
                "start_offset": unit.start_offset,
                "end_offset": unit.end_offset,
                "section": unit.section,
            }
            for unit in units
        ],
        "mention_count": len(mentions),
        "mentions": mentions,
        "missed_legacy": missed_legacy,
        "extraction_errors": extraction_errors,
        "candidate_diagnostics": candidate_diagnostics,
        "anomaly_counts": dict(anomaly_counts),
    }


def _batches(cursor, size):
    batch = []
    for document in cursor:
        batch.append(document)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


def run(limit, output, batch_size):
    logging.getLogger().setLevel(logging.WARNING)
    logging.getLogger("pymongo").setLevel(logging.WARNING)
    output.parent.mkdir(parents=True, exist_ok=True)
    builder = EvidenceUnitBuilder()
    pipeline = EntityPipeline()
    totals = Counter()
    client = MongoClient(Config.MONGO_URI, serverSelectionTimeoutMS=10_000)
    database = client[Config.DB_NAME]
    cursor = (
        database.article_extractions.find({}, PROJECTION)
        .sort("_id", -1)
        .batch_size(batch_size)
    )
    if limit is not None:
        cursor = cursor.limit(limit)
    expected = limit or database.article_extractions.count_documents({})

    with output.open("w", encoding="utf-8") as handle:
        index = 0
        for documents in _batches(cursor, batch_size):
            source_ids = [
                document.get("source_item_id")
                for document in documents
                if document.get("source_item_id")
            ]
            snapshot_ids = [
                document.get("snapshot_id")
                for document in documents
                if document.get("snapshot_id")
            ]
            source_items = {
                str(item["_id"]): item
                for item in database.source_items.find(
                    {"_id": {"$in": source_ids}},
                    {"title_raw": 1, "summary_raw": 1},
                )
            }
            snapshots = {
                str(snapshot["_id"]): snapshot
                for snapshot in database.source_snapshots.find(
                    {"_id": {"$in": snapshot_ids}},
                    {"text_content": 1},
                )
            }
            for document in documents:
                index += 1
                try:
                    source_item = source_items.get(
                        str(document.get("source_item_id")), {}
                    )
                    snapshot = snapshots.get(str(document.get("snapshot_id")), {})
                    payload = _record_payload(
                        document, source_item, snapshot, builder, pipeline
                    )
                except (
                    Exception
                ) as exc:  # diagnostic must continue across bad production records
                    payload = {
                        "kind": "record_error",
                        "article_extraction_id": str(document.get("_id")),
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    }
                    totals["record_errors"] += 1
                else:
                    totals["records"] += 1
                    totals["evidence_units"] += payload["evidence_count"]
                    totals["mentions"] += payload["mention_count"]
                    totals["missed_legacy"] += len(payload["missed_legacy"])
                    totals["extraction_errors"] += len(payload["extraction_errors"])
                    totals["invalid_candidate_spans"] += sum(
                        item.get("code") == "INVALID_ENTITY_SPAN"
                        for item in payload["candidate_diagnostics"]
                    )
                    totals.update(payload["anomaly_counts"])
                handle.write(
                    json.dumps(payload, ensure_ascii=False, default=str) + "\n"
                )
                if index % 50 == 0:
                    print(f"processed={index}/{expected}", flush=True)

        summary = {
            "kind": "summary",
            "requested_limit": limit,
            "batch_size": batch_size,
            **dict(totals),
        }
        handle.write(json.dumps(summary, ensure_ascii=False) + "\n")
    client.close()
    print(json.dumps({"output": str(output), **summary}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    group.add_argument("--all", action="store_true")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if os.environ.get(ENABLE_ENV) != "1":
        parser.error(
            f"real database diagnostic is disabled; set {ENABLE_ENV}=1 to enable it explicitly"
        )
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if not 1 <= args.batch_size <= 1_000:
        parser.error("--batch-size must be between 1 and 1000")
    run(None if args.all else args.limit, args.output.resolve(), args.batch_size)


if __name__ == "__main__":
    main()
