# Story Intelligence Backend

Turns normalized source items handed off by `news-collection`'s sync pipeline
into story clusters, verified facts, and a structured Script Plan.
Clustering and fact identification are automatic (durable job queues);
the Script Plan is generated on demand through the HTTP API.

The service ends at a Script Plan — selected facts, certainty, attribution,
duration budget and constraints. It does **not** write the final Vietnamese
narration itself: that happens in `news-vimo-ai`'s own `SCRIPT_GENERATION`
LLM stage, fed by the `StoryPlan` this repo builds from the Script Plan
(`pipeline/video/story_plan.py`). This repo also does not own TTS, video
rendering, or publishing — all downstream in `news-vimo-ai` /
`yb-integration`, reached via `pipeline/video/`.

## Setup

```bash
pip install -r requirements.txt
python setup_indexes.py
pytest
```

### Running tests fast

`tests/` is split into one subfolder per `pipeline/*` module (`clustering/`,
`trending/`, `facts/`, `scripting/`, `preprocessing/`, `features/`,
`images/`, `entity_v2/`, plus `contract/`/`integration/` for boundary
tests) — not just marker tags on a flat file list. Every test is also
auto-tagged with a level (`layer`/`integration`/`pipeline`/`regression`/
`determinism`/`diagnostic`) and a stage matching its folder. See
`docs/intelligence/test-architecture.md` for the full layout. Scope a run
to just the module you're editing instead of the whole suite:

```bash
# pr-fast: one module's folder, skip slow tests -- e.g. 22 of 229 tests
# when scoped to clustering, 13 when scoped to scripting, instead of the
# full run
pytest -q -m "(layer or integration or regression) and clustering and not slow"
pytest -q tests/clustering  # equivalent, path-based instead of marker-based

# nightly / release profiles: see docs/intelligence/test-architecture.md
```

The names reflect one responsibility each:

```text
API      → PipelineJobSubmitter       (submit/status only)
Schedule → ScheduledJobSubmitter      (find and submit only)
Worker   → StoryPipelineWorker        (the only stage executor)
```

Submit a job and process it:

```python
from settings.db import get_db
from pipeline.story_pipeline_worker import StoryPipelineWorker
from services.pipeline_job_submitter import PipelineJobSubmitter

db = get_db("core")
job = PipelineJobSubmitter(db).submit_item(source_item_id)
StoryPipelineWorker(db).process_queued_jobs()
result = PipelineJobSubmitter(db).get_job_status(job["job_id"])
```

`POST /story-intelligence/process/{source_item_id}` returns `202 Accepted`
with a durable `job_id`; poll `GET /story-intelligence/pipeline-jobs/{job_id}` for
stage status. API and schedule never execute stages. The single
`StoryPipelineWorker` owns feature extraction, clustering, verification, and
context/FactSheet processing.

Run the HTTP API (the only way anything outside this repo is allowed to
reach it):

```bash
uvicorn api.app:app --host 127.0.0.1 --port 8001
```

Run the durable-queue drain (clustering → verification → context/fact-sheet
stages) on a schedule:

```bash
python story_pipeline_worker.py
```

Vietnamese fact extraction is local and no-LLM. `LocalFactExtractor` emits
sentence-scoped candidates, the deterministic grounding gate verifies every
citation, then `FactResolutionService` filters non-statements, groups
conservative cross-source matches, resolves explicit event dates, and assigns
priority with auditable reason codes. Editorial review still matters for
ambiguous language and nuanced contradictions.

## Google Trends keywords

The API crawls Google's official Trending Now RSS feed for Vietnam and
upserts the current keywords into the `google_trends` MongoDB collection.
Stored records include estimated search traffic, start time, image, related
news articles, and first/last-seen timestamps. Missing keywords are retained
as history with `active: false`.

