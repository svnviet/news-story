---
name: story-intelligence-scope
description: Purpose and scope of the news-story (story-intelligence) service - NLP preprocessing of Vietnamese news to select articles, article clusters, cluster groups and trending stories. Use before adding or reviewing a feature, to decide whether it belongs in this repo or in a sibling service (news-collection, news-vimo-ai, yb-integration).
---

# news-story: what this service is for

**Purpose:** take normalized articles handed off by `news-collection` and use
local, mostly deterministic Vietnamese NLP to decide **what is worth covering**:

1. **Articles** - clean/normalize, extract keywords/entities/events, dedupe, fingerprint.
2. **Clusters** - group articles about the same story; verify sources and contradictions.
3. **Cluster groups** - fold related clusters (same event, follow-ups, topic series) together.
4. **Trending** - score clusters (source count, velocity, freshness, category priority, Google Trends match).
5. **Selection** - rank/choose the best eligible cluster, with a fact sheet as evidence.

Output of the service = a ranked, verified, explainable set of stories (+ fact sheet).
Everything after "which story" is a downstream consumer's job.

## In scope (core)

| Area | Where |
|---|---|
| Text normalization, keywords, entities, URL/title fingerprint | `pipeline/preprocessing/`, `pipeline/entity/`, `pipeline/features/`, `pipeline/geocoding/` |
| Clustering + similarity | `pipeline/clustering/` |
| Verification (independent sources, contradictions) | `pipeline/verification/` |
| Cluster groups / follow-ups / topic series | `pipeline/grouping/`, `services/cluster_grouping_service.py` |
| Trend score + Google Trends | `pipeline/trending/`, `services/google_trends_*`, `clients/google_trends_client.py` |
| Categories | `services/cluster_category_service.py` |
| Fact extraction / fact sheet (evidence for a story) | `pipeline/facts/`, `pipeline/context/` |
| Policy relevance -> category / group | `policy/` (relevance, classifier, group_sync) |
| Choosing the best cluster (not publishing it) | `pipeline/auto_publish/selector.py` |
| Durable job queues | `pipeline/story_pipeline_worker.py`, `job_worker.py`, `services/pipeline_job_submitter.py` |
| Review/ops UI for the above | `frontend` pages: Dashboard, Cluster*, Jobs*, GoogleTrendsReview |

## Gray zone (stated by README as in scope, but beyond "selection")

- `pipeline/scripting/*`, `routes_script_plans.py`, `routes_story_structure_preview.py`,
  `FactSelection`, `StoryStructureReview` - Script Plan. README: service "ends at a
  Script Plan"; keep it structural (no prose). Don't grow it further.
- `policy/` intake of government documents - a second data source; keep limited to
  relevance/linking, not document management.
- `dashboard_service` / `system_stats_service` - ops visibility is fine; keep read-only.

## Out of scope (belongs elsewhere)

- Video build/render/upload orchestration: `services/video_publish_service.py`,
  `api/routes_video.py`, `clients/vimo_client.py`, `clients/youtube_integration_client.py`,
  `pipeline/video/*`, `video_job_repository`, `cluster_publication_repository`
  -> `news-vimo-ai` / `yb-integration`.
- Publishing scheduling/execution: `pipeline/auto_publish/worker.py`, schedule/slot
  repositories and routes (only the *selector* is in scope).
- Shortlinks: `clients/shortlink_client.py`, `services/shortlink_service.py`.
- Image collection/selection/mapping: `pipeline/images/`, `image_*` repositories, `ImageMapping` page.
- Website analytics: `services/traffic_stats_service.py`, `routes_traffic_stats.py`, `TrafficStats` page
  -> `news-collection` (owner of `traffic_hits`).
- Repo noise: `backend/nul`, `backend/logs/`, `process_backlog_run.py`,
  `run_backlog_detached.ps1`, `deploy/windows/*claude-remote*`, `.claude/scheduled_tasks.lock`.

## Rules when changing code

- Keep layering `api -> services -> repositories + clients` (see `backend/CLAUDE.md`);
  frontend talks only to story-api (see `frontend/CLAUDE.md`).
- Prefer deterministic/local NLP; any LLM use must be gated and auditable (see `facts/`).
- New feature test: "does it help decide *which* story/article/group/trend to pick, or
  explain why?" If not, put it in a downstream service and expose only a thin client call.
