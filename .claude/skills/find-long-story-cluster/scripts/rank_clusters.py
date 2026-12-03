"""Ranks the clusters scanned by scan_clusters.py for a long (~30 min+) story.

usage: python rank_clusters.py <all_clusters.jsonl> [top=15]
Filters: fact_seconds>=1500, source_count>=5, article_count>=10. Score =
fact_seconds * log2(1 + source_count), one row per title. The score only
shortlists -- read the facts before choosing (see SKILL.md)."""
import json
import math
import sys

path, top = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 15
best = {}
for line in open(path, encoding="utf-8"):
    row = json.loads(line)
    if row["fact_seconds"] < 1500 or row["source_count"] < 5 or row["article_count"] < 10:
        continue
    row["score"] = row["fact_seconds"] * math.log2(1 + row["source_count"])
    key = row["title"].strip().lower()
    if key not in best or row["score"] > best[key]["score"]:
        best[key] = row
for row in sorted(best.values(), key=lambda r: -r["score"])[:top]:
    print(f'{row["score"]:9.0f}  {row["fact_seconds"]:7.0f}s  facts={row["fact_count"]:5d}  art={row["article_count"]:3d}  src={row["source_count"]:2d}  {row["cluster_id"]}  {row["title"][:80]}')
