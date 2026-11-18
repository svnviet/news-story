# Obskit Workflow Tracing — Cross-Service Specification

> Status: **Draft v1** · Scope: `news-crawler`, `news-collection`, `news-story`, `vimo-ai`
> Audience: owners of the four services and of the Obskit platform (`https://obs.vimob.sbs`).
> Goal: the **Workflows** page in Obskit shows one end-to-end run per story, across all four services.

Assumptions marked **[VERIFY]** depend on Obskit's real schema, which was not visible while writing
this (UI behind login, API needs a key). Section 9 lists them for confirmation.

---

## 1. Problem

Each service reports to Obskit independently:

| Today | Gap |
|---|---|
| `POST /services/register`, `/services/{id}/heartbeat` | Liveness only |
| `POST /workers/*` (news-story, per loop) | Liveness per loop |
| `POST /jobs` (news-story, one per loop cycle) | Job knows only itself: `external_job_id = {worker}-{ts}-{seq}`, `worker_name`, `status`, `metadata.summary` |

No job carries a workflow, a trace, a step or a parent. Obskit therefore cannot answer
"what happened to story X from crawl to publish?" or "where is it stuck?".

Also: `news-crawler` already exports **OpenTelemetry spans to Jaeger** (`tracing.py`). That is
technical tracing (per call, short-lived); Obskit workflows are **business tracing** (per story,
hours to days). They must not be conflated (see §8).

## 2. Goals / non-goals

**Goals**
1. One **workflow run** per story, listing every step across all four services in order.
2. Per step: service, status, start/end, duration, counts, error, link to the previous step.
3. Detect **stuck** runs (a step expected but not seen within its SLA) and **failed** runs.
4. Additive and best-effort: reporting failures never affect business logic (same rule as today).
5. No new infrastructure and no change to how services call each other.

**Non-goals**
- Replacing OTel/Jaeger. - Reporting every article (volume; see §6.3). - Distributed locks or
  orchestration. Obskit observes; it does not drive the pipeline.

## 3. Concepts

| Term | Definition |
|---|---|
| **Workflow** | A named business process. This spec defines one: `news-to-video`. |
| **Run** | One execution of a workflow for one subject, identified by `trace_id`. |
| **Step** | A named stage of a run, executed by one service. A run has several steps. |
| **Event** | One report of a step's state (`STARTED`, `COMPLETED`, `FAILED`, `SKIPPED`). A step may emit several. |
| **Subject** | The business object a run follows. Here: a **story cluster**. |

### 3.1 The workflow: `news-to-video`

```text
 news-crawler        news-collection         news-story                      vimo-ai
 ───────────         ───────────────         ──────────                      ───────
 fetch_feed ──► ingest ──► classify ──► cluster ──► rank ──► policy ──► script ──► render ──► publish
   (1)           (2)         (3)          (4)        (5)       (6)        (7)         (8)         (9)
```

| # | `step` | Owner service | Meaning | Emitted when |
|---|---|---|---|---|
| 1 | `crawl` | news-crawler | RSS/detail sync of a batch | after each sync run |
| 2 | `ingest` | news-collection | article stored / deduped | batch stored |
| 3 | `classify` | news-collection | category + tags assigned | batch classified |
| 4 | `cluster` | news-story | article joined/created a cluster | cluster created or grown |
| 5 | `rank` | news-story | cluster scored / selected as trending | selected |
| 6 | `policy` | news-story | policy/headline gate passed or rejected | decision made |
| 7 | `script` | vimo-ai | script / animation plan generated | script ready or failed |
| 8 | `render` | vimo-ai | video rendered | render done or failed |
| 9 | `publish` | news-story (auto-publish) | video published to channels | published or failed |

> **[VERIFY]** the owner of steps 7–9 against the code: the recent commits show news-story's
> auto-publish stalling on vimo `animation_plan`, so `script`/`render` are vimo-ai steps invoked or
> polled by news-story's `auto-publish` / `video-reconcile` loops. Each step is emitted by the service
> that actually performs it; if news-story only polls, it emits `render` on observing completion
> (with `attributes.observed_by = "news-story"`).

Steps 1–3 operate on **articles** (many per story); steps 4–9 on a **cluster**. See §5 for how the two join.

## 4. Identifiers

### 4.1 `workflow`
Constant string `"news-to-video"`.

### 4.2 `trace_id` — one per run
Format: `story:{cluster_id}` (e.g. `story:6720ab...`). Rules:
- Derived from data the services already share; **no header propagation needed**.
- Stable and idempotent: any service can compute it from the cluster id.
- Max 128 chars, `[A-Za-z0-9:_.-]`.

Pre-cluster steps (1–3) have no cluster yet. They emit with **`trace_id = null`** and
`subject.article_ids`; the `cluster` step (4) is the **join point**: it emits one event per article
it absorbs, carrying `links` back to the article-level events (§5).

