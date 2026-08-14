# Story Intelligence Repo Split Plan

## 1. Purpose and scope

This document defines the target architecture and migration plan for
extracting `story_intelligence/` out of the `news-collection` monorepo into
its own git repository and its own runnable service — not just a folder
that happens to be importable — with its own logical MongoDB database on
the **same** MongoDB deployment core uses (not a separate physical
deployment — see §3 for why). "Its own service" specifically means: a real
FastAPI process (§3.5) that `app.py` talks to over HTTP, not a Python
package `app.py` imports and calls in-process. It is a plan, not an
in-progress migration — nothing described here has been executed. It
should be read alongside [`sync/CLAUDE.md`](../../sync/CLAUDE.md) and
[`sync/planning/sync-architecture.md`](../../sync/planning/sync-architecture.md),
which already define the boundary from core's side: core publishes a
durable MongoDB handoff (`cluster_jobs`) and must never import or call into
`story_intelligence`. This plan makes the reverse direction — story's
dependency on core — explicit and finite instead of implicit.

Today `story_intelligence` lives in the same repo and reads/writes the same
`vn-news` MongoDB database as core (`sync/`, `model_category/`, the Flask
app). That makes "separate service" aspirational only: a single `git push`
can break both sides, and a single MongoDB outage takes both down together.

## 2. Current coupling (as found, 2026-08)

### 2.1 Code-level imports, story → core

Only two non-`settings` imports of core code exist anywhere in
`story_intelligence/` production code:

- `story_intelligence/features/article_extraction.py`
- `story_intelligence/clustering/cluster_service.py`

Both import `VietnameseKeywordExtractor` from
`sync.extract_normalizer.vietnamese_keywords`.

Every other core dependency is `from settings.db import client` (the shared
Mongo client). Three entrypoints bypass even that and hardcode
`client["vn-news"]` directly: `story_intelligence/main.py`,
`story_intelligence/pipeline_worker.py`, `story_intelligence/setup_indexes.py`.

(`story_intelligence/tests/` additionally has 9 files importing `sync/*`
directly to test it in place — a pre-existing test-ownership mismatch,
already flagged in an earlier session and intentionally left alone. Not
addressed by this plan.)

### 2.2 Code-level imports, core → story

`app.py` imports `StoryPipeline`, `IntelligenceRepository`,
`aggregate_cluster_features`, `published_registry`, `process_cluster`,
`build_editorial_view`, `ensure_indexes` and wires 6 routes
(`/story-intelligence`, `/story-intelligence/process-batch`,
`/story-intelligence/process/<id>`, `/story-intelligence/clusters/<id>`,
`/story-intelligence/clusters/<id>/recalculate`, plus the `flask
story-init` CLI command). `templates/story_intelligence/*.html` render
story-shaped data but are core-owned Jinja templates. Root `main.py` also
imports `ClusterWorker`, `ContextWorker`, `ArticleExtractionService`,
`ScriptWorker`, `VerificationWorker` to run story stages inline as part of
the News Sync pipeline run.

### 2.3 Data coupling (the hard part)

This is not a read-only relationship. story_intelligence:

- **Reads** core-owned `source_items` (title/summary/published_at/etc.) and
  `source_snapshots` (normalization output, `extracted_blocks`).
- **Writes onto core's `source_items` document**:
  `content_intelligence.{content_type,trend_eligible,markers,syndication_group_id}`
  and top-level `syndication_group_id`, from `story_pipeline.py` and
  `verification/worker.py`. story_intelligence owns these fields but they
  live on core's collection.
- **Claims and completes jobs from `cluster_jobs`**, a plain (not
  `intelligence_*`-prefixed) collection that core creates
  (`sync/extract_normalizer/service.py`) and story drains
  (`story_intelligence/clustering/worker.py`). This is the intended
  handoff contract per `sync/CLAUDE.md` — core produces, story consumes —
  and is the one cross-boundary data flow this plan should *preserve*, not
  eliminate.
- **Writes into `sync_runs`**, a core-owned run-log collection, using its
  own deterministic `story_{digest}` run IDs alongside core's per-source
  run docs. This is incidental reuse, not a real contract, and should stop.
- Has **zero coupling** to the `sources` registry collection.

