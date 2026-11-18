---
name: find-long-story-cluster
description: How to find the single most valuable cluster (with the most usable material) for a long, ~30+ minute curated story. Use when asked to "find a cluster for a long video", scan the whole cluster database, pick a story with enough facts, or before building a curated story with the curation API.
---

# Finding a cluster for a long curated story

Goal: one cluster (or group) whose fact sheet holds enough *distinct, narratable*
facts for a 30+ minute video, with a clear narrative arc. Done once for the
ASEAN trial and once for the Trương Mỹ Lan case (196,537 clusters scanned).

## 1. Scan the whole catalog (fast path)
- Endpoint: `GET /story-intelligence/curation/clusters` (see `backend/docs/curation-api.md`).
  Header `X-Story-Api-Token` from the `$STORY_API_TOKEN` env var -- never echo or commit it.
- Do NOT use `min_facts` / `sort=articles` for a full scan: they over-fetch. Use the
  default `sort=recent` with a cursor: pass the previous `next_after` as `after`,
  `limit=200`, until `next_after` is null. Fact counts are computed inside MongoDB
  (`FactSheetRepository.summaries_for_clusters`).
- Cost: ~0.77 s per 200-cluster page, ~12.6 min for ~200k clusters. Run it in the
  background; a foreground call times out.
- `since_days` is capped by `MAX_SINCE_DAYS` (365). Older clusters are out of reach
  until that cap is raised -- say so when reporting.
- Run `scripts/scan_clusters.py <out_dir>` (writes `all_clusters.jsonl`, keep it in
  the scratchpad, not in the repo).

## 2. Shortlist
`scripts/rank_clusters.py all_clusters.jsonl` filters `fact_seconds>=1500`,
`source_count>=5`, `article_count>=10` and ranks by `fact_seconds * log2(1+source_count)`,
one row per title.

Why not rank by raw `fact_seconds`: `fact_seconds` (words / 4.8 wps) overstates
usable material -- big group clusters repeat facts across sources and clusters,
and roundups ("chính sách thay đổi trong tháng") have no through-line. Skip
roundups and clusters with many near-duplicate sibling clusters.

## 3. Read before choosing (do this for the top 3-5)
Fetch `GET .../clusters/{id}/facts` and check:
- unique facts (distinct `fact_key`, and the first ~60 normalised chars), total words;
- priority mix (`primary` / `important` / `supporting`);
- confirmed vs `single_source` share -- very high single_source means narrate with
  attribution ("theo kết luận điều tra"), never as established fact;
- timeline length and spread of `event_time`; conflicts / unknowns count;
- a narrative arc and a natural central question (a title that is already a question is a plus).
Pick the story with value + arc, not just the longest. Report the alternatives and why they lost.

## 4. Known data traps (seen in the Trương Mỹ Lan cluster)
- Some `event_time` values are wrong (e.g. a 2/3-1/3 split dated 2026-03-02). Do not narrate them as dates.
- Facts extracted from headlines/captions get attached to the wrong entity (a price of 192.3 tỷ
  attributed to the wrong property; checked by recomputing 5% discounts). Recompute arithmetic
  before trusting a number that is tied to a named asset.
- Sources disagree on counts (42,367 vs 42,637 creditors; two sets of loan amounts). Either skip or
  state both with attribution.
- Future dates (e.g. an auction on a date after today) are plans, write them as "dự kiến".
- People are real: only state what the facts say, "bị đề nghị truy tố" is not "phạm tội".

## 5. Then build the story
Use the curation API (`POST /stories`, `PUT .../chapters`, `PUT .../scenes`, `GET .../estimate`).
Each scene cites facts via `fact_refs`; keep every fact used once (the estimate warns on
duplicates); use `grounding_mode=fact_grounded` (general_knowledge is capped at 15%).
Do not call vimo-ai from this step -- scenes only.