During clustering, a matching keyword binds to the selected story cluster.
Later articles matching that trend prefer the bound cluster with a fixed
Google signal weight of `0.30`, while still passing the existing similarity,
cohesion, and contradiction gates. Matching keywords are stored in
`cluster.trend_keywords` and appended to the metadata tags sent to the upload
integration for every platform. Schedule documents and selection timing are
unchanged.

The in-process worker syncs immediately at startup and then at the configured
interval. It can also be triggered and queried through the API:

```text
POST /trends/google/sync?geo=VN
GET  /trends/google?geo=VN&active=true&limit=100
```

Configuration:

```env
GOOGLE_TRENDS_ENABLED=true
GOOGLE_TRENDS_GEO=VN
GOOGLE_TRENDS_INTERVAL_SECONDS=1800
GOOGLE_TRENDS_TIMEOUT_SECONDS=20
```

## Script Plan

`pipeline/scripting/script_planner.py` (`ScriptPlanner`) turns a fact sheet
into a **structured plan** — it does not write Vietnamese prose. Its job is
structure, selection, certainty/attribution, and duration budget only:

```text
hook → main_event → key_details → explanation → timeline
     → conflicting_information → unknown → closing (only if uncertain)
```

`hook`'s item mirrors `main_event`'s top fact (a framing instruction over
the same lead fact, not a separate selection). `main_event`/`key_details`
are derived from confirmed facts (already ranked by
`independent_source_count`); `explanation` from single-source facts, split
into `certainty: "attributed"` (the fact's `predicate` is a reporting verb —
"cho biết", "khẳng định", ... — keeps `attribution.speaker`) vs.
`"single_source"` (plain single-sourced reporting). `conflicting_information`
→ `"disputed"`, `unknown` → `"uncertain"`. No `role` classification LLM call,
no change to `facts/`.

A downstream **LLM writer** (not built in this repo — a separate service)
turns the plan's `sentence_raw`/`certainty`/`instruction`/`constraints` into
actual narration. `pipeline/video/story_plan.py` builds vimo-ai's
`StoryPlan` directly from the plan's selected items in the meantime, so
vimo-ai's own `SCRIPT_GENERATION` stage has something to work from today.

Templates live in `pipeline/scripting/templates/` and define **structure +
instructions**, not prose:

- `short-news.yaml` — the base template: every section's `required`,
  `max_items`, and `instruction` text. Works standalone with no category
  match.
- `categories/{category_id}.yaml` — instruction overlays, one per
  `news-collection`'s `NewsCategory` enum (`thoi-su`, `phap-luat`,
  `the-thao`, `kinh-doanh`, `cong-nghe`, `giai-tri`, `the-gioi`, `suc-khoe`, `y-kien`,
  `tam-su`). Only `key_details.instruction`/`explanation.instruction` are
  overridable — never `required`/`max_items`, never `hook`/`main_event`/
  `closing`. `category_id` comes from a different service
  (`news-collection`'s classifier) and is frequently wrong or missing, so a
  missing/unmatched overlay silently falls back to the base template rather
  than erroring.

Duration is content-adaptive (`short-news.yaml`'s `duration:` block, read
directly by `ScriptPlanner` — not hardcoded): 60s preferred, 35-120s valid
range. Lowest-priority items (`unknown` → `conflicting_information` →
`explanation` → `key_details`, in that order) are trimmed if total selected
word count exceeds the range; `main_event` is never trimmed. Every
inclusion/exclusion decision is recorded in the plan's `excluded` list with
a `reason` (`max_items_exceeded` / `duration_budget_exceeded`).

Not yet built: `current_status`/`next_action` sections (no non-fabricated
signal for either without deeper classification), `event_time` narration,
category-driven content priority/narrative order (today category only
changes `instruction` wording, per the design's intent that it should
eventually also affect which facts are prioritized and in what order).

Sample data for three events across `vnexpress`, `nld`, and `tuoitre` is in
`tests/fixtures/source_items_seed.json` and can be loaded with `mongoimport
--jsonArray` after choosing the target database explicitly.
