"""Replay a captured diagnostic JSONL without connecting to MongoDB."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from domain.evidence import EvidenceUnit
from pipeline.entity.pipeline import EntityPipeline

TRAILING_PUNCTUATION = re.compile(r"[,.;:!?]$")
TRAILING_CONNECTOR = re.compile(r"\s(?:và|của|về)$", re.I)
KNOWN_OVER_EXPANSION = re.compile(
    r"(?:\sTrong đó|\squa các thời kỳ|\sđầu thú|\sthực hiện|\s\d+ năm gần đây)$",
    re.I,
)
KNOWN_CUT_SURFACES = {"Trường Đại học Phòng", "trường Đại học Phòng", "Viện Sở"}
NER_LOCATION_TEMPORAL = re.compile(
    r"^\W*(?:sáng|chiều|tối|trưa|ngày|tháng|năm|tuổi|hiệp|cuối năm|đầu năm|h\s+ngày|H\d+$)",
    re.I,
)
NER_LOCATION_NUMERIC_MEASURE = re.compile(
    r"^\W*\d[\d.,-]*\s*(?:%$|(?:tỷ|triệu|nghìn|USD|NDT|m3|độ C|CCN|đợt|MAX|ĐVHC)\b)",
    re.I,
)
REPORT_METRICS = (
    "extraction_exceptions",
    "invalid_entity_spans",
    "OFFSET_MISMATCH",
    "TRAILING_PUNCTUATION",
    "TRAILING_CONNECTOR",
    "BOUNDARY_TYPE_CONFLICT",
    "KNOWN_BAD_EXPANSION",
    "LEADING_CONNECTOR",
    "NER_LOCATION_TEMPORAL",
    "NER_LOCATION_NUMERIC_MEASURE",
)


def anomalies(evidence_text, mention):
    found = []
    if evidence_text[mention.start : mention.end] != mention.text:
        found.append("OFFSET_MISMATCH")
    if TRAILING_PUNCTUATION.search(mention.text):
        found.append("TRAILING_PUNCTUATION")
    if mention.entity_type == "ORGANIZATION" and TRAILING_CONNECTOR.search(
        mention.text
    ):
        found.append("TRAILING_CONNECTOR")
    if (
        "boundary_expansion" in mention.candidate_sources
        and mention.entity_type != "ORGANIZATION"
    ):
        found.append("BOUNDARY_TYPE_CONFLICT")
    if KNOWN_OVER_EXPANSION.search(mention.text) or mention.text in KNOWN_CUT_SURFACES:
        found.append("KNOWN_BAD_EXPANSION")
    if mention.text.casefold().startswith(("và ", "của ", "về ")):
        found.append("LEADING_CONNECTOR")
    if mention.candidate_sources == ["ner"] and mention.entity_type == "LOCATION":
        if NER_LOCATION_TEMPORAL.search(mention.text):
            found.append("NER_LOCATION_TEMPORAL")
        if NER_LOCATION_NUMERIC_MEASURE.search(mention.text):
            found.append("NER_LOCATION_NUMERIC_MEASURE")
    return found


def before_metrics(rows):
    totals = Counter()
    for row in rows:
        if row.get("kind") != "record":
            continue
        totals["records"] += 1
        totals["extraction_exceptions"] += len(row.get("extraction_errors", []))
        for mention in row.get("mentions", []):
            for code in mention.get("anomalies", []):
                totals[code] += 1
            if (
                KNOWN_OVER_EXPANSION.search(mention["text"])
                or mention["text"] in KNOWN_CUT_SURFACES
            ):
                totals["KNOWN_BAD_EXPANSION"] += 1
            if (
                mention.get("candidate_sources") == ["ner"]
                and mention.get("entity_type") == "LOCATION"
            ):
                if NER_LOCATION_TEMPORAL.search(mention["text"]):
                    totals["NER_LOCATION_TEMPORAL"] += 1
                if NER_LOCATION_NUMERIC_MEASURE.search(mention["text"]):
                    totals["NER_LOCATION_NUMERIC_MEASURE"] += 1
    totals["invalid_entity_spans"] = totals["extraction_exceptions"]
    return totals


def replay(rows):
    pipeline = EntityPipeline()
    totals = Counter()
    output_rows = []
    for row in rows:
        if row.get("kind") != "record":
            continue
        totals["records"] += 1
        evidence = {
            unit["evidence_id"]: unit["text"] for unit in row.get("evidence_units", [])
        }
        if not evidence:
            for mention in row.get("mentions", []):
                evidence[mention["evidence_id"]] = mention["evidence_text"]
            for error in row.get("extraction_errors", []):
                evidence[error["evidence_id"]] = error["evidence_text"]

        replayed_mentions = []
        errors = []
        candidate_diagnostics = []
        for evidence_id, text in evidence.items():
            unit = EvidenceUnit(
                evidence_id=evidence_id,
                source_item_id=row.get("source_item_id"),
                article_extraction_id=row.get("article_extraction_id"),
                section="body",
                paragraph_index=0,
                sentence_index=0,
                text=text,
                start_offset=0,
                end_offset=len(text),
                content_hash="replay",
                extractor_version="diagnostic-replay",
            )
            diagnostics = []
            try:
                mentions = pipeline.extract(unit, diagnostics=diagnostics)
            except Exception as exc:
                errors.append(
                    {
                        "evidence_id": evidence_id,
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    }
                )
                continue
            candidate_diagnostics.extend(
                {"evidence_id": evidence_id, **item} for item in diagnostics
            )
            for mention in mentions:
                codes = anomalies(text, mention)
                totals.update(codes)
                replayed_mentions.append(
                    {
                        "evidence_id": evidence_id,
                        "text": mention.text,
                        "entity_type": mention.entity_type,
                        "start": mention.start,
                        "end": mention.end,
                        "candidate_sources": mention.candidate_sources,
                        "anomalies": codes,
                    }
                )
        totals["replayed_evidence_units"] += len(evidence)
        totals["mentions"] += len(replayed_mentions)
        totals["extraction_exceptions"] += len(errors)
        totals["invalid_entity_spans"] += sum(
            item.get("code") == "INVALID_ENTITY_SPAN" for item in candidate_diagnostics
        )
        output_rows.append(
            {
                "kind": "record",
                "article_extraction_id": row.get("article_extraction_id"),
                "title": row.get("title"),
                "mentions": replayed_mentions,
                "extraction_errors": errors,
                "candidate_diagnostics": candidate_diagnostics,
            }
        )
    return totals, output_rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.before.open(encoding="utf-8")]
    before = before_metrics(rows)
    after, output_rows = replay(rows)
    for metric in REPORT_METRICS:
        before.setdefault(metric, 0)
        after.setdefault(metric, 0)
    summary = {
        "kind": "summary",
        "before": dict(before),
        "after": dict(after),
        "database_queried": False,
    }
    with args.after.open("w", encoding="utf-8") as handle:
        for row in output_rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        handle.write(json.dumps(summary, ensure_ascii=False) + "\n")
    args.report.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
