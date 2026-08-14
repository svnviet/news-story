# Test taxonomy and fast profiles

This backend inherited its test-selection tooling from `news-collection`
when `story_intelligence` was split out into this repo (see
`news-collection/docs/intelligence/test-architecture-and-coverage-plan.md`
for the original, pre-split design rationale — that copy is now historical;
this doc reflects the current layout under `news-story/backend`).

Tests are physically grouped into one subfolder per `pipeline/*` module —
not just tagged with a marker on a flat file list. Every collected test then
gets a **level** marker and, where it lives in a module folder, a **stage**
marker matching that folder, assigned automatically by
`tests/tooling/test_ids.py::infer_markers()` (wired in via
`tests/conftest.py`) — no per-test `@pytest.mark` needed for the common
case. Markers are registered in `pyproject.toml`.

## Folder layout

```
tests/
  clustering/      -> pipeline/clustering    (stage: clustering)
  trending/        -> pipeline/trending      (stage: trending)
  facts/           -> pipeline/facts         (stage: facts)
  scripting/       -> pipeline/scripting     (stage: scripting)
  preprocessing/   -> pipeline/preprocessing (stage: preprocessing)
  features/        -> pipeline/features      (stage: features)
  images/          -> pipeline/images        (stage: images)
  entity_v2/       -> pipeline/entity        (stage: entity_extraction)
  contract/        -> producer/consumer schema boundaries (level: integration)
  integration/     -> cross-module orchestration + API route tests
                       (test_cluster_worker.py, test_routes_*.py --
                       level: integration, no single-stage owner)
  fixtures/        -> shared fixture catalogs and their own integrity tests
  tooling/         -> the marker/ID/profile machinery itself
```

A new test belongs in the folder for the `pipeline/*` module it imports
from. If it imports from more than one module (a worker, an API route),
it belongs in `tests/integration/` instead — see the `integration` level
rule below.

## Levels

| Marker | Meaning |
| --- | --- |
| `layer` | Isolated, direct-contract test of one module |
| `integration` | Crosses exactly one producer/consumer or API/service boundary |
| `pipeline` | Reviewed multi-stage journey |
| `regression` | Permanent reproducer for a confirmed bug |
| `determinism` | Semantic/serialization/hash stability |
| `diagnostic` | Frozen-corpus integrity or drift check |
| `slow` | Excluded from the `pr-fast` profile |

`integration` includes anything under `tests/contract/` (producer/consumer
schema boundaries) and anything under `tests/integration/` (worker
orchestration across modules, or an API route sitting in front of a
service). Move a test into `tests/integration/` — don't leave it in a
single-module folder with a bare `layer` marker — whenever it spans more
than one `pipeline/*` module.

## Stages

`source_snapshot`, `evidence`, `entity_extraction`, `entity_linking`,
`action_extraction`, `fact_grounding`, `fact_relationships`,
`story_assembly` (the original entity/fact taxonomy — `contract/` boundary
tests and `entity_v2/` derive these from filename/path substrings, since
those predate the folder-per-module convention) plus `clustering`,
`trending`, `facts`, `scripting`, `preprocessing`, `features`, `images`
(one per folder in the layout above, derived directly from the folder
name).

## Fast profiles

```
# pr-fast: one stage's layer/integration/regression tests, skip slow
pytest -q -m "(layer or integration or regression) and entity_extraction and not slow"

# stage-development: everything owned by one stage
pytest -q -m "entity_extraction and (layer or integration or regression)"

# nightly: subprocess/permutation/large-corpus checks
pytest -q -m "determinism or diagnostic or slow"

# release: everything except frozen-corpus diagnostics
pytest -q -m "not diagnostic"
```

`tests/tooling/run_profile.py::marker_expression(profile, stage)` builds
these expressions programmatically; see `tests/tooling/test_run_profile.py`
for the exact contract.

Measured on this repo (229 collected tests): `pr-fast` scoped to `clustering`
alone selects 22 tests, `scripting` selects 13, `entity_extraction` selects
94 — each a small fraction of a full `pytest -q` run. See `README.md`'s
"Running tests fast" section for more examples.

## Regenerating the inventory

`tests/tooling/build_test_inventory.py` writes
`docs/intelligence/test-executable-inventory.csv`, one row per collected
test with its inferred stage/level. Run it after adding/moving test files:

```
python tests/tooling/build_test_inventory.py
```
