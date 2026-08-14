# Fact identification: LLM-backed Layer 5, single pipeline (2026-08-13)

## 1. Problem statement

Two parallel systems existed for turning a cluster's articles into "facts":

- **Legacy Layer 5** (`facts/fact_sheet_service.py`, driven by `context/worker.py::ContextWorker`)
  — the only path wired into the automatic durable-queue drain
  (`cluster_jobs → verification_jobs → context_jobs`).
- **The "structured" pipeline** (`fact_grounding/`, `fact_classification/`,
  `fact_relationships/`, `story_assembly/`, `entity_linking/`, orchestrated
  by `persistence/cluster_backfill.py::process_cluster()`) — reachable only
  manually (CLI backfill) or on-demand (the dashboard's "Recalculate"
  button). Never part of the automatic drain.

Both did fact/action identification with hand-written Vietnamese regex/
keyword matching, and both accumulated the same class of bug: regex cannot
generalize over Vietnamese semantic ambiguity. Concrete production
failures that motivated this migration (all in the structured pipeline,
diagnosed against real clusters):

- "thực hiện hành vi lùi xe" (a traffic offense) matched the generic
  `IMPLEMENT` predicate.
- "Luật Xây dựng" (a law's proper name) matched the `CONSTRUCT` predicate.
- "trình giấy tờ" (handing over ID papers) matched the `SUBMIT` predicate.
- One real cluster produced 477 facts from 181 evidence units (massive
  duplication); two others produced 0 selected facts because nearly
  everything landed `UNCLASSIFIED` → `EXCLUDED_NO_STORY_ROLE`.

Fixing the regex ontology further is whack-a-mole: every fix uncovers a new
compound-word/context edge case. This is exactly the class of problem LLMs
handle well and regex does not — see §2.

## 2. Decision

Keep exactly **one** fact pipeline: the automatic Layer 5 path. Replace the
regex-based fact identification/consolidation inside `FactSheetService`
with a single LLM call per cluster (`facts/llm_fact_extractor.py`), gated
by a deterministic, mechanical anti-hallucination check
(`facts/llm_fact_grounder.py`) — every fact's cited evidence must be a
verbatim substring of the actual evidence text, or it's dropped. No fact is
ever trusted just because the LLM said so.

The manual/on-demand structured pipeline is retired outright, not left
disabled — see §5.

**Scoping constraint**: this LLM call's only job is producing an accurate,
well-grounded *data structure* (facts with subject/predicate/value/
sentence/citations). It does not write narrative. A second, separate LLM
call downstream, inside the external Vimo-ai service (`SCRIPT_GENERATION`,
the first stage of its own pipeline), turns the structured facts into the
actual video script. Prose/style quality is out of scope here by design.

## 3. Why `StoryAssembler`/`GroundedFact` were not reused

The structured pipeline's `story_assembly/assembler.py::StoryAssembler`
looked reusable at first (union-find event grouping, section/quota
assignment) but its `assemble()` requires a `GroundedFact` with a full
`provenance: GroundingProvenance` (extractor/grounder/linker/registry
versions), an `assertion_status` enum, and `fact_type` +
`classification_status == "CLASSIFIED"`. None of this exists in, or
benefits, the legacy `Fact` shape (`subject/predicate/value/
normalized_value/sentence/citation_source_item_ids/independent_source_count/
confidence/status`) that every real downstream consumer already reads
(`ScriptRenderer`, `ScriptContextBuilder`, `video/story_plan.py`, the
dashboard, the React UI). Retrofitting Layer 5 to produce full `GroundedFact`
objects just to satisfy `StoryAssembler`'s eligibility gate would have added
a translation layer with no consumer benefit. Kept `FactSheetService`'s
existing lightweight shape instead — lower risk, zero changes needed in ~10
downstream files.

## 4. New modules

- **`facts/llm_client.py`** — thin Anthropic SDK wrapper (single import site
  for the `anthropic` package). `call_structured()` uses
  `messages.parse(output_format=...)` for schema-validated structured
  output, with the stable system/instructions block marked
  `cache_control: ephemeral` (cheap across a `ContextWorker.run(limit=100)`
  batch drain) and the volatile per-cluster evidence payload uncached.
  Model: `claude-sonnet-5` (configurable via `FACT_EXTRACTION_MODEL`) —
  Sonnet-tier is the documented sweet spot for structured extraction/
  classification, not Opus-tier (unnecessary cost for single-shot,
  non-agentic work) or Haiku-tier (too risky for the Vietnamese semantic
  disambiguation this migration exists to fix).
- **`facts/llm_fact_extractor.py`** — the Pydantic schema
  (`ClusterFactExtraction`: `facts`/`conflicts`/`unknowns`, each fact
  carrying `citations: [{evidence_id, source_item_id, quote}]`) and the
  system prompt. Cross-source consolidation happens *inside* the model's
  one response — it's instructed to emit one fact per real-world claim,
  with a citation per corroborating source — which is what replaces
  `FactDeduplicator`. Contradiction detection is also LLM-owned (`conflicts`
  referencing `fact_local_ids`), replacing `ContradictionDetector`, for the
  same reason: recognizing "two sources describing the same claim with
  different numbers" is a semantic-matching problem, not a fixed-taxonomy
  regex problem.
- **`facts/llm_fact_grounder.py`** — pure, LLM-independent functions.
  Verifies every citation's `quote` is an exact substring of the evidence
  unit it names, and that `evidence_id`/`source_item_id` actually belong to
  this cluster's input. Drops non-conforming citations/facts/conflicts/
  unknowns with a `GroundingDiagnostic`, and recomputes
  `independent_source_count` from *surviving* citations only — the LLM's
  own counts are never trusted. This is the safety-critical trust boundary
  and has its own exhaustive adversarial test suite
  (`tests/test_llm_fact_grounder.py`).
- **`facts/fact_sheet_service.py`** — unchanged external contract. Its
  content-hash idempotency check now runs *before* building evidence units
  or calling the LLM (previously it ran after the — cheap — regex work; now
  the LLM call is the expensive part, so the check must come first). The
  fixed `predicate_priority` sort table (tuned to ~8 hardcoded regex
  predicates) is gone; facts sort by confirmation status then corroboration
  count. An additive `grounding_diagnostics` field was added to the
  persisted sheet (new key only — no existing key changed).

## 5. Deleted (this migration)

Entire packages, since the manual/on-demand pipeline they served is gone:
`fact_grounding/`, `fact_classification/`, `fact_relationships/`,
`story_assembly/`, `entity_linking/`, `entity_enrichment/`, `persistence/`
(all of it — `cluster_backfill.py`, `backfill.py`, `writer.py`,
`cluster_writer.py`, `repository.py`, `cluster_repository.py`,
`source_dependency.py`, `editorial_view.py`, `indexes.py`, `constants.py`,
etc.), plus the structured-pipeline diagnostics scripts under
`diagnostics/` (`stage5_*`, `stage6_*`, `release_pipeline.py`,
`canonical_serialization.py`, `freeze_corpus.py`, `release_drift.py`) and
every test directory/fixture exercising them.

Also deleted as the direct regex-to-LLM swap (not "structured pipeline" —
these were legacy Layer 5's own regex chain, the thing actually being
replaced): `facts/fact_candidate_builder.py`, `facts/fact_deduplicator.py`,
`facts/contradiction_detector.py`, `facts/sentence_extractor.py`. Kept
`facts/fact_quality_validator.py` — still imported directly by
`scripting/script_context_builder.py`, independent of `FactSheetService`.

**Cascading discovery**: the dashboard's "Context" card
(`entity/backfill.py`, `entity/projection.py`,
`features/cluster_features.py`, route `POST /clusters/{id}/extract-context`)
turned out to be functionally dead once the structured pipeline is gone —
it only ever read `intelligence_source_versions`/`intelligence_entity_mentions`,
which were *exclusively* written by `persistence/writer.py`/`cluster_writer.py`.
Leaving it in place would mean a UI card permanently stuck on
"NOT PROCESSED" instead of being removed outright, so it was retired in the
same pass. `entity/` core (`EntityPipeline`, `EntityService`, providers,
resolver, semantics, `context_matcher`) was **kept** — it has zero
dependency on anything deleted here and is still used in production by
`features/article_extraction.py::ArticleExtractionService`.

API surface removed: `POST /clusters/{id}/recalculate`,
`POST /clusters/{id}/extract-context`, and the `structured_plan`/
`structured_relationships`/`structured_job`/`cluster_features`/
`editorial_view` fields from `GET /clusters/{id}/detail` (`api/routes_dashboard.py`).
UI: the "Structured Plan" and "Context" cards, `EditorialTabs`/`FactCard`
components, and the corresponding `story-intelligence-ui/src/types.ts`
interfaces (React); the same cards/route in
`web/templates/story_intelligence/cluster_detail.html` and
`web/app.py`'s `story_cluster_recalculate` route (Flask).

**Not touched, flagged for a separate decision if ever revisited**:
`features/article_extraction.py`/`ArticleExtractionService` still runs in
production `main.py` and writes `article_extractions`, but nothing reads
that collection at runtime any more (pre-existing, not caused by this
migration — the structured pipeline used to re-extract entities directly
from cleaned body text rather than reading `article_extractions`). Left
as-is; not in scope here.

## 6. Testing strategy

The existing culture is deterministic/snapshot-first (`GROUNDER_VERSION`-
style constants, exact-output assertions) — not naturally reproducible for
LLM output. Two tiers:

1. **Fully deterministic, always-run**: `llm_fact_grounder.py`'s grounding
   gate (verbatim match, wrong evidence/source id, partial citation
   survival, hallucinated fact/conflict/unknown all correctly dropped) and
   `FactSheetService` with an injectable fake extractor (constructor now
   takes `extractor=`), preserving the original test intent — confirmed/
   single-source split, conflict grouping, timeline ordering, idempotency —
   without depending on the deleted regex builders.
2. **Real-model acceptance corpus (not yet written)**: the concrete
   failures in §1, plus the acceptance criteria already sketched against
   real clusters (Dinh Độc Lập, Lùi xe cao tốc, APEC 2027, Thuốc Đông y giả)
   in the original bug report, are the right frozen corpus for a
   `@pytest.mark`-gated, opt-in suite asserting property/threshold criteria
   against the real API rather than exact output. Not implemented as part
   of this change (costs real API calls); tracked here as the next step
   before this ships to production traffic.

## 7. Docs corrections bundled into this change

`docs/pipeline.md`: Layer 5 section updated to describe the LLM+grounding-
gate flow; Layer 6 corrected — `script_jobs` was being enqueued by
`ContextWorker` with zero consumers (a pure dead-letter queue, now removed
from `ContextWorker.run()` entirely) and `story_intelligence/generation`
(the doc's claimed implementation) was already deleted per
`repo-split-plan.md` §2.4 — script generation is on-demand via
`scripting.ScriptService`, not a queue stage; Layer 7 corrected —
`media_generation` does not exist anywhere in this repo, contra the doc's
"implemented" claim.

## 8. Status

- [done, 2026-08-13] `llm_client.py`, `llm_fact_extractor.py`,
  `llm_fact_grounder.py` written, `FactSheetService` rewired, structured
  pipeline + dead Context-card chain deleted, API/UI (both React and Flask)
  updated, full test suite green (`pytest story_intelligence/tests`, minus
  two pre-existing unrelated failures — `test_geo_alias_determinism.py`,
  `test_rss_timeout.py` — present before this change too).
- [open] Real-model acceptance corpus (§6.2) — not yet written.
- [open] `ANTHROPIC_API_KEY` must be set in the real deployment environment
  before `context_jobs` processes real clusters; until then `ContextWorker`
  jobs will fail closed (caught by its existing per-job try/except, visible
  via `/story-intelligence/jobs/errors`) rather than silently producing
  wrong output.
