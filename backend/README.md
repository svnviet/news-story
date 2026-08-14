# Story Intelligence Backend

Turns normalized source items handed off by `news-collection`'s sync pipeline
into story clusters, verified facts, and draft YouTube Shorts scripts.
Clustering and fact identification are automatic (durable job queues);
scripts are generated on demand through the HTTP API.

The service ends at a validated script draft. It does not own TTS, video
rendering, or publishing — that lives downstream in `news-vimo-ai` /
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

Use the shared database client:

```python
from settings.db import get_db
from services.story_pipeline import StoryPipeline

pipeline = StoryPipeline(get_db("core"))
result = await pipeline.process_new_item(source_item_id)
```

Run the HTTP API (the only way anything outside this repo is allowed to
reach it):

```bash
uvicorn api.app:app --host 127.0.0.1 --port 8001
```

Run the durable-queue drain (clustering → verification → context/fact-sheet
stages) on a schedule:

```bash
python pipeline_worker.py
```

Vietnamese entity/fact extraction is LLM-backed (`pipeline/facts/`, one
structured Anthropic call per cluster) behind a deterministic
anti-hallucination grounding gate — every citation must be a verbatim quote
from the source evidence or it's dropped. Editorial review still matters for
ambiguous language and nuanced contradictions.

## Script templates

`pipeline/scripting/` renders a fact sheet into a YouTube Shorts script
(`ScriptService` → `ScriptRenderer`). Sections follow narrative logic, not
source status.

**Target structure** (the design this is built toward):

```text
Hook → Main event → Key details → Explanation → Status
```

Category is only ever meant to change *content priority, narrative order,
and tone* within that shared structure — never the structure itself.

**Implemented today** (a subset of the target):

```text
hook → main_event → key_details → explanation → timeline
     → conflicting/unknown → closing
```

`main_event`/`key_details`/`explanation` are derived from data already on
each fact (confirmed vs. single-source, already ranked by
`independent_source_count`) — there is no separate `role` classification
step and no extra LLM call for this.

Templates live in `pipeline/scripting/templates/`:

- `short-news.yaml` — the base template. Defines every section, including
  sensible defaults for `key_details`/`explanation`, so it works standalone
  even with no category match.
- `categories/{category_id}.yaml` — style overlays, one per
  `news-collection`'s `NewsCategory` enum (`thoi-su`, `phap-luat`,
  `the-thao`, `kinh-doanh`, `giai-tri`, `the-gioi`, `suc-khoe`, `y-kien`,
  `tam-su`). `category_id` comes from a different service
  (`news-collection`'s classifier) and is frequently wrong or missing, so a
  missing/unmatched overlay silently falls back to the base template rather
  than erroring.

**Known gap vs. the target above:** overlays today only override wording
(`key_details`/`explanation` phrasing) — not content priority (which facts
get included/dropped first) or narrative order, both of which the target
design assigns to category too. Also not yet built: a `current_status`
(a.k.a. `Status`) section (no non-fabricated signal for it without a real
certainty classification step — see `script_renderer.py`'s docstring),
`next_action`, `event_time` narration, and cross-item de-duplication for
`explanation`.

Sample data for three events across `vnexpress`, `nld`, and `tuoitre` is in
`tests/fixtures/source_items_seed.json` and can be loaded with `mongoimport
--jsonArray` after choosing the target database explicitly.