### 4.3 `event_id` — idempotency key
`{trace_id|batch}:{step}:{service}:{attempt}:{status}` — re-sending the same event is a no-op
(retries are safe). For pre-cluster batch events use `batch:{service}:{step}:{started_at_epoch}`.

### 4.4 `parent_event_id`
Event id of the step that immediately precedes this one in the same run. Optional; the platform may
infer order from `step` + timestamps, but sending it makes branches/retries exact.

## 5. Event contract

Reported as one JSON body. **[VERIFY]** whether Obskit extends `POST /jobs` or adds
`POST /workflow-events`; the payload below is the logical contract either way. If extending `/jobs`,
map: `external_job_id = event_id`, `status`, `worker_name`, `metadata = {everything under "workflow" below}`.

```json
{
  "service_name": "news-story",
  "instance_id": "news-story-api",
  "environment": "production",
  "event_id": "story:6720ab:policy:news-story:1:COMPLETED",
  "workflow": "news-to-video",
  "trace_id": "story:6720ab",
  "step": "policy",
  "step_index": 6,
  "attempt": 1,
  "status": "COMPLETED",
  "started_at": "2026-11-14T10:02:11Z",
  "finished_at": "2026-11-14T10:02:12Z",
  "parent_event_id": "story:6720ab:rank:news-story:1:COMPLETED",
  "subject": {
    "type": "story_cluster",
    "id": "6720ab",
    "title": "…",
    "article_ids": []
  },
  "counts": { "in": 1, "out": 1 },
  "attributes": { "headline_len": 87, "category": "policy" },
  "error": null,
  "links": []
}
```

### 5.1 Field rules

| Field | Required | Notes |
|---|---|---|
| `service_name`, `instance_id`, `environment` | yes | same as today's identity |
| `event_id` | yes | §4.3 |
| `workflow`, `step`, `step_index` | yes | `step` from the closed list in §3.1 |
| `trace_id` | yes, except steps 1–3 | §4.2 |
| `attempt` | yes | starts at 1; increments on retry of the same step |
| `status` | yes | `STARTED` · `COMPLETED` · `FAILED` · `SKIPPED` |
| `started_at`, `finished_at` | yes / on terminal | UTC ISO-8601; `finished_at` null for `STARTED` |
| `parent_event_id` | no | §4.4 |
| `subject` | yes | `title` ≤ 200 chars; `article_ids` ≤ 50 ids |
| `counts` | no | integers only |
| `attributes` | no | flat, scalar values, ≤ 20 keys, no PII, no article bodies |
| `error` | on `FAILED` | `{ "type", "message" (≤500), "retryable": bool }` |
| `links` | no | pre-cluster join, see below |

### 5.2 Joining article-level steps to a story (the `links` field)
Steps 1–3 emit batch events with `trace_id = null` and `subject.article_ids = [...]`.
When `cluster` emits for a story it sets:

```json
"links": [ { "rel": "derived_from", "event_id": "batch:news-collection:classify:1731567000" } ]
```

and `subject.article_ids` listing absorbed articles. Obskit shows those upstream batch events as the
first steps of the run. **[VERIFY]** whether Obskit can render `links`; if not, fallback (§9, Option F2).

## 6. Per-service responsibilities

Every service gets the same small module (`obs_workflow.py` or an extension of its existing
reporter) exposing:

```python
obs.step(step, status, *, trace_id=None, subject=None, counts=None,
         attributes=None, error=None, parent=None, links=None)
# context manager form, emits STARTED then COMPLETED/FAILED with duration:
with obs.step_span("policy", trace_id=tid, subject=subj) as s:
    ...; s.counts(in_=1, out=1)
```

Contract for the helper: non-blocking (bounded queue, drop-oldest at 1000), never raises, reuses
the service's existing `X-API-Key`, retries with backoff, no-op when `OBSKIT_*` env is unset.
`news-story`'s `ObskitReporter` already has the queue/thread/HTTP skeleton — extend it; port the
same file to the other services (Windows host: use `requests`, no SDK, per `news-collection`'s note
that the SDK imports POSIX-only `resource`).

### 6.1 news-crawler (CLI via Task Scheduler)
- Emits `crawl` (step 1) per sync run: `counts.out` = items fetched, `attributes.source`,
  `attributes.operation` = `rss_sync` | `detail_sync` (reuse existing span names).
- Short-lived process: **flush the queue before exit** (same pattern as its `flush_tracing()`),
  otherwise events are lost. Register/heartbeat is not needed for a CLI; report the run as a job.
- `instance_id` fixed: `news-crawler-cli`.

### 6.2 news-collection (Flask web + sync)
- Emits `ingest` (2) and `classify` (3) per batch with `counts.in/out/duplicates`.
- The web process keeps today's heartbeat unchanged. Workflow events come from the sync/classify
  code path, not from web requests.
- Must **not** emit per article; per batch only (§6.3).

### 6.3 news-story (API + loops)
- Emits `cluster` (4), `rank` (5), `policy` (6) and `publish` (9), plus `render` (8) when it only
  observes vimo completion.
