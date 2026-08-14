# Test taxonomy and fast profiles

This backend inherited its test-selection tooling from `news-collection`
when `story_intelligence` was split out into this repo (see
`news-collection/docs/intelligence/test-architecture-and-coverage-plan.md`
for the original, pre-split design rationale — that copy is now historical;
this doc reflects the current layout under `news-story/backend`).

Every collected test gets a **level** marker and, where it owns exactly one
pipeline stage, a **stage** marker, assigned automatically by
`tests/tooling/test_ids.py::infer_markers()` (wired in via
`tests/conftest.py`) — no per-test `@pytest.mark` needed for the common
case. Markers are registered in `pyproject.toml`.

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

`integration` includes anything under `tests/contract/`, plus a short
explicit list in `infer_markers()` for tests that don't live in `contract/`
but still cross a module boundary — currently `test_cluster_worker.py`
(orchestrates clustering → verification → context → facts) and the
`test_routes_*.py` API route tests (API layer → service layer boundary).
Add to that list (`_SHARED_MODULE_TESTS` in `test_ids.py`), don't invent a
new bare-`layer` marker, whenever a new test spans more than one
`pipeline/*` module.

## Stages (Entity/Fact pipeline only)

`source_snapshot`, `evidence`, `entity_extraction`, `entity_linking`,
`action_extraction`, `fact_grounding`, `fact_relationships`,
`story_assembly` — inferred from path substrings (`entity_v2`,
`fact_grounding`, etc.) matching the original 8-stage taxonomy.

**Known gap:** the newer `pipeline/{clustering,trending,scripting,context,
facts,video,images,features,preprocessing}` modules (added after this
taxonomy was designed) don't have stage markers yet — their tests get a
level marker only (mostly `layer`), so a stage-scoped `pr-fast` run won't
select them; they only run in an unscoped `pytest -q`. Extending
`infer_markers()` with a marker per module is the natural next step if
those modules grow large enough to need their own fast path too.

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

Measured on this repo (229 collected tests): full `pytest -q` run vs.
`pr-fast` scoped to `entity_extraction` alone selects 94 of 229 tests and
finishes in a fraction of the time — see `README.md`'s "Running tests fast"
section for the numbers.

## Regenerating the inventory

`tests/tooling/build_test_inventory.py` writes
`docs/intelligence/test-executable-inventory.csv`, one row per collected
test with its inferred stage/level. Run it after adding/moving test files:

```
python tests/tooling/build_test_inventory.py
```
