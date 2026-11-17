# Curation API: build a ~30-minute story from clusters (scenes only)

A person or Claude browses clusters and their facts, then builds a **curated
story**: a central question, ordered chapters (each drawing on several
clusters) and the scenes written for those chapters. Everything stays inside
story-intelligence: no vimo-ai, no LLM call, no video. The scenes are the
deliverable for now.

Auth: header `X-Story-Api-Token`. Prefix: `/story-intelligence/curation`.
Code: `services/curation_service.py`, `api/routes_curation.py`, collection `curated_stories`.

## Read

| Call | Returns |
|---|---|
| `GET /clusters?q=&category_id=&since_days=30&status=&min_articles=&min_facts=&exclude_published=&sort=recent\|articles&limit=50` | Compact catalog: `cluster_id`, title, category, status, article/source count, top keywords, entities, `fact_count`, `fact_seconds` (raw material if every fact were read once), `published`, `possible_followup_of` |
| `GET /clusters/{cluster_id}/facts` | Latest fact sheet: facts (`fact_id`, `text`, confirmed/single_source, `event_time`, priority, source count), timeline, conflicting facts, unknowns |

`fact_seconds` overstates usable material: facts repeat across sources and clusters.

## Write

| Call | Body |
|---|---|
| `POST /stories` | `{title, central_question, target_seconds?=1800, notes?, chapters?}` |
| `PUT /stories/{id}/chapters` | `{chapters: [{chapter_id?, title, question?, cluster_ids[], target_seconds?, notes?}]}`; ids default to `ch_01`... |
| `PUT /stories/{id}/scenes` | `{scenes: [{scene_id?, chapter_id, headline, narration, grounding_mode, fact_refs: [{cluster_id, fact_id}], visual_hint?}]}`; ids default to `scene_01`... |
| `PATCH /stories/{id}` | `title`, `central_question`, `target_seconds`, `notes`, `status` (`draft`/`ready`/`archived`) |
| `GET /stories`, `GET /stories/{id}`, `DELETE /stories/{id}` | |

PUT replaces the whole list. Each write bumps `revision`.

Scene rules (400 with the reason otherwise):
- `fact_grounded` (default) must cite at least one fact, and each fact must belong to a cluster of **that chapter**.
- `general_knowledge` covers background the facts don't state. Keep it at most 15% of the narration (see estimate).
- Cited facts are snapshotted (`text`, `fact_key`), so a later fact-sheet revision can't change what a scene cites.
- A chapter that still has scenes can't be removed: update scenes first.

## Estimate

`GET /stories/{id}/estimate` returns:
- total `narration_seconds` vs `target_seconds`, and `gap_seconds`;
- per chapter: available/used/unused facts, available fact seconds, narration seconds, target (the chapter's own, else an even split), gap;
- `general_knowledge_ratio`;
- `duplicate_fact_refs` (a fact that is the main point of several scenes);
- `stale_fact_refs` (cited facts gone from the latest sheet);
- `warnings` in plain words.

Seconds use the pipeline's estimate (`ScriptDurationValidator.WORDS_PER_SECOND`), not vimo-ai's real TTS timing.

## Suggested loop (for Claude)

1. Catalog with `min_facts` and `sort=articles` to find thick clusters; read facts of candidates.
2. Write the central question and 5–6 chapters, each a sub-question with its clusters
   (news, background from older clusters, policy, impact on viewers, viewpoints).
3. Write scenes chapter by chapter, citing facts. One main place per fact. No padding.
4. Run the estimate; fill thin chapters with more clusters rather than longer narration.
5. Mark `ready` when the gap is closed and there are no warnings.