story_intelligence owns a large set of collections with no core
dependency: `story_clusters`, `cluster_memberships`, `cluster_images`,
`cluster_recompute_runs`, `fact_sheets`, `script_projects`, `script_jobs`,
`media_jobs`, `media_projects`, `context_jobs`, `verification_jobs`,
`article_extractions`, `geo_entities`, and the newer structured-pipeline
`intelligence_*` collections (`intelligence_source_versions`,
`intelligence_evidence_units`, `intelligence_entity_mentions`,
`intelligence_entity_links`, `intelligence_cluster_entities`,
`intelligence_actions`, `intelligence_facts`, `intelligence_relationships`,
`intelligence_story_plans`, `intelligence_jobs`, `intelligence_diagnostics`,
`intelligence_cluster_jobs` — note this last one is unrelated to the plain
`cluster_jobs` handoff above, despite the similar name).

### 2.4 `generation/` — deleted (2026-08-10)

`story_intelligence/generation/worker.py` imported `media_generation.pipeline`,
a package that did not exist anywhere in this repo — `ScriptWorker`
(a durable-queue wrapper around media generation) could never actually run.
**Correction to the original version of this section:** it claimed this
broke `story-pipeline.service` and `news-sync.service` in production —
that was wrong. Neither `pipeline_worker.py` nor root `main.py` ever
imported `ScriptWorker`; both already had it disabled with an explanatory
docstring (`python main.py --help` and `import
story_intelligence.pipeline_worker` both verified working *before* this
deletion too). The only files that actually imported `media_generation`
were inside `generation/` itself, plus one orphaned test
(`tests/test_media_generation.py`) and one that imported the now-gone
`ScriptWorker` directly (`tests/test_script_worker.py`) — both deleted
alongside it. `story_intelligence/README.md` already states Writer/LLM/
TTS/video/media are out of scope for this package ("the typed
`story_intelligence` service ends at StoryPlan"), so this was finishing an
already-decided removal, not a new scope decision. `scripting/`
(`ScriptService`, `ScriptRenderer`, `OriginalityValidator`, etc.) is a
separate, self-contained module with no `media_generation` import — it's
what the API script/fact-sheet endpoints below actually call, and was not
touched. `story_intelligence/api/` was dead at the time this section was
first written (nothing mounted it) — §3.5 has since turned it into the
running service; see its "Status" note for what's actually built.

### 2.5 Shared third-party dependencies

`scikit-learn` and `underthesea` are needed by **both** sides
(`model_category/`, `sync/extract_normalizer/` on core's side, in addition
to story_intelligence) — they cannot simply move out of core's
`requirements.txt` when story's dependencies are split into their own file.
`fastapi`, `scipy`, `PyYAML`, `pycountry` are story-only. `PySocks` has no
direct import anywhere in the repo (core or story) — likely an unused
transient dependency, worth dropping rather than carrying into either repo.

## 3. Target architecture

story_intelligence reads a large fraction of `source_items`' fields on
essentially every article, and does so via plain `find`/`find_one` calls,
not `$lookup` aggregations (confirmed — no `$lookup` usage anywhere in
`story_intelligence/`). MongoDB doesn't support `$lookup` across databases
at all, even on the same server, so that constraint is not what's actually
at stake here — the real question is only added network latency. Given how
much of `source_items` story touches on essentially every run, physically
separating the deployment (a different server/cluster, per the earlier
draft of this plan) would put a constant network hop on that hot path for
very little isolation benefit today, since both sides are operated by the
same team on the same infrastructure right now anyway.

**Decision: same MongoDB deployment, separate logical database.** story_intelligence
gets its own database name (e.g. `vn-news-story`) on the **same** MongoDB
server/replica set core already uses — not a second deployment. This still
gives clean collection ownership (a backup of `vn-news-story` is exactly
"all of story's data," a runaway story query can't corrupt core's
collections since they're different databases), without paying cross-host
latency on every read. `$lookup` still can't cross the two databases even
on the same server, but nothing today relies on that. Physical separation
(a genuinely different deployment/host) is deferred — revisit only if
story_intelligence ends up on different infrastructure from core for
operational reasons (e.g. scaled independently, hosted by a different
team), not before.

```text
   news-collection repo (core)              story-intelligence repo (new)
  +---------------------------+            +----------------------------+
  |  sync/                    |            |  story_intelligence/       |
  |  model_category/          |            |  docs/intelligence/        |
  |  app.py (Flask)           |            |  (own requirements.txt,    |
  |  settings/                |            |   own deploy, own tests)   |
  +-------------+-------------+            +---------------+------------+
                |                                           |
                | writes                          reads/writes own data
                v                                           v
        +---------------------------- same MongoDB server ----------------+
        |  db: vn-news (core)          |          db: vn-news-story       |
        |  source_items, sources,      |<-- same- |  story_clusters,      |
        |  source_snapshots,           |  server, |  cluster_memberships, |
        |  detail_sync_queue,          |  cross-  |  intelligence_*, ...  |
        |  cluster_jobs, sync_runs     |  db      |                       |
        +---------------------------- same MongoDB server ----------------+
```

Two repos, one MongoDB deployment, two databases, and **one explicit,
narrow, documented cross-database dependency** from story to core — not
full decoupling. Given the `source_items` write-back and the `cluster_jobs`
handoff, pretending story_intelligence can be fully data-independent from
core today would be dishonest; the goal is making the dependency small,
explicit, and stable, not zero.

### 3.1 What crosses the DB boundary, and where each collection lives

| Collection | Lives in | story_intelligence access |
|---|---|---|
| `source_items` | core DB (`vn-news`) | cross-database read (fields) + cross-database write (`content_intelligence`, `syndication_group_id` — see §3.2) |
| `source_snapshots` | core DB (`vn-news`) | cross-database read only |
| `sources` | core DB (`vn-news`) | no access (unchanged) |
| `cluster_jobs` (sync→story handoff) | **core DB** (`vn-news`) | cross-database claim/complete (`status` transitions) — core owns the contract, per `sync/CLAUDE.md` |
| `sync_runs` | core DB (`vn-news`) | **no longer written by story** — see §3.3 |
| `story_clusters`, `cluster_memberships`, `intelligence_*`, and all other story-owned collections | **story DB** (`vn-news-story`) | native, no cross-database access needed |

`get_db()` in `settings/db.py` (already built generically during the
earlier core-only DB-split pass) already supports exactly this shape: one
`MongoClient` (one deployment), multiple named databases via
`Config.DB_TARGETS`. On the core side, nothing changes. The new story repo
gets its own minimal DB module, still pointed at the *same* Mongo URI/host,
selecting `vn-news-story` as its primary database and `vn-news` as its
secondary (for the cross-database collections in the table above) — no
dependency on `news-collection`'s `settings` package, just the same
connection string handed to it via its own env vars.

### 3.2 Known follow-up, explicitly out of scope here

Writing `content_intelligence`/`syndication_group_id` onto core's
`source_items` document is a wart this plan does not resolve. The cleaner
target is a story-owned collection keyed by `source_item_id`
(`intelligence_content_flags` or similar) instead of mutating core's
document. That's a real schema change touching whatever reads
`content_intelligence` today (dashboard, editorial views) and is left for a
later, separate plan — doing it as part of the repo split would couple two
unrelated migrations together.

### 3.3 `sync_runs` — drop the shared write

story's use of `sync_runs` for `story_{digest}`-keyed run docs
(`story_intelligence/services/story_pipeline.py`) is convenience reuse of
core's run-log shape, not a real contract — nothing in core reads story's
entries. Before or during the split, story switches to its own `story_runs`
collection in its own DB. Small, contained, no cross-team coordination
needed.

### 3.4 The `/story-intelligence` dashboard

`templates/story_intelligence/*.html` and the routes in `app.py` stay in
the **core** repo — the dashboard is core-owned Jinja UI over story-shaped
data, and moving Jinja templates into a separate repo just to render them
from `app.py` would gain nothing. What changes is *how* that page talks to
story_intelligence — see §3.5.

### 3.5 Restructure story_intelligence as a running FastAPI service, not an importable module

This is the actual point of "not a module": today, whether or not the repo
and DB are split, `app.py` still calls `StoryPipeline.process_batch()` /
`.process_new_item()` etc. as plain Python method calls, in-process. That
only works while both sides share a Python environment. Once
story_intelligence is a separate repo, core can no longer import it at
all — the *only* thing allowed to cross the boundary is a network call.

**What already exists, unused:** `story_intelligence/api/` is a working
FastAPI router scaffold — `create_router(pipeline)` in `api/__init__.py`
wires up `routes_clusters.py` (process/process-batch, list/get/recalculate/
merge clusters, trigger fact-sheet generation), `routes_fact_sheets.py`
(get, edit a fact, generate script), `routes_scripts.py` (get, regenerate,
edit, validate a script). This covers most of what `app.py`'s 5 POST/GET
story routes need. It has never been mounted into a running app: there is
no `FastAPI()` instance anywhere that calls `create_router()`, and
`uvicorn` (or any ASGI server) isn't even in `requirements.txt` —
`fastapi` alone doesn't run anything.

**Target:**

1. Add `story_intelligence/api/app.py`: a `FastAPI()` instance that mounts
   `create_router(story_pipeline)`, plus new endpoints the existing router
   doesn't cover yet — dashboard stats (today computed inline in
   `app.py::story_dashboard`) and job-queue error listing/requeue (the
   `STORY_JOB_QUEUES` feature just added directly in `app.py`). Run it via
   `uvicorn story_intelligence.api.app:app`, as a **new** systemd service
   (`story-api.service`) separate from `story-pipeline.service` — the
   existing `pipeline_worker.py` batch queue-drain stays a CLI worker on
   its 5-minute timer; the API is for synchronous, on-demand editorial
   actions (process one item, recalculate a cluster, edit a fact, requeue
   a failed job).
2. `app.py` in core drops its direct imports of `StoryPipeline`,
   `IntelligenceRepository`, `aggregate_cluster_features`,
   `published_registry`, `process_cluster`, `build_editorial_view`,
   `ensure_indexes` entirely, and instead holds a small HTTP client
   (`requests`, already a core dependency) pointed at the new service's
   base URL. The 6 `/story-intelligence*` routes become thin proxies:
   build the request, call the API, render the same templates with the
   JSON response.
3. **Reads vs writes, decided explicitly rather than left implicit:**
   recommend *all* dashboard traffic — including read-only list/stat
   views, not just actions — goes through the API once it exists, not a
   mix of "writes via HTTP, reads via direct cross-database query." A
   partial split (some reads still hitting `vn-news-story` directly from
   `app.py`) keeps a second, informal contract alive right next to the
   real one, which defeats the purpose of building the API in the first
   place. This does mean `app.py` no longer needs *any* MongoDB access to
   `vn-news-story` — only the API process does.
4. **Auth:** this is an internal editorial tool, not a public API. Bind
   `uvicorn` to localhost or an internal network interface (matching how
   detail-crawl workers already don't expose ports per `sync/CLAUDE.md`),
   or add a shared-secret header core sends on every request. Either is
   fine; pick one before deploying — don't ship the endpoint open.
5. Add `uvicorn` to story's slice of `requirements.txt` (it already lists
   `fastapi`; `uvicorn` was simply never added because nothing ran it).

This subsumes §4.1's earlier framing of `story_intelligence/api/` as dead
code to delete — it isn't dead weight, it's the unfinished half of the
real service boundary. §4.1 below is updated accordingly: only
`generation/` is recommended for deletion (out of scope per story's own
README, and the actual source of the broken import); `scripting/` and
`api/` are not — the API's script/fact-sheet endpoints depend on them.

### 3.6 Target repo layout

**This is step 1 whenever the plan is actually executed** — the directory
structure below is what §5's `git filter-repo` extraction produces, and
it's the frame everything else in this document (§4's pre-extraction
fixes, §5's data migration) gets built into. Establishing it first, before
writing any new code, means every later step has a concrete destination
instead of an implied one.

**Status: §5 step 2 (§3.5's FastAPI service) is done, inside this repo, not
yet extracted.** The tree below is marked `[done]`/`[pending]` per item —
everything still lives under `news-collection/story_intelligence/` today;
`git filter-repo` (§5 step 3 onward) hasn't run.

```
story-intelligence/                     # new repo root (not yet created — still news-collection/story_intelligence/)
├── story_intelligence/                 # package — carried over close to as-is
│   ├── api/                            # [done] real service, not a scaffold anymore
│   │   ├── app.py                      # [done] FastAPI() instance, mounts create_router() +
│   │   │                               #        routes_dashboard's router, token auth
│   │   ├── responses.py                # [done] MongoJSONResponse — bson-safe serialization,
│   │   │                               #        needed because FastAPI's own jsonable_encoder
│   │   │                               #        chokes on raw ObjectId
│   │   ├── routes_dashboard.py         # [done] NEW — dashboard stats/list, cluster detail,
│   │   │                               #        structured-pipeline recalculate, job-error
│   │   │                               #        list/requeue, admin ensure-indexes
│   │   └── routes_clusters.py, routes_fact_sheets.py, routes_scripts.py
│   │                                   # [done] existing scaffold, fixed to return
│   │                                   #        MongoJSONResponse (previously dead code —
│   │                                   #        never actually mounted/run before §5 step 2)
│   ├── clustering/, context/, verification/, entity*/, facts*/, ...
│   │                                   # domain logic — unchanged, moved as-is
│   ├── scripting/                      # kept — API's script endpoints depend on it (§2.4)
│   ├── persistence/, repositories/     # kept
│   ├── job_worker.py                   # kept — shared MongoJobWorker base
│   ├── pipeline_worker.py              # kept — CLI batch drain, runs under story-pipeline.timer
│   ├── setup_indexes.py                # kept, updated to use the new settings/db.py
│   ├── main.py                         # kept or dropped — currently a low-value manual entrypoint
│   └── generation/                     # [done] deleted (§2.4, §4.1) — no longer present
├── settings/
│   └── db.py                           # [pending] NEW, small — one MongoClient, two database
│                                       #   names: primary "vn-news-story", secondary "vn-news"
│                                       #   (read source_items/source_snapshots, read+write
│                                       #   cluster_jobs, write content_intelligence) — §3.1.
│                                       #   Today's API still reuses core's settings/db.py and
│                                       #   the single "vn-news" database (intentional — §5 step 2
│                                       #   was scoped to the HTTP boundary only, not the DB split)
├── docs/
│   └── intelligence/                   # [pending] move as-is from today's docs/intelligence/
├── deploy/
│   ├── systemd/
│   │   ├── story-pipeline.service      # [pending] move from news-collection/deploy/systemd/
│   │   ├── story-pipeline.timer
│   │   └── story-api.service           # [done] written, not yet moved — currently at
│   │                                   #        news-collection/deploy/systemd/story-api.service
│   └── windows/run-story-pipeline.ps1  # [pending] move as-is
├── tests/                              # [pending] move from story_intelligence/tests/, MINUS the
│                                       #   9 files that import sync/* directly (§2.1)
├── requirements.txt                    # [done in-place] uvicorn added to the shared requirements.txt;
│                                       #   splitting into its own file is still [pending]
├── pyproject.toml                      # [pending] pytest markers / formatter config, if split out
├── CLAUDE.md                           # [done] written, not yet moved — currently at
│                                       #        news-collection/story_intelligence/CLAUDE.md
└── README.md                           # [pending] kept, "Setup" section updated for the new settings/db.py
```

Notes:

- `story_intelligence/` stays a **nested package**, not flattened to repo
  root — every internal `from story_intelligence.xxx import ...` keeps
  working unchanged, which keeps the `git filter-repo` history rewrite and
  any test-import fixes mechanical rather than a full rename pass.
- `templates/story_intelligence/*.html` and the `/story-intelligence*`
  routes in `app.py` are **not** part of this layout — per §3.4 they stay
  in core, talking to `story-api.service` over HTTP.
- `story_intelligence/api/app.py` is the one genuinely new file this
  layout depends on — `api/__init__.py` today only defines
  `create_router()`, nothing currently instantiates `FastAPI()` or serves
  it.

## 4. Pre-extraction fixes (done in *this* repo, before any split)

These are small, contained, and worth doing regardless of whether/when the
split happens — they remove accidental coupling and fix a currently-broken
production job:

1. **[done, 2026-08-10]** Deleted `story_intelligence/generation/` (all 3
   files) plus its two orphaned tests (`tests/test_media_generation.py`,
   `tests/test_script_worker.py`). Matches what
   `story_intelligence/README.md` already documented as out of scope.
   Updated `main.py`/`pipeline_worker.py` docstrings, which previously said
   "disabled, re-enable once fixed" — now say it's removed and scripts
   generate on demand via the API instead. See §2.4 for the correction to
   this section's original "breaks production" claim — turned out neither
   entrypoint ever imported `ScriptWorker`, so this was a clean, no-blast-
   radius deletion, not a production fix. (`scripting/` and
   `story_intelligence/api/` were **not** touched — see §3.5, `scripting/`
   is self-contained and the API depends on it.)
2. **[done, 2026-08-10]** Duplicated `VietnameseKeywordExtractor` into
   `story_intelligence/preprocessing/vietnamese_keywords.py` (exported
   from `story_intelligence.preprocessing`), dropping the
   `sync.extract_normalizer` import from `features/article_extraction.py`
   and `clustering/cluster_service.py`. The two copies are independent —
   documented in the new file's header as expected to diverge once story
   is a separate repo, not a shared-source pair to keep in lockstep.
3. **[done, 2026-08-10]** Switched the 3 hardcoded-`client["vn-news"]`
   entrypoints (`story_intelligence/main.py`, `pipeline_worker.py`,
   `setup_indexes.py`) to `get_db("core")`. (Left `context/main.py`,
   `features/main.py`, `clustering/main.py`, `clustering/recompute.py`,
   `verification/main.py`, `clustering/mapping_fixture.py`, and the
   `diagnostics/*.py` scripts on `client["vn-news"]` — out of this item's
   explicit scope; same mechanical fix if picked up later.)
4. **[done, 2026-08-10]** Moved `story_pipeline.py`'s audit writes from
   `sync_runs` to a new `story_runs` collection (index moved too, in
   `repositories/__init__.py`). Fixed the same rename in
   `clustering/mapping_fixture.py`'s `RESET_COLLECTIONS` list, and in
   `tests/test_pipeline.py` (updated, not just renamed — it now also
   asserts `sync_runs` stays empty, proving the two collections no longer
   collide). This also fixes a real latent bug: `/sync-dashboard`'s
   "Lịch sử chạy Sync" table was reading `sync_runs` unfiltered, so every
   story-processed item was showing up there as a phantom run with no
   `source_id`/counters — gone now that story writes elsewhere.

Also discovered and fixed while wiring §5 step 2's API service: `app.py`'s
own story_intelligence Flask tests (`tests/test_flask_dashboard.py`, 3
tests) monkeypatched a `web_app.story_pipeline` attribute that no longer
exists post-HTTP-boundary — updated to dispatch through the same FastAPI
routers via `fastapi.testclient.TestClient` instead of real HTTP, so they
still test `app.py`'s routes without a running server (`httpx` added to
`requirements.txt` as a direct test dependency, not just transitive).

None of these required the repo split to happen first; doing them now made
the eventual `git filter-repo` cleaner and left core in a better state
either way.

## 5. Extraction steps (future session — not performed by this plan)

1. **Lay out the target structure first** — §3.6's directory tree. Nothing
   else in this list has a well-defined destination without it; treat it as
   the literal first action taken when this plan moves from document to
   execution, before any code is written or moved.
2. **[done]** Do §3.5 next, still inside this repo, before extracting
   anything: build and deploy `story_intelligence/api/app.py` +
   `story-api.service`, and switch `app.py`'s 6 story routes to call it
   over HTTP instead of importing `StoryPipeline` directly. Verified
   end-to-end: both processes running locally, dashboard/cluster-detail/
   404/requeue all round-trip correctly through the HTTP boundary, `app.py`
   has zero remaining `story_intelligence` imports. All 4 of §4's
   pre-extraction fixes are also done now (§4.1-§4.4) — the only thing
   still pending from this whole phase is splitting `requirements.txt`/
   `settings/db.py` apart, which is §3's DB-split work (steps 3-4 below),
   not this step.
3. Run `git filter-repo` (preferred over `git subtree split` for a cleaner
   resulting history) against a **fresh clone** of `news-collection` — never
   the working repo — populating the §3.6 layout: `story_intelligence/`,
   `docs/intelligence/`, `story_intelligence/tests/` (minus the 9 files that
   import `sync/*` directly — those either stay behind or get rewritten
   against fixtures, decided separately), the story slice of
   `requirements.txt`, `deploy/systemd/story-pipeline.{service,timer}` and
   the new `story-api.service` from step 2,
   `deploy/windows/run-story-pipeline.ps1`.
4. In the new repo, add the `settings/db.py` from §3.6: one `MongoClient`
   pointed at the **same** Mongo URI core uses, selecting `vn-news-story`
   as the primary database and `vn-news` as the secondary (read
   `source_items`/`source_snapshots`, read+write `cluster_jobs`, write
   `content_intelligence`) — configured via its own env vars, no dependency
   on `news-collection`'s `settings` package.
5. In `news-collection`, delete `story_intelligence/`, `docs/intelligence/`,
   the `flask story-init` command in `app.py`, the story stages in root
   `main.py`, and `deploy/systemd/story-pipeline.*`. **Keep**
   `templates/story_intelligence/` and the `/story-intelligence*` routes in
   `app.py` — per §3.4/§3.5 they stay in core, now calling the new
   service's HTTP API (already true since step 2) instead of importing
   story code, so nothing about them needs to change at this step. Update
   `README.md`/`docs/architecture.md`'s Story Intelligence footnotes to
   point at the new repo's URL instead of `story_intelligence/README.md`.
6. Data migration: since it's the same MongoDB deployment, this is a
   same-server namespace move (`mongodump --db vn-news --collection <name>`
   piped into `mongorestore --db vn-news-story`, or an equivalent one-off
   script using `copydb`-style per-collection copy) for every story-owned
   collection (§2.3's list) — no cross-host transfer needed. `cluster_jobs`
   and `sync_runs`/`story_runs` are excluded — they stay in `vn-news` per
   §3.1 and §3.3.
7. Deploy the new repo's `story-pipeline.service`/`.timer` and
   `story-api.service`, configured with the same Mongo URI and
   `vn-news-story`/`vn-news` database names; point `app.py`'s HTTP client
   at the new service's real address; retire the old repo's copies.

## 6. Verification (once extraction is executed)

- New repo: `pytest story_intelligence/tests` passes against a mocked
  MongoDB (matching the existing `mongomock` pattern) with zero imports
  resolving into `news-collection`.
- Old repo: `grep -r "story_intelligence" --include="*.py" app.py main.py
  services.py settings/ sync/ model_category/` returns nothing (dashboard
  templates/routes stay, per §3.4, but must contain zero Python imports of
  story code — HTTP only); `python -c "import app"` and `python main.py
  --help` both succeed (confirms `generation/`'s breakage, if fixed in §4,
  doesn't regress once story code is gone entirely).
- API check (do this in step 2 of §5, before any repo split): with
  `story-api.service` running locally, `/story-intelligence` dashboard,
  process-batch, single-item process, cluster recalculate, fact edit, and
  script regenerate/edit/validate all work end-to-end through HTTP calls,
  not direct Python calls — verified by literally stopping `app.py`'s
  access to `story_intelligence` imports (e.g. temporarily renaming the
  package) and confirming the dashboard still works.
- Cross-database check: a manual `story_intelligence.pipeline_worker` run
  against a test `source_item` correctly claims a `cluster_jobs` entry from
  `vn-news`, writes a `story_clusters` doc to `vn-news-story`, and writes
  `content_intelligence` back onto the correct `source_items` doc in
  `vn-news` — same server, two databases, one client connection per side.

## 7. Open decisions (not resolved by this document)

- ~~`generation/` deletion~~ — **resolved, 2026-08-10**, see §4.1/§2.4.
- **Reads through the API vs. direct cross-database queries** (§3.5 point
  3) — resolved in favor of "all traffic through the API" and built that
  way (§5 step 2, done); flagged here only in case that tradeoff needs
  revisiting once real latency numbers exist.
- **Auth mechanism for `story-api.service`** (§3.5 point 4) — **resolved,
  built**: localhost binding (`story-api.service` binds `127.0.0.1`) plus
  an optional shared-secret header (`X-Story-Api-Token`, no-op when
  `STORY_API_TOKEN` is unset) — set that env var before this ever runs
  somewhere `127.0.0.1` binding alone doesn't protect it.
- **Timing** — this is a reference document, not a scheduled migration. No
  date is proposed for the remaining `[pending]` items (§3.6); execution
  starts only when explicitly requested.
- ~~Whether `story_intelligence/CLAUDE.md` should be written now~~ —
  **resolved, written, 2026-08-10** (`story_intelligence/CLAUDE.md`).
