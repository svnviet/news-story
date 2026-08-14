# Story Intelligence module scope

This directory owns the downstream intelligence pipeline: turning
normalized source items handed off by `sync` (via `cluster_jobs`) into
story clusters, verified facts, and — on demand, through its own HTTP
API — draft scripts.

Story Intelligence starts after `sync` finishes normalization. It must not
crawl publishers, parse RSS feeds, or otherwise duplicate anything `sync`
already owns. It must not import from `sync/` except for
`VietnameseKeywordExtractor` (two call sites today, tracked as a
pre-extraction fix in `planning/repo-split-plan.md` §4.1 — don't add more
`sync` imports on top of it). Core (`app.py`) must reach this package only
through `story_intelligence/api/`'s HTTP endpoints, never by importing
Python from here directly — that boundary is already real today, not just
a future-repo aspiration.

If a task here seems to need RSS/crawl logic, mutating `source_items`
fields beyond the ones already listed below, or reaching into `sync/`'s
internals, that's a sign the work belongs elsewhere — stop and confirm
with the user rather than adding the dependency.

## Owns

- Clustering: grouping normalized source items into story clusters
  (`clustering/`)
- Verification and trend calculation (`verification/`, `trending/`)
- Entity extraction: `entity/` (`EntityPipeline`/`EntityService`, used by
  `features/article_extraction.py`)
- Fact identification: `facts/` — Layer 5 (`context/worker.py`), a single
  LLM call per cluster (`facts/llm_fact_extractor.py`) gated by a
  deterministic grounding check (`facts/llm_fact_grounder.py`); see
  "Current state" below and `planning/facts-llm-migration.md`
- On-demand script generation: `scripting/` (`ScriptService`), exposed via
  the HTTP API — not a durable queue stage (see "Current state" below)
- The HTTP API surface (`api/`) — the only way core is allowed to reach
  this package
- Durable job queues per stage: `job_worker.py` (shared
  `MongoJobWorker` base), `pipeline_worker.py` (CLI drain, runs under
  `story-pipeline.timer`), and each stage's own worker module

## Reads / writes

Collections owned outright: `story_clusters`, `cluster_memberships`,
`cluster_images`, `cluster_recompute_runs`, `fact_sheets`,
`script_projects`, `script_jobs`, `media_jobs`, `media_projects`,
`context_jobs`, `verification_jobs`, `article_extractions`, `geo_entities`.

Reads `sync`-owned `source_items` and `source_snapshots`. Also **writes**
`content_intelligence.*` / `syndication_group_id` onto `source_items` — a
known cross-boundary wart (tracked in `planning/repo-split-plan.md` §3.2),
not a precedent for writing other fields there.

Claims and completes jobs from `cluster_jobs` — `sync` creates these
(`sync/extract_normalizer/service.py`), this package drains them
(`clustering/worker.py`). Don't change that contract without checking
`sync/CLAUDE.md` too; both sides depend on its shape.

## Current state vs. target architecture

This still lives inside the `news-collection` monorepo and shares the
`vn-news` MongoDB database and Python environment with `sync`/`app.py`.
`generation/` (a `ScriptWorker` durable-queue stage that depended on a
`media_generation` package that no longer exists anywhere in this repo)
has been removed — it was scope creep beyond what this package's own
README already documents ("ends at StoryPlan"; Writer/LLM/TTS/media are
out of scope). Script generation still happens, just on demand through
`scripting.ScriptService` via the API, not as a pipeline stage.

Fact identification in Layer 5 (`context/worker.py` →
`facts/fact_sheet_service.py`) now uses a single LLM call per cluster with a
deterministic verbatim-quote grounding gate, replacing the regex-based
`FactCandidateBuilder`/`FactDeduplicator`/`ContradictionDetector` chain —
see `planning/facts-llm-migration.md`. The manual/on-demand structured
pipeline (`fact_grounding/`, `fact_classification/`, `fact_relationships/`,
`story_assembly/`, `entity_linking/`, `persistence/cluster_backfill.py`,
the `intelligence_*` collections) and the dashboard's "Context" card
(which depended on it) have been removed entirely, not just disabled — do
not reintroduce either as a production path without re-reading that doc
first.

`app.py`'s `/story-intelligence*` routes talk to `story_intelligence/api/app.py`
over HTTP, not a direct Python import — real today, not aspirational.
What hasn't happened yet: a separate git repo, and a separate MongoDB
database. See `planning/repo-split-plan.md` for the target and what's
actually done so far (check its §3.6 "Status" notes rather than assuming).

## Detail docs

- `planning/repo-split-plan.md` — target architecture and migration plan
  for becoming a separate repo/service
- `planning/facts-llm-migration.md` — why fact identification moved to an
  LLM call, what the old structured pipeline was replaced with, and what
  got deleted