- Hook points: the existing loops already declared with `obs.worker(...)`: `story-pipeline`
  (cluster, rank), `policy` (policy), `auto-publish` (publish), `video-reconcile` (render observation).
- Existing `_report_cycle` job per loop cycle stays (worker-level health). Step events are **additional**.
- Volume rule: emit step events only for **selected** clusters (those entering `rank`/`policy`+),
  not for every cluster formed — avoids flooding Obskit; `cluster` is emitted at the moment a cluster
  is first selected for ranking, with all absorbed `article_ids`.

### 6.4 vimo-ai
- Emits `script` (7) and `render` (8), `STARTED` on accept, terminal on result.
- Needs only `trace_id` per job. **Interface change:** news-story passes `trace_id` (and optionally
  `parent_event_id`) in the existing create-video request body/metadata; vimo-ai stores it with the
  project and echoes it on every event. This is the **only cross-service API change** in this spec.
- **[VERIFY]** vimo-ai's runtime/repo (not located on this host) and where jobs are created.

## 7. Platform requirements (Obskit)

1. Accept the §5 payload (new endpoint or extended `/jobs`), idempotent on `event_id`.
2. **Workflows page**: list runs (`trace_id`, subject title, current step, status, started, duration);
   run detail = ordered steps grouped by service, with attempts, counts, errors, and links.
3. Run status derivation:

| Run status | Rule |
|---|---|
| `RUNNING` | latest event non-terminal, or non-terminal step within SLA |
| `COMPLETED` | `publish` COMPLETED |
| `FAILED` | any step terminal `FAILED` with `retryable=false`, or exceeded max attempts |
| `STUCK` | last terminal step older than its SLA (below) with no next step |
| `SKIPPED` | `policy` SKIPPED/rejected (intentional end, not an error) |

4. Default step SLAs (configurable, **initial guesses — tune with real data**):
   `cluster→rank` 2h · `rank→policy` 30m · `policy→script` 1h · `script→render` 30m · `render→publish` 30m.
5. Filters: workflow, service, status, step, time range; search by `trace_id`/title.
6. Retention: events 30 days; run summaries 90 days.

## 8. Relationship to OpenTelemetry / Jaeger

| | OTel (existing, news-crawler) | Obskit workflows (this spec) |
|---|---|---|
| Unit | one call / function | one story, many services |
| Lifetime | ms–seconds | minutes–days |
| Id | W3C trace id | `story:{cluster_id}` |
| Purpose | latency, errors in code | business flow, stuck detection |

Link them without coupling: put the OTel `trace_id` (hex) in `attributes.otel_trace_id` when a span
is active, so an operator can jump from a failed step to Jaeger. Do **not** reuse the OTel id as
`trace_id`.

## 9. Open questions / decisions needed

| # | Question | Default if unanswered |
|---|---|---|
| Q1 | Does Obskit have a native workflow/trace model, or only `/jobs` + `metadata`? | Option F1: extend `/jobs` with `metadata` fields in §5 and Obskit groups by `metadata.trace_id` |
| Q2 | Can Obskit render `links`/pre-cluster joins? | Option F2: also emit one lightweight `ingest`/`classify` event **per absorbed article at cluster time** (backfilled, `trace_id` set) so the run is complete without links |
| Q3 | Who owns steps 7–9 (vimo-ai vs news-story polling)? | Per §3.1 note: whoever performs the work emits; news-story emits `render`/`publish` observations |
| Q4 | Where does vimo-ai live and how are videos created? | Blocker for §6.4 only |
| Q5 | Step SLAs | §7.4 values |

## 10. Rollout

1. **P0 – Contract (this doc):** agree §3–§5 and answer Q1–Q4.
2. **P1 – news-story only:** emit `cluster`, `rank`, `policy`, `publish` with `trace_id=story:{id}`.
   Immediate value: Workflows page shows the news-story half of each run.
3. **P2 – vimo-ai:** accept `trace_id` in create-video; emit `script`, `render`.
4. **P3 – upstream:** `news-collection` (`ingest`, `classify`), `news-crawler` (`crawl`), plus the §5.2 join.
5. **P4 – Obskit:** run status derivation, STUCK alerts, SLAs, retention.

Each phase is independently shippable and backward compatible (extra fields are ignored by old consumers).

## 11. Acceptance criteria

- Picking any published video in Obskit shows all 9 steps in order with correct services and timings.
- A story stalled at `script` shows run status `STUCK` within its SLA + 5 min, with the last step visible.
- A vimo-ai failure shows `FAILED` on `script` or `render` with `error.message`, attributed to `vimo-ai`.
- Stopping Obskit or blocking its network changes **no** pipeline behavior and loses at most the bounded queue.
- Replaying an event does not duplicate steps (idempotency).
- Unset `OBSKIT_*` env: zero reporting calls, no errors.

## 12. Security & privacy

Events carry ids, titles (≤200 chars), counts and short error text only — no article bodies, no
secrets, no user data. Same API-key auth as existing reporting; one key per environment.
